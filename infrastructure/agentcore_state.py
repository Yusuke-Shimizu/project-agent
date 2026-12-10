"""AgentCore CLI のデプロイ状態（`agentcore/.cli/deployed-state.json`）を読む。

Runtime は AgentCore CLI（別の CDK アプリ）が作るので、そのロール ARN と Runtime ARN は
こちらの CDK からは見えない。以前は `-c runtimeRoleArn=...` / `-c runtimeArn=...` で
手渡ししていたが、CLI がデプロイのたびにこのファイルへ書き出しているので、それを読めば
`cdk deploy --all` 1 回で済む。

**このファイルはリポジトリにコミットされている**（AgentCore CLI の既定）。clone した
別アカウントの人が使うと、他人の ARN を拾ってしまう。だから ARN のアカウントが
デプロイ先（`CDK_DEFAULT_ACCOUNT`）と一致するときだけ返す。
"""

from __future__ import annotations

import json
import pathlib

DEFAULT_PATH = (
    pathlib.Path(__file__).resolve().parents[1] / "agentcore" / ".cli" / "deployed-state.json"
)


def _account_of(arn: str) -> str | None:
    parts = arn.split(":")
    return parts[4] if len(parts) > 5 and parts[4] else None


def load_runtime(
    target: str,
    account: str | None,
    path: pathlib.Path = DEFAULT_PATH,
) -> dict[str, str]:
    """target の Runtime の `roleArn` / `runtimeArn` を返す。使えなければ空 dict。

    Runtime が 1 つでないときは、どれに権限を付けるべきか決められないので空にする。
    """
    try:
        state = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}

    runtimes = (
        state.get("targets", {}).get(target, {}).get("resources", {}).get("runtimes", {})
    )
    if len(runtimes) != 1:
        return {}
    runtime = next(iter(runtimes.values()))

    found = {
        key: runtime[key]
        for key in ("roleArn", "runtimeArn")
        if isinstance(runtime.get(key), str) and runtime[key]
    }
    if not account:
        # デプロイ先が分からないなら、他人の ARN かどうかも判断できない
        return {}
    return {k: v for k, v in found.items() if _account_of(v) == account}
