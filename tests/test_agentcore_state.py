"""AgentCore CLI のデプロイ状態ファイルから Runtime の ARN を引く部分。"""

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "infrastructure"))

from agentcore_state import load_runtime  # noqa: E402

ROLE = "arn:aws:iam::111111111111:role/AgentCore-x"
RUNTIME = "arn:aws:bedrock-agentcore:ap-northeast-1:111111111111:runtime/x"


def _write(tmp_path, runtimes, target="personal"):
    path = tmp_path / "deployed-state.json"
    path.write_text(
        json.dumps({"targets": {target: {"resources": {"runtimes": runtimes}}}})
    )
    return path


def test_returns_both_arns_for_matching_account(tmp_path):
    path = _write(tmp_path, {"a": {"roleArn": ROLE, "runtimeArn": RUNTIME}})
    assert load_runtime("personal", "111111111111", path) == {
        "roleArn": ROLE,
        "runtimeArn": RUNTIME,
    }


def test_ignores_other_account(tmp_path):
    """コミットされた他人の状態ファイルを拾わない。"""
    path = _write(tmp_path, {"a": {"roleArn": ROLE, "runtimeArn": RUNTIME}})
    assert load_runtime("personal", "222222222222", path) == {}


def test_ignores_when_account_unknown(tmp_path):
    path = _write(tmp_path, {"a": {"roleArn": ROLE, "runtimeArn": RUNTIME}})
    assert load_runtime("personal", None, path) == {}


def test_other_target_or_missing_file(tmp_path):
    path = _write(tmp_path, {"a": {"roleArn": ROLE}}, target="other")
    assert load_runtime("personal", "111111111111", path) == {}
    assert load_runtime("personal", "111111111111", tmp_path / "nope.json") == {}


def test_ambiguous_when_multiple_runtimes(tmp_path):
    path = _write(tmp_path, {"a": {"roleArn": ROLE}, "b": {"roleArn": ROLE}})
    assert load_runtime("personal", "111111111111", path) == {}
