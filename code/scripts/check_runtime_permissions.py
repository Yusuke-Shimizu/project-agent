"""Runtime ロールに要る権限がそろっているか、**まとめて1回で**見る。

AccessDenied は1つ直すと次が出る。実測では
`cloudformation:DescribeStacks` → `s3:ListBucket` → `s3:GetObject` →
`bedrock:Retrieve` → `bedrock-agentcore:InvokeGateway` の順に1つずつ露出し、
そのたびに「ロールに足す → Runtime を呼び直す」を往復した。**足りないものを
全部並べる**道具が無かったのが原因なので、ここに置く。

`iam:SimulatePrincipalPolicy` で**いま実際に許可されているか**を見るので、
CDK が付けたか手で付けたかに関係なく同じ答えが出る。`cdk deploy` の付け忘れ
（`infrastructure/app.py` が止めるようになった）と、手で足したポリシーの消し忘れの
どちらも、ここを通せば分かる。

    uv run python code/scripts/check_runtime_permissions.py
    uv run python code/scripts/check_runtime_permissions.py --role-arn arn:aws:iam::...:role/...

**何を要るとするかは Runtime の構成で変わる。** `agentcore.json` の envVars を読んで
`core.py` / `gateway.py` と同じ分岐で決める（`KAI_TOOLS=gateway` なら Runtime は
正本にも KB にも触らない ―― 触るのは Lambda 側）。
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import urllib.parse
from dataclasses import dataclass

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "infrastructure"))

from agentcore_state import load_runtime  # noqa: E402

AGENTCORE_JSON = REPO_ROOT / "agentcore" / "agentcore.json"
KNOWLEDGE_STACK = "KaiKnowledgeStack"
TOOLS_STACK = "KaiToolsStack"


@dataclass(frozen=True)
class Need:
    """要る権限 1 つ。`why` は NG のときに人が読む。"""

    action: str
    resource: str
    why: str


@dataclass(frozen=True)
class Arns:
    """構成から組み立てた資源の ARN。引けなかったものは None。"""

    knowledge_stack: str | None = None
    tools_stack: str | None = None
    bucket: str | None = None
    knowledge_base: str | None = None
    gateway: str | None = None


def runtime_env(path: pathlib.Path = AGENTCORE_JSON) -> dict[str, str]:
    """`agentcore.json` の envVars を dict にする（Runtime に渡る値）。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    runtimes = data.get("runtimes") or []
    if len(runtimes) != 1:
        raise SystemExit(f"{path} の runtimes が 1 つでないので構成を決められない")
    return {
        str(v.get("name")): str(v.get("value"))
        for v in (runtimes[0].get("envVars") or [])
        if v.get("name")
    }


def required(env: dict[str, str], arns: Arns) -> list[Need]:
    """その構成で Runtime 自身が要る権限だけを並べる。

    分岐の出どころは `core.py` の `build_source` / `resolve_bucket` /
    `resolve_kb_id` / `_search_kb` と `gateway.py` の `resolve_gateway_url`。
    **片方に足したらこちらも直す**（ずれたらこのスクリプトが嘘をつく）。
    """
    if env.get("KAI_TOOLS", "local").lower() == "gateway":
        # ツールは Lambda 側。Runtime が触るのは Bedrock と Gateway だけ
        needs = [
            Need(
                "bedrock-agentcore:InvokeGateway",
                arns.gateway,
                "Gateway 経由でツールを呼ぶ（KAI_TOOLS=gateway）",
            )
        ]
        if not env.get("KAI_GATEWAY_URL"):
            needs.append(
                Need(
                    "cloudformation:DescribeStacks",
                    arns.tools_stack,
                    f"Gateway の URL を {TOOLS_STACK} の出力から引く（KAI_GATEWAY_URL 未設定）",
                )
            )
        return needs

    needs: list[Need] = []
    source_is_s3 = env.get("KAI_KNOWLEDGE_SOURCE", "local").lower() == "s3"
    search_is_kb = env.get("KAI_SEARCH", "local").lower() == "kb"

    # バケット名と KB ID はどちらも同じスタックの出力から引く
    from_output = [
        label
        for label, needed in (
            ("バケット名", source_is_s3 and not env.get("KAI_KNOWLEDGE_BUCKET")),
            ("KB ID", search_is_kb and not env.get("KAI_KB_ID")),
        )
        if needed
    ]
    if from_output:
        needs.append(
            Need(
                "cloudformation:DescribeStacks",
                arns.knowledge_stack,
                f"{' と '.join(from_output)} を {KNOWLEDGE_STACK} の出力から引く",
            )
        )
    if source_is_s3:
        needs.append(Need("s3:ListBucket", arns.bucket, "正本の一覧（S3 直読み）"))
        needs.append(
            Need(
                "s3:GetObject",
                f"{arns.bucket}/*" if arns.bucket else None,
                "正本の本文（S3 直読み）",
            )
        )
    if search_is_kb:
        needs.append(Need("bedrock:Retrieve", arns.knowledge_base, "KB の検索（KAI_SEARCH=kb）"))
    return needs


# --------------------------------------------------------------------------
# AWS から値を引く
# --------------------------------------------------------------------------


def _outputs(stack: str, region: str) -> tuple[str | None, dict[str, str]]:
    """`(スタック ARN, 出力)` を返す。スタックが無ければ `(None, {})`。"""
    import boto3

    try:
        stacks = boto3.client("cloudformation", region_name=region).describe_stacks(
            StackName=stack
        )["Stacks"]
    except Exception as exc:  # noqa: BLE001 ― 無い・権限が無いのどちらも「引けない」
        print(f"[warn] {stack} を読めない: {type(exc).__name__}", file=sys.stderr)
        return None, {}
    return stacks[0]["StackId"], {
        o["OutputKey"]: o["OutputValue"] for o in stacks[0].get("Outputs", [])
    }


def collect_arns(region: str, account: str) -> Arns:
    """構成に出てくる資源の ARN を、スタックの出力から組み立てる。"""
    knowledge_arn, knowledge = _outputs(KNOWLEDGE_STACK, region)
    tools_arn, tools = _outputs(TOOLS_STACK, region)

    bucket = knowledge.get("KnowledgeBucketName")
    kb_id = knowledge.get("KnowledgeBaseId")

    # Gateway の ARN は出力に無いので URL から ID を取る
    # （https://<gatewayId>.gateway.bedrock-agentcore.<region>.amazonaws.com/...）
    gateway = None
    if url := tools.get("GatewayUrl"):
        host = urllib.parse.urlparse(url).hostname or ""
        if gateway_id := host.split(".")[0]:
            gateway = f"arn:aws:bedrock-agentcore:{region}:{account}:gateway/{gateway_id}"

    return Arns(
        knowledge_stack=knowledge_arn,
        tools_stack=tools_arn,
        bucket=f"arn:aws:s3:::{bucket}" if bucket else None,
        knowledge_base=(
            f"arn:aws:bedrock:{region}:{account}:knowledge-base/{kb_id}" if kb_id else None
        ),
        gateway=gateway,
    )


def simulate(role_arn: str, need: Need) -> str:
    """`allowed` / `implicitDeny` / `explicitDeny` を返す。"""
    import boto3

    result = boto3.client("iam").simulate_principal_policy(
        PolicySourceArn=role_arn,
        ActionNames=[need.action],
        ResourceArns=[need.resource],
    )
    return result["EvaluationResults"][0]["EvalDecision"]


# --------------------------------------------------------------------------


def _main() -> None:
    parser = argparse.ArgumentParser(description="Runtime ロールの権限をまとめて確認する")
    parser.add_argument("--role-arn", help="省略時は agentcore/.cli/deployed-state.json から引く")
    parser.add_argument("--target", default="personal", help="AgentCore CLI のターゲット名")
    args = parser.parse_args()

    import boto3

    session = boto3.Session()
    region = session.region_name or "ap-northeast-1"
    identity = session.client("sts").get_caller_identity()
    account = identity["Account"]

    role_arn = args.role_arn or load_runtime(args.target, account).get("roleArn")
    if not role_arn:
        raise SystemExit(
            "Runtime のロール ARN が分からない。--role-arn で渡すか、"
            "先に agentcore deploy する（状態ファイルが書かれる）"
        )

    env = runtime_env()
    needs = required(env, collect_arns(region, account))

    print(f"ロール: {role_arn}")
    print(f"構成:   KAI_TOOLS={env.get('KAI_TOOLS', 'local')} "
          f"KAI_SEARCH={env.get('KAI_SEARCH', 'local')} "
          f"KAI_KNOWLEDGE_SOURCE={env.get('KAI_KNOWLEDGE_SOURCE', 'local')}")
    if env.get("KAI_TOOLS", "local").lower() == "gateway":
        print(f"        （正本と KB に触るのは Lambda 側。その権限は {TOOLS_STACK} が自分で付ける）")
    print()

    ng = 0
    for need in needs:
        if not need.resource:
            print(f"  [?] {need.action}\n      資源の ARN が引けない ― {need.why}")
            ng += 1
            continue
        decision = simulate(role_arn, need)
        if decision == "allowed":
            print(f"  [OK] {need.action}")
            continue
        ng += 1
        print(f"  [NG] {need.action} ({decision})\n      {need.why}\n      {need.resource}")

    print()
    if ng:
        print(
            f"{ng} 件足りない。CDK で付け直すのが筋（手で足すと次の deploy でずれる）:\n"
            "  npx -y aws-cdk@2.1134.0 deploy KaiKnowledgeStack KaiToolsStack -c writebackTarget=on"
        )
        raise SystemExit(1)
    print(f"{len(needs)} 件すべて許可されている")


if __name__ == "__main__":
    _main()
