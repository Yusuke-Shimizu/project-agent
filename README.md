# project-agent

案件の decision / knowledge を根拠付きで参照する Slack 常駐エージェント（v1 Project
Context Agent）。技術勉強会の登壇デモとして作っている。

段階的に積み上げる。**1 段 = 1 つの差し替え、判定は毎回 `run_demo_script.py` の全問 PASS。**
現在 **L4b（起案ツールを Gateway に載せた）まで完了**。

| 段 | 中身 | 状態 |
| --- | --- | --- |
| L0 | ローカルの Strands + `knowledge_base/` 直読み。台本 4 問に根拠付きで答えられる | ✅ |
| L1a | 正本を S3 に置く（読み口は直読みのまま。KB はまだ作らない） | ✅ |
| L1b | Managed KB を作って Ingestion（`search` はまだ差し替えない） | ✅ |
| L1c | `search` の中身を KB の Retrieve に差し替え | ✅ |
| L1d | AgentCore Runtime にデプロイ | ✅ |
| L2 | Slack App + API GW + Lambda×2 | ✅ |
| L3a | ツールを Lambda に出し Gateway の MCP ターゲットとして公開（エージェントは繋がない） | ✅ |
| L3b | エージェントを Gateway 経由の MCP に差し替え | ✅ |
| L4a | 起案ツールと Lambda（`propose_knowledge` / `propose_append`）。Gateway には載せない | ✅ |
| L4b | Gateway に 2 つめのターゲットとして載せる（`tools/list` が 4 つになる） | ✅ |

## 構成

| パス | 中身 |
| --- | --- |
| [knowledge_base/](knowledge_base/) | Bedrock Knowledge Base のデータソース。デモ用の**完全架空**案件データ。仕様は [knowledge_base/README.md](knowledge_base/README.md) |
| [code/tools/core.py](code/tools/core.py) | ツールの実体（`search_project_knowledge` / `get_document`）。L0〜L3 で I/F を変えない |
| [code/tools/local_tools.py](code/tools/local_tools.py) | Strands `@tool` の薄いラッパ（L0〜L2 の呼ばれ方） |
| [code/tools/lambda_handler.py](code/tools/lambda_handler.py) | Gateway の Lambda ターゲット用の薄いラッパ（L3 の呼ばれ方） |
| [code/tools/gateway.py](code/tools/gateway.py) | Gateway に MCP で繋ぐ側。SigV4 署名とエンドポイントの解決 |
| [code/runtime/prompts.py](code/runtime/prompts.py) | 出力契約（3 ブロック + 不変ルール 5 つ） |
| [code/runtime/agent.py](code/runtime/agent.py) | Agent の組み立て。L1 で AgentCore のラッパを足す |
| [code/scripts/ask.py](code/scripts/ask.py) | L0 の入口（CLI）。L2 で Slack に置き換わる |
| [code/scripts/run_demo_script.py](code/scripts/run_demo_script.py) | 台本 4 問の連続実行と判定 |
| [code/scripts/seed_knowledge.py](code/scripts/seed_knowledge.py) | 正本を S3 に同期し `.metadata.json` を生成し、KB の Ingestion まで回す |
| [code/scripts/validate_knowledge.py](code/scripts/validate_knowledge.py) | 正本の規約検証（doc_id の一意性・`supersedes` の対称性・ファイル名との一致・置き場所と型の一致・`topic` の allowlist）。`--root` で**別リポジトリの正本**も検証できる |
| [code/scripts/check_retrieve.py](code/scripts/check_retrieve.py) | KB の引き当てだけを確かめる（エージェントを通さない） |
| [code/tools/writeback.py](code/tools/writeback.py) | 書き戻し（起案）の実体。`propose_knowledge` / `propose_append`。**PR を立てるところで止まり、マージする API は呼ばない** |
| [code/tools/writeback_handler.py](code/tools/writeback_handler.py) | 起案 Lambda の薄いラッパ（`lambda_handler.py` と同じ形） |
| [code/scripts/check_propose.py](code/scripts/check_propose.py) | 起案をエージェントを通さず確かめる（`--dry-run` は GitHub に触らない） |
| [docs/github_app.md](docs/github_app.md) | 起案に使う GitHub App の作り方（**作成はブラウザでしかできない**） |
| [code/scripts/check_gateway.py](code/scripts/check_gateway.py) | Gateway の MCP を直接叩いて確かめる（エージェントを通さない） |
| [code/scripts/teardown.sh](code/scripts/teardown.sh) | デモ用リソースの後片付け |
| [code/slack/ingress.py](code/slack/ingress.py) | Slack の受け口。署名検証して worker に非同期で投げ、即 200 を返す |
| [code/slack/worker.py](code/slack/worker.py) | 「考え中…」を先に投げ、`InvokeAgentRuntime` の結果で `chat.update` する |
| [infrastructure/](infrastructure/) | CDK (Python)。`KaiKnowledgeStack` が S3 と Managed KB、`KaiToolsStack` がツール Lambda と Gateway、`KaiSlackStack` が Slack の入口を持ち、`KaiWritebackStack` が起案 Lambda と GitHub App のシークレット箱を持つ |
| [code/runtime/app.py](code/runtime/app.py) | AgentCore Runtime の入口。`build_agent()` を呼ぶだけ |
| [agentcore/](agentcore/) | AgentCore CLI の設定と CDK。`aws-targets.json` は各自で作る |
| [.github/workflows/seed-knowledge.yml](.github/workflows/seed-knowledge.yml) | main へのマージで `seed_knowledge.py` → `check_retrieve.py` を回す。PR では front matter の検証だけ |

## セットアップ

clone 後に一度だけ実行する。どちらも git config / direnv のローカル設定なので、
リポジトリに設定ファイルが入っていても自動では有効にならない。

```sh
direnv allow                          # .envrc を許可する
git config core.hooksPath .githooks   # pre-commit hook を有効にする
```

依存ツール:

```sh
brew install direnv gitleaks
```

`direnv` は shell hook の設定も必要（`eval "$(direnv hook zsh)"` を `.zshrc` に）。

## ローカルで動かす

```sh
uv sync --extra dev
```

ツール単体（AWS 不要）:

```sh
uv run python -m tools.core "マルチテナント 物理分離"
uv run python -m tools.core --doc DEC-003a
uv run pytest
```

エージェント（Bedrock を呼ぶ。ツールはプロセス内 `@tool`、正本は `knowledge_base/` 直読み）:

```sh
uv run python code/scripts/ask.py "非同期処理は Step Functions で組む予定です"
uv run python code/scripts/run_demo_script.py --repeat 3
```

## 構築手順（AWS に全部作る）

L4b まで済んだ状態を一度に作る順番。段ごとの経緯は上の表のとおりで、ここでは追わない。
CDK CLI は `npx -y aws-cdk@2.1134.0` で固定している（`aws-cdk-lib` 2.263 が CLI 2.1134
以上を要求し、グローバルに入れた CLI がそれより古いことがあるため）。

順番が決まっている理由は 2 つ。**KB ID は Runtime の環境変数に要り、Runtime のロール ARN は
KB・Tools スタックの権限付与に要る**。なので KB → Runtime → 残り全部、の順になる。

### 1. KB を作って正本を入れる

```sh
npx -y aws-cdk@2.1134.0 deploy KaiKnowledgeStack
uv run python code/scripts/seed_knowledge.py
```

`seed_knowledge.py` は S3 に同期し、Ingestion job を起こして完了まで待つ（`--no-ingest`
で同期だけ）。バケット名はスタックの出力から自動で引く。スタックの出力 `KnowledgeBaseId`
を**控える**（`SeedKnowledgeRoleArn` も 7 で使う）。

この時点では Runtime がまだ無いので、synth 冒頭の `runtimeRoleArn が無い` 警告は無視してよい。

### 2. AgentCore Runtime をデプロイする

[agentcore/agentcore.json](agentcore/agentcore.json) の `envVars` の `KAI_KB_ID` を
1 で控えた ID に書き換える（`KAI_SEARCH=kb` / `KAI_KNOWLEDGE_SOURCE=s3` /
`KAI_TOOLS=gateway` は設定済み）。

```sh
cp agentcore/aws-targets.json.example agentcore/aws-targets.json   # 自分のアカウントを書く
npx -y @aws/agentcore@latest deploy --target personal --yes
```

出力の **RoleArn と RuntimeArn を控える**。Gateway はまだ無いが、ツールは実行時に
`tools/list` で拾うので、あとから Gateway を作れば Runtime の再デプロイは要らない。

### 3. Runtime のロール ARN を固定する

```sh
echo 'export KAI_RUNTIME_ROLE_ARN=<RoleArn>' >> .envrc.local && direnv allow
```

以降の CDK デプロイはすべてこれを読む。**付け忘れると Runtime ロールの権限が差分として
消える**（`bedrock:Retrieve` / `s3:GetObject` / `InvokeGateway` / `DescribeStacks`）。
CDK は成功してしまい、エージェントが 500 を返すまで気づけない。`cdk diff` に
`[-] AWS::IAM::Policy RuntimeRole/Policy` が出たらそれ。`KaiWritebackStack` は
`KaiToolsStack` → `KaiKnowledgeStack` に依存するので、**どのスタックを指定しても
3 つとも更新される**（2026-08-09 にこれで台本が 0/8 になった）。

`-c runtimeRoleArn=<RoleArn>` を毎回付けても同じだが、環境変数の方が付け忘れない。

### 4. 残りのスタックを全部デプロイする

```sh
npx -y aws-cdk@2.1134.0 deploy --all -c runtimeArn=<RuntimeArn> -c writebackTarget=on
```

これで次が揃う:

| スタック | 中身 |
| --- | --- |
| `KaiKnowledgeStack` | S3・Managed KB・Runtime ロールへの読み取り権限・CI 用の OIDC ロール |
| `KaiToolsStack` | ツール Lambda と Gateway（インバウンド認証は `AWS_IAM`。Cognito は使わない） |
| `KaiWritebackStack` | 起案 Lambda と GitHub App のシークレット箱。`writebackTarget=on` で Gateway の 2 つめのターゲットに載る |
| `KaiSlackStack` | API GW + ingress / worker Lambda と Slack のシークレット箱。`runtimeArn` を渡したときだけ作られる |

Runtime ロールには `s3:PutObject` を与えない（エージェントは read-only。§5.2）。

### 5. 秘密値を入れる（本人が手で）

`KaiSlackStack` と `KaiWritebackStack` は **Secrets Manager の箱だけ作り、値は入れない**
（`REPLACE_ME` のまま）。

Slack:

```sh
aws secretsmanager put-secret-value --secret-id kai/slack \
  --secret-string '{"bot_token":"xoxb-...","signing_secret":"..."}'
```

GitHub App: 作成と秘密鍵の投入は [docs/github_app.md](docs/github_app.md) にまとめてある
（**App の作成はブラウザでしかできない**）。正本は別リポジトリ
（[kai-knowledge](https://github.com/Yusuke-Shimizu/kai-knowledge)）で、ruleset で
「PR 必須・承認 1 件・必須チェック 2 つ」を掛けている。**起案は PR を立てるところまでで、
マージするのは人。**

### 6. Slack App を設定する

- 出力された `SlackEventsUrl` を **Event Subscriptions** の Request URL に登録する
- **Subscribe to bot events に `app_mention` を足して Save** し、**Reinstall to Workspace** する
- スコープは `app_mention:read` と `chat:write`
- **Socket Mode は Off にする。** ON のままだと Slack は WebSocket でしか配信せず、
  Request URL が Verified でも API Gateway には何も届かない（§10-22）

### 7. 正本の同期を CI に任せる

```sh
gh secret set AWS_SEED_ROLE_ARN --body <KaiKnowledgeStack の SeedKnowledgeRoleArn>
```

以降、`knowledge_base/` を触る PR が main にマージされると
[seed-knowledge.yml](.github/workflows/seed-knowledge.yml) が `seed_knowledge.py` →
`check_retrieve.py` を流し、**引き当てまで**確かめる（Ingestion が COMPLETE でも引けるとは
限らないため）。PR の側では AWS に触らず `--dry-run` で front matter を検証するだけなので、
壊れた Markdown は**マージ前に**落ちる。

ロールは GitHub の OIDC で引き受ける（アクセスキーは置かない）。信頼するのは
**このリポジトリの main の ref だけ**で、権限も `knowledge_base/` prefix への
読み書きと Ingestion job の起動に限る。`raw/` には触れない。

別のリポジトリで使うなら、信頼する `sub` の prefix を確認して差し替える:

```sh
gh api /repos/<owner>/<name>/actions/oidc/customization/sub   # sub_claim_prefix を見る
npx -y aws-cdk@2.1134.0 deploy KaiKnowledgeStack -c githubSubPrefixes=<その値>
```

GitHub は prefix を名前ベース（`repo:owner/name`）から ID ベース
（`repo:owner@123/name@456`）へ移行中で、**どちらが発行されるかはリポジトリごとに違う**。
食い違うと `Not authorized to perform sts:AssumeRoleWithWebIdentity` で落ちる。
OIDC プロバイダはアカウントに 1 つしか作れないため CDK では作らず ARN で参照している。
無いアカウントで使うなら先に `aws iam create-open-id-connect-provider` が要る。

### 8. 確かめる

下から順に、**エージェントを通さない確認を先に**やる。落ちた層がそのまま分かる。

```sh
uv run python code/scripts/check_retrieve.py --show           # KB の引き当て
uv run python code/scripts/check_gateway.py                   # Gateway の tools/list が 4 つ出ること
uv run python code/scripts/check_propose.py --dry-run         # 起案の受け付けない側（GitHub に触らない）
uv run python code/scripts/run_demo_script.py --runtime --repeat 3   # Runtime で台本 4 問
```

`run_demo_script.py` は台本 4 問（矛盾／superseded／暗黙知／根拠なし）を流し、
期待する doc_id を根拠に挙げているかを機械的に判定する。**当日前にこれを複数回流して
回答が安定していることを確認する。**

最後に Slack でボットにメンションする。返事が無ければ ingress のログを見る
（**API Gateway に到達していなければ Slack 側の設定**）:

```sh
aws logs tail /aws/lambda/<SlackIngress の関数名> --follow
```

## 運用

### doc を消したとき

**doc を消した回は、索引からも消えたことを確認してから終わる。** Ingestion job が
「削除 0 件」で COMPLETE したのに索引には残っていた、という取りこぼしを一度観測して
いるため（間欠的で、同じ手順でも再現しない）。放っておくと**正本から消えた doc が
エージェントの検索で返り続ける**ので、静かに間違える。

`seed_knowledge.py` は確認して消えていればそれで終わり（Ingestion は 1 回）。残っていた
ときだけ取り込み直してもう一度確認し、それでも残れば異常終了する。**回数ではなく状態で
判断する**ので、「消えたはずだが確認していない」状態にはならない。

### 一部を元に戻す（退避ライン）

| 戻したいもの | やり方 | Runtime 再デプロイ |
| --- | --- | --- |
| 起案ツールをエージェントから隠す（L4a 相当） | `npx -y aws-cdk@2.1134.0 deploy --all -c runtimeArn=<RuntimeArn> -c writebackTarget=off` | 不要（`tools/list` が 2 つに戻る） |
| ツールをプロセス内 `@tool` に戻す（§4.3） | `agentcore.json` の `KAI_TOOLS` を `local` にしてデプロイし直す | 要 |

`KAI_TOOLS` を切り替えても**同じコードのまま**で、差し替わるのはツールの呼ばれ方だけ。
`core.py` の I/F も `prompts.py` も動かない。

ローカルから段ごとの読み口を試すときは環境変数で切り替える
（`KAI_KNOWLEDGE_SOURCE=s3` で S3 直読み、`KAI_SEARCH=kb KAI_KB_ID=...` で KB の Retrieve）。

## 環境変数

| 変数 | 既定 | 用途 |
| --- | --- | --- |
| `KAI_KNOWLEDGE_SOURCE` | `local` | 正本の読み口。`s3` に切り替えると S3 を読む |
| `KAI_KNOWLEDGE_BUCKET` | — | `s3` のときのバケット名 |
| `KAI_SEARCH` | `local` | 検索の実装。`kb` にすると Managed KB の Retrieve を使う |
| `KAI_TOOLS` | `local` | ツールの呼ばれ方。`gateway` にすると Gateway 経由の MCP になる |
| `KAI_GATEWAY_URL` | — | 省略時は `KaiToolsStack` の出力から引く |
| `KAI_KB_ID` | — | `kb` のときの Knowledge Base ID |
| `KAI_RERANK` | `managed` | マネージド reranker。`none` で切る |
| `KAI_MODEL_ID` | `global.anthropic.claude-sonnet-5` | Bedrock の推論プロファイル |
| `KAI_WRITEBACK_REPO` | `Yusuke-Shimizu/kai-knowledge` | 起案の PR を出す先 |
| `KAI_WRITEBACK_BASE` | `main` | PR の宛先ブランチ |
| `KAI_GITHUB_APP_SECRET_ID` | `kai/github-app` | GitHub App の App ID と秘密鍵 |
| `KAI_PROPOSAL_LABEL` | `proposed-by-agent` | 起案 PR に付けるラベル |
| `KAI_MAX_OPEN_PROPOSALS` | `5` | open な起案がこれ以上あれば起案しない |
| `AWS_REGION` | `ap-northeast-1` | リージョン |

## AWS

このリポジトリでの作業は AWS の `personal` プロファイルを既定で使う。
`--profile` を毎回指定する必要はない。

| ファイル | 効く範囲 |
| --- | --- |
| [.envrc](.envrc) | ターミナル。direnv がこのディレクトリで `AWS_PROFILE` を設定する |
| [.claude/settings.json](.claude/settings.json) | Claude Code が実行するコマンド |

`.claude/settings.json` の変更はセッションを開始し直すまで反映されない。

## 秘匿情報の扱い

**public リポジトリなので、認証情報をコミットしないこと。**

環境変数として秘匿値が必要になったら `.envrc.local` に書く。gitignore 済みで、
direnv が `.envrc` から自動で読み込む。

多層で防いでいる:

1. [.gitignore](.gitignore) — `.env*`、鍵ファイル、`.envrc.local` を追跡対象から外す
2. [.githooks/pre-commit](.githooks/pre-commit) — コミット前に gitleaks でステージ済み差分を検査する
3. [.gitleaks.toml](.gitleaks.toml) — 検出ルール。gitleaks の既定ルールは AWS
   アクセスキーと秘密鍵ブロックを検出しないため、ここで補っている
4. GitHub の secret scanning / push protection — push 時のサーバー側チェック

pre-commit hook は `--no-verify` で回避でき、clone 先では設定するまで動かない。
事故防止であって保証ではないので、最後の砦は GitHub 側という前提で扱う。

gitleaks が誤検知したときは、該当行末に `gitleaks:allow` コメントを付けるか、
出力された Fingerprint を `.gitleaksignore` に追記する。
