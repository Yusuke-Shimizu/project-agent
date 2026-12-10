# MCP クライアントを `streamable_http_client` に移す

Gateway に MCP で繋ぐ側（`code/tools/gateway.py`）が使っている
`streamablehttp_client(url, auth=...)` が**非推奨**になった。後継の
`streamable_http_client` には **`auth` 引数が無い**ので、そのままでは移せない。

## いまの扱い：**コードは触っていない。上限で止めてある**

`pyproject.toml` に `mcp>=1.23.0,<2.0.0` を置いた（修正 3 のみ適用済み）。
**mcp 1.x に留まる限り旧 API はそのまま動く**ので、コード側の書き替え
（修正 1・2）は**見送った**。いまは非推奨の警告が出るだけの状態。

一度書いて動かしたうえで revert してあるので、下に手順をそのまま残す。
**着手の合図は mcp 2 に上げたくなったとき**＝上記の上限を外すとき。

| | 内容 | 状態 |
|---|---|---|
| 修正 1 | `code/tools/gateway.py` | **未適用**（revert 済み） |
| 修正 2 | `code/scripts/check_gateway.py` | **未適用**（revert 済み） |
| 修正 3 | `pyproject.toml` の依存宣言 | **適用済み** |

急ぎでないと判断した理由は 2 つ。**①** 旧 API は 1.x では生きている。
**②** strands 1.50.2 自身が旧名をモジュールレベルで import しているので、
**mcp 2 にはこちらの都合では上げられない**（strands が追従するまで待つしかない）。
つまり期限を切っているのは strands 側で、こちらが先に走る意味が薄い。

---

## 症状

```python
# 旧（非推奨）
streamablehttp_client(url, auth=SigV4(region))

# 新（auth が無い）
async def streamable_http_client(
    url: str,
    *,
    http_client: httpx.AsyncClient | None = None,
    terminate_on_close: bool = True,
)
```

後継は `headers` / `timeout` / `sse_read_timeout` / `auth` を全部捨てて
**`http_client` 1 本に寄せた**。署名を差す先がトランスポートから httpx の
クライアントに移っただけで、`SigV4` クラス自体は変更不要。

旧経路も内部では結局 `create_mcp_http_client(..., auth=auth)` で
`httpx.AsyncClient` に付けていた（`streamable_http.py:709`）。
**署名の付き方は前後で同一**で、実質の差分は「誰がクライアントを閉じるか」だけ。

### 落とし穴：渡したクライアントは閉じてもらえない

```python
client_provided = http_client is not None
...
if not client_provided:
    await stack.enter_async_context(client)   # 渡した場合はここに入らない
```

strands の `MCPClient` は `async with self._transport_callable()` するだけなので、
素朴に `MCPClient(lambda: streamable_http_client(url, http_client=...))` と書くと
**httpx クライアントが閉じられず接続が漏れる**。クライアントの生存期間ごと
1 つの context manager に包む必要がある。

---

## 修正 1：`code/tools/gateway.py`（未適用）

`_sigv4_transport()` を足して、`build_mcp_client()` をそれ経由にする。

```python
@contextlib.asynccontextmanager
async def _sigv4_transport(url: str, region: str):
    from mcp.client.streamable_http import streamable_http_client

    async with httpx.AsyncClient(
        auth=SigV4(region),
        follow_redirects=True,
        timeout=httpx.Timeout(30.0, read=300.0),
    ) as http_client:
        async with streamable_http_client(url, http_client=http_client) as streams:
            yield streams


def build_mcp_client():
    from strands.tools.mcp import MCPClient

    region = os.environ.get("AWS_REGION", "ap-northeast-1")
    url = resolve_gateway_url(region)
    return MCPClient(lambda: _sigv4_transport(url, region))
```

- `import contextlib` を追加
- `timeout` は `create_mcp_http_client()` の既定と同値（全体 30 秒 / SSE の read だけ
  300 秒）。定数のある `mcp.shared._httpx_utils` は private なので書き写す
- `SigV4` と `SIGNED_HEADERS` は**1 文字も変えていない**

## 修正 2：`code/scripts/check_gateway.py`（未適用）

同じ `_sigv4_transport()` を置いて、呼び出しを差し替える。

```python
- from mcp.client.streamable_http import streamablehttp_client
+ from mcp.client.streamable_http import streamable_http_client

- async with streamablehttp_client(url, auth=SigV4(region)) as (read, write, _):
+ async with _sigv4_transport(url, region) as (read, write, _):
```

このスクリプトは「エージェントを通さない切り分け用」として意図的に
スタンドアロンなので、`SigV4` の重複はそのまま維持する（共通化しない）。

## 修正 3：`pyproject.toml` の `dependencies`（適用済み）

```toml
dependencies = [
    "strands-agents>=1.50.2",
    # gateway.py が直 import する。strands 経由で入ってはいるが、
    # Runtime は dependencies だけを見るので自分で宣言する
    "mcp>=1.23.0,<2.0.0",
    "httpx>=0.28.1,<1.0.0",
    ...
]
```

実際の注釈は `pyproject.toml` 側に書いてある。以下はその要約。

**なぜ要るか。** `gateway.py` は `mcp` と `httpx` を直 import しているのに、
どちらも `dependencies` に無く、今は strands 経由でぶら下がっているだけ。
そして **AgentCore Runtime の CodeZip は `dependencies` だけを見る**
（`uv.lock` も `optional-dependencies` も読まれない）。つまり
ローカルは `uv.lock` の mcp 1.29.0 で固定されている一方、
**Runtime は毎回その時点の最新 mcp に寄る。** 旧 API のまま置くなら、
上限を宣言していないとここが期限の無い時限装置になる。

**上限 `<2.0.0` は必須。** mcp 2.x は `streamablehttp_client` を非推奨ではなく
**削除**した（import すると ImportError）。strands 1.50.2 自身が
`mcp_client.py:34` で旧名をモジュールレベルで import しているので、
mcp 2 が入ると strands ごと起動時に落ちる。今は strands の
`mcp<2.0.0,>=1.23.0` が壁になっているが、自分で持てば strands を上げたときの
事故も防げる。

**下限 `>=1.23.0` は strands の指定と同値**で、追加の制約にはならない。
旧 API は 1.x の全域で動くので下限を上げる理由が無い。
修正 1・2 を入れる場合だけ、後継 API がある版まで上げる必要がある
――**それが何版かは特定できていない**（リリースノートを当たったが該当の記載に
行き着けず）ので、そのときは動作確認が取れた版を下限にする。手元で確認したのは
1.29.0。

**`httpx` の範囲は strands の指定と同じ**なので、解決結果は今日の時点では
変わらない。直接依存だと明示して、strands が httpx を落としても Runtime が
壊れないようにするためだけに書く。

---

## 補足：strands を固定しても mcp は止まらない

今回の変更は mcp 側のもので、strands は噛んでいない。strands 1.50.2 の指定は
`mcp<2.0.0,>=1.23.0` という広い範囲なので、strands を釘付けしても mcp は
1.23〜1.x の中で動ける。**握る相手は strands ではなく mcp。**

なお新しめの mcp では「**渡した client の `follow_redirects` が MCP リクエストに
使われなくなり**、リダイレクトは同一 scheme/host/port のみ追従」という変更が
入っている。1.29.0 にはまだ無い（`_httpx_utils.py:70` でそのまま設定されるだけ）。
自前クライアントを渡す方式はこういう意味変更を拾いやすいので、
上限を自分で持っておく理由がここにもある。

---

## 修正 3 の検証（済み）

- `pytest` 170 件 全パス
- TOML としてパースできること、`uv.lock` の実測（mcp 1.29.0 / httpx 0.28.1 /
  strands 1.50.2）が新しい指定を満たすことを確認。**バージョンは動かない**

**残り。`uv lock` の再生成。** `uv.lock` は `[[package]] project-agent` の
`dependencies` と `requires-dist` にプロジェクト自身の要求を記録しているので、
`mcp` と `httpx` の行が足されるまで pyproject と食い違う。

```bash
uv lock
```

## 修正 1・2 を入れるときの検証（参考）

一度適用して確認したときの結果。

- `pytest` 170 件 全パス
- `-W error::DeprecationWarning` 付きで両ファイルを import し、
  `_sigv4_transport()` を実際に開いてストリーム 3 本が返るところまで確認（警告なし）
- **実 Gateway への接続は未確認のまま revert した**

```bash
uv run python code/scripts/check_gateway.py
```

### 進行順の注意

着手するなら `tools/list` が 2 のうちに上のスクリプトを通すこと。L4b（起案を
Gateway の 2 つめのターゲットに登録）を先にやると `tools/list` が 2 → 4 になり、
失敗したとき「ターゲット登録のせい」か「トランスポート差し替えのせい」かを
切り分けられない。`-c writebackTarget=off` で戻しても原因が 1 つに絞れなくなる。

影響範囲は下表のとおり。**L4a はこの修正を一切通らない。**

| 段 | 修正 1・2 を通るか | 根拠 |
|---|---|---|
| L4a（起案 Lambda / PR が立つか） | 通らない | `check_propose.py` は `tools.writeback` を直 import。MCP もエージェントも経由しない |
| 起案 Lambda の実行時 | 通らない | `tools/__init__.py` は空、`writeback_handler.py` は `tools.writeback` だけ import。資材に `gateway.py` は入るが読まれない |
| エージェント経路（既定） | 通らない | `KAI_TOOLS` の既定が `local` |
| L4b（Gateway に 2 つめのターゲット） | **通る** | `check_gateway.py` と `KAI_TOOLS=gateway` が両方 MCP 経路 |
