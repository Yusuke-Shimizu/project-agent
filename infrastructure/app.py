#!/usr/bin/env python3
"""CDK のエントリポイント。

    npx -y aws-cdk@2.1134.0 deploy --all -c writebackTarget=on

このアカウントには他の用途のスタックも同居しているので、名前は Kai で始めて衝突を避ける。
"""

import os
import pathlib
import sys

import aws_cdk as cdk

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from agentcore_state import load_runtime  # noqa: E402
from stacks.knowledge_stack import KnowledgeStack  # noqa: E402
from stacks.slack_stack import SlackStack  # noqa: E402
from stacks.tools_stack import ToolsStack  # noqa: E402
from stacks.writeback_stack import WritebackStack  # noqa: E402

app = cdk.App()


def resolve_runtime_context() -> None:
    """Runtime のロール ARN と Runtime ARN を決めて context に入れる。

    優先順は context（`-c`）→ 環境変数 → AgentCore CLI のデプロイ状態ファイル。
    **ふだんは何も渡さなくてよい**: `agentcore deploy` が
    `agentcore/.cli/deployed-state.json` に書いた値をここで拾うので、

        npx -y @aws/agentcore@latest deploy --target personal --yes
        npx -y aws-cdk@2.1134.0 deploy --all -c writebackTarget=on

    の 2 回で全部そろう。各スタックは従来どおり context の `runtimeRoleArn` /
    `runtimeArn` を読むので、スタック側は変えていない。

    ロール ARN の付け忘れが一番痛い。付け忘れると `KaiKnowledgeStack` と
    `KaiToolsStack` の `if runtime_role_arn:` が素通りし、**Runtime ロールに与えた権限が
    差分として消える**（`bedrock:Retrieve` / `s3:GetObject` / `InvokeGateway` /
    `DescribeStacks`）。エージェントは 500 を返すようになるが、**CDK は成功する**ので
    デプロイ時には気づけない。**実際に踏んだ（2026-08-09）**: 書き戻しだけを
    デプロイしたつもりが依存で 3 スタック更新され、台本 4 問が 0/8 になった。
    状態ファイルから引くようにしたのはこの付け忘れを無くすためで、それでも
    見つからないときは **synth を止める**（警告だけだと流れていって、権限が消えた
    ことに気づくのは「エージェントが 500 を返した」ときになる）。Runtime をまだ
    作っていない段で CDK だけ先に入れたいときは `-c allowNoRuntimeRole=true`。
    """
    target = app.node.try_get_context("agentcoreTarget") or "personal"
    state = load_runtime(target, os.environ.get("CDK_DEFAULT_ACCOUNT"))

    sources = {
        "runtimeRoleArn": (os.environ.get("KAI_RUNTIME_ROLE_ARN"), state.get("roleArn")),
        "runtimeArn": (None, state.get("runtimeArn")),
    }
    for key, (from_env, from_state) in sources.items():
        if app.node.try_get_context(key):
            continue
        if value := from_env or from_state:
            app.node.set_context(key, value)
            origin = "環境変数" if from_env else "agentcore/.cli/deployed-state.json"
            print(f"[info] {key} を {origin} から取った", file=sys.stderr)

    if app.node.try_get_context("runtimeRoleArn"):
        return

    if app.node.try_get_context("allowNoRuntimeRole"):
        print(
            "\n[警告] runtimeRoleArn が無いまま続ける（-c allowNoRuntimeRole）。\n"
            "        Runtime ロールへの権限付与は入らない。Runtime が既にあるなら、\n"
            "        これは**権限を消す**変更になる。\n",
            file=sys.stderr,
        )
        return

    # **ここで止めるのが本体。** 通してしまうと CDK は成功し、エージェントだけが
    # 500 を返す状態になる（しかも原因は AccessDenied が1つ出るたびに1つずつ分かる）
    sys.exit(
        "\n[中止] runtimeRoleArn が分からないので、ここで止める。\n"
        "        このまま進めると Runtime ロールへの権限付与が**差分として消え**、\n"
        "        CDK は成功するのにエージェントが 500 を返す。\n"
        "\n"
        "        次のどれかで解決する:\n"
        "          1. 先に Runtime を入れる（状態ファイルが書かれる）\n"
        "             npx -y @aws/agentcore@latest deploy --target personal --yes\n"
        "          2. 明示して渡す\n"
        "             -c runtimeRoleArn=arn:aws:iam::<アカウント>:role/<ロール名>\n"
        "          3. Runtime をまだ作らない段なら、権限付与を飛ばすと明示する\n"
        "             -c allowNoRuntimeRole=true\n"
        "\n"
        f"        状態ファイルは読めたが ARN が合わないときは、デプロイ先\n"
        f"        （CDK_DEFAULT_ACCOUNT={os.environ.get('CDK_DEFAULT_ACCOUNT') or '未設定'}）と\n"
        f"        ARN のアカウントが違う。-c agentcoreTarget=... も確認する\n"
    )


# スタックを組む前に決めておく（set_context は子を足す前でないと効かない）
resolve_runtime_context()

env = cdk.Environment(
    account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
    region=os.environ.get("CDK_DEFAULT_REGION", "ap-northeast-1"),
)

knowledge = KnowledgeStack(app, "KaiKnowledgeStack", env=env)

# ツールを Lambda に出して Gateway の MCP ターゲットにする（L3a）。
# KB とバケットは KaiKnowledgeStack の持ち物なので、参照だけ渡す
tools = ToolsStack(app, "KaiToolsStack", knowledge=knowledge, env=env)

# 起案（書き戻し）の Lambda（L4a）と、その Gateway ターゲット（L4b）。
# **ターゲットは既定で登録しない**ので、デプロイしてもエージェントの挙動は変わらない。
# 載せるときだけ明示する:  cdk deploy KaiWritebackStack -c writebackTarget=on
#
# **このスタックは KaiToolsStack に依存する**（Gateway と そのロールを参照するため）。
# つまり `deploy KaiWritebackStack` だけを指定しても Tools と Knowledge が一緒に
# 更新される ―― runtimeRoleArn の付け忘れがここで効くので注意
WritebackStack(app, "KaiWritebackStack", tools=tools, env=env)

# Slack は Runtime の ARN が要るので、分かったときだけ作る。
# ARN は AgentCore CLI 側の持ち物なので、resolve_runtime_context() が
# デプロイ状態ファイルから context に入れる（-c runtimeArn=... でも上書きできる）
runtime_arn = app.node.try_get_context("runtimeArn")
if runtime_arn:
    SlackStack(app, "KaiSlackStack", runtime_arn=runtime_arn, env=env)

app.synth()
