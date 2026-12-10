"""Runtime ロールに「何が要るか」の決め方（`check_runtime_permissions.py`）。

AWS には触らない。見ているのは**構成（envVars）から要る権限を並べる分岐**だけで、
ここが `core.py` / `gateway.py` とずれるとスクリプトが嘘をつく（足りないのに
「すべて許可されている」と言う）ので固定する。
"""

import json

import pytest

from check_runtime_permissions import Arns, required, runtime_env

ARNS = Arns(
    knowledge_stack="arn:aws:cloudformation:ap-northeast-1:111111111111:stack/KaiKnowledgeStack/x",
    tools_stack="arn:aws:cloudformation:ap-northeast-1:111111111111:stack/KaiToolsStack/x",
    bucket="arn:aws:s3:::kai-knowledge-111111111111-ap-northeast-1",
    knowledge_base="arn:aws:bedrock:ap-northeast-1:111111111111:knowledge-base/KB1",
    gateway="arn:aws:bedrock-agentcore:ap-northeast-1:111111111111:gateway/gw1",
)


def actions(env):
    return [need.action for need in required(env, ARNS)]


def test_gateway_needs_invoke_and_stack_output():
    """L3 の既定。Runtime は正本にも KB にも触らない。"""
    assert actions({"KAI_TOOLS": "gateway", "KAI_SEARCH": "kb", "KAI_KNOWLEDGE_SOURCE": "s3"}) == [
        "bedrock-agentcore:InvokeGateway",
        "cloudformation:DescribeStacks",
    ]


def test_gateway_url_given_drops_describe_stacks():
    assert actions({"KAI_TOOLS": "gateway", "KAI_GATEWAY_URL": "https://gw1.example/mcp"}) == [
        "bedrock-agentcore:InvokeGateway"
    ]


def test_local_tools_need_source_of_record_and_kb():
    """プロセス内ツール。実測で1つずつ露出した4つがそろう。"""
    assert actions({"KAI_SEARCH": "kb", "KAI_KNOWLEDGE_SOURCE": "s3"}) == [
        "cloudformation:DescribeStacks",
        "s3:ListBucket",
        "s3:GetObject",
        "bedrock:Retrieve",
    ]


def test_explicit_bucket_and_kb_id_drop_describe_stacks():
    """出力から引かないなら DescribeStacks は要らない。"""
    assert actions(
        {
            "KAI_SEARCH": "kb",
            "KAI_KNOWLEDGE_SOURCE": "s3",
            "KAI_KNOWLEDGE_BUCKET": "b",
            "KAI_KB_ID": "KB1",
        }
    ) == ["s3:ListBucket", "s3:GetObject", "bedrock:Retrieve"]


def test_bucket_only_still_needs_describe_stacks_for_kb_id():
    """片方だけ明示しても、もう片方を出力から引くなら要る。"""
    needs = required(
        {"KAI_SEARCH": "kb", "KAI_KNOWLEDGE_SOURCE": "s3", "KAI_KNOWLEDGE_BUCKET": "b"}, ARNS
    )
    assert needs[0].action == "cloudformation:DescribeStacks"
    assert "KB ID" in needs[0].why
    assert "バケット名" not in needs[0].why


def test_local_defaults_need_nothing():
    """L0 相当（ローカルの knowledge_base/ を読む）。AWS に触らない。"""
    assert actions({}) == []


def test_get_object_resource_is_under_the_bucket():
    need = next(n for n in required({"KAI_KNOWLEDGE_SOURCE": "s3"}, ARNS) if n.action == "s3:GetObject")
    assert need.resource == f"{ARNS.bucket}/*"


def test_missing_arn_is_kept_as_none(tmp_path):
    """資源が引けなかったときは None のまま返す（呼び出し側が [?] で出す）。"""
    need = next(
        n for n in required({"KAI_TOOLS": "gateway"}, Arns()) if n.action.endswith("InvokeGateway")
    )
    assert need.resource is None


def test_runtime_env_reads_env_vars(tmp_path):
    path = tmp_path / "agentcore.json"
    path.write_text(
        json.dumps({"runtimes": [{"envVars": [{"name": "KAI_TOOLS", "value": "gateway"}]}]})
    )
    assert runtime_env(path) == {"KAI_TOOLS": "gateway"}


def test_runtime_env_refuses_when_not_exactly_one_runtime(tmp_path):
    path = tmp_path / "agentcore.json"
    path.write_text(json.dumps({"runtimes": []}))
    with pytest.raises(SystemExit):
        runtime_env(path)
