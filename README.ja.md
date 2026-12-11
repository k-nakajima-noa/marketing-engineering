# Marketing Engineering skills for Claude（日本語）

[English](README.md)

日々のマーケティング業務を、Claude と一緒に回せる「仕組み」に変える16個のスキルです。対象は、競合監視、成長分析、広告、SNS、SEO、AI検索での引用、CVR改善、アウトリーチ、利用・課金の促進です。

- **一意に決まる処理はスクリプトが行います。** データの取得、集計、前回との比較、統計検定は、同梱の Python スクリプト（標準ライブラリのみ）が行うので、結果を再現できます。
- **判断は Claude が行います。** 変化の読み取り、訴求の選択、文章やコードの作成を担当します。
- **決定はあなたが行います。** 公開・投稿・送信・広告の変更・プロダクトの変更は、必ずチャットであなたの承認を得てから行います。定期実行は下書きまでで止まります。
- **既定ではお金を使いません。** 有料の API とサービスの上限は 0 です。使う場合は、Claude が警告し、公式の料金で試算し、いくらまで許可するかを聞きます。スクリプトは、承認された額を超える呼び出しをしません。
- **データは非公開のままです。** 結果は、あなたが持つ別の非公開リポジトリに保存し、このリポジトリには保存しません。

## スキル一覧

| スキル | 内容 | 無料の経路 | 有料の経路（依頼したときだけ） |
|---|---|---|---|
| `mkt-00-context` | データ用リポジトリの準備、プロダクトの基本情報の記録、費用の上限の管理 | - | - |
| `mkt-01-competitor-watch` | 競合のページ・料金・リリース・採用・SNS・広告を追い、打ち出し方の修正案を出す | Webページ、前回との差分 | X API |
| `mkt-02-growth-strategy` | 認知から課金までの詰まっている段階を特定し、成功の基準付きで施策を提案する | GA4、自社DB、統計検定 | データ集約サービス |
| `mkt-03-competitor-ads` | 長く配信されている競合広告と繰り返される訴求を見つけ、自社の台本と制作指示を作る | 広告ライブラリのサイトとAPI | 広告調査サービス |
| `mkt-04-ad-rotation` | CVR が落ちたクリエイティブを検出し、承認後に予算を変えずに入れ替える | Meta・Google 広告のレポートAPI | データ連携サービス |
| `mkt-05-social-content` | ジャンルで伸びている投稿を分析し、台本を作り、自社の結果から学ぶ | YouTube API、Instagram インサイト、公開ページ | X API |
| `mkt-06-social-listening` | 見込み客の不満や質問をまとめ、投稿の題材・訴求・FAQ にする | Web検索 | X API |
| `mkt-07-seo-articles` | キーワード調査、検索意図の整理、執筆、CMS への下書き保存 | Search Console、Web検索、WordPress | SEOツール |
| `mkt-08-programmatic-seo` | データからページを生成し、少数から公開し、需要のあるテーマを広げる | テンプレート、Search Console | SEOツール |
| `mkt-09-rank-recovery` | 順位の低下を検知してリライトし、回復を追う | Search Console | SEOツール |
| `mkt-10-ugc-variants` | 当たった動画を1要素ずつ変えて展開し、比較する（先に権利を確認） | 企画、無料の編集、統計 | AI動画・音声サービス |
| `mkt-11-earned-media` | 比較記事や取材募集を見つけ、資料を用意し、承認を得た依頼を1件ずつ送る | Web検索、管理表 | プレス向けデータベース |
| `mkt-12-ai-search-citations` | AI の回答で自社と競合がどれだけ言及・引用されるかを測り、コンテンツを提案する | Claude 自身の検索による回答 | OpenAI・Perplexity の API |
| `mkt-13-cvr-improvement` | LP の離脱を見つけ、コードで直し、効果を確かめる | GA4、統計 | テスト・録画ツール |
| `mkt-14-outreach` | 課題が表に出ている見込み客に、1件ずつ承認を得た個別の文面を送り、反応をシグナル別に分析する | Web検索、スパム防止付きの管理表 | 連絡先データベース |
| `mkt-15-lifecycle` | 行動に合わせた案内をプロダクトに組み込み、問い合わせから改善する | ルールの検証、対象人数の試算、問い合わせの分類 | 配信サービス |

どのスキルも単独で動くので、どこで作ったプロダクトにも使えます。自分の開発フローの適切な段階から呼ぶこともできます。例えば、立ち上げ時に `mkt-00`・`mkt-01`・`mkt-06`・`mkt-12`、計測やオンボーディングの設計時に `mkt-13`・`mkt-15`、リリース時にその他を使います。

## インストール

### Claude Code（プラグイン）

```
/plugin install marketing-engineering --marketplace k-nakajima-noa/marketing-engineering
```

または、マーケットプレイスを追加してからインストールします。

```
/plugin marketplace add k-nakajima-noa/marketing-engineering
/plugin install marketing-engineering@marketing-engineering
```

### Claude アプリ（claude.ai・デスクトップ・モバイル）

1. [最新のリリース](https://github.com/k-nakajima-noa/marketing-engineering/releases)から、使うスキルの ZIP をダウンロードします。`mkt-00-context` は必ず含めてください。
2. コード実行がオンになっていることを確認します（Settings → Capabilities）。
3. Customize → Skills →「+」→「Create skill」→「Upload a skill」で ZIP を1つずつアップロードします。

### 手動

`skills/` の下のフォルダを `~/.claude/skills/` にコピーします。

## 最初の実行

1. データ用の**非公開**リポジトリ（例: `marketing-engineering-data`）を作り、Claude から使えるようにします（clone するか、セッションに追加します）。
2. Claude に「<プロダクト名> のマーケティングを mkt-00 で準備して」と頼みます。データ用リポジトリの印を作り、`products/<slug>/` を作成し、既存の情報（サイト、`docs/PROJECT.md` など）を読んだうえで、足りない項目だけを質問します。
3. あとは各スキルを頼みます（例:「<プロダクト名> の競合監視をして」）。

## 通信先

スクリプトが通信するのは次のホストだけです。使うスキルに必要なものだけを許可してください。Claude アプリ、Claude Code のクラウド環境、手元の Claude Code それぞれでの許可手順は、各 `SKILL.md` の共通ルールに書いてあります。

| ホスト | 使うスキル |
|---|---|
| `*.googleapis.com` | Search Console、GA4、YouTube、Google 広告（02・04・05・07・08・09・13） |
| `graph.facebook.com`（`graph.instagram.com`） | Meta 広告ライブラリ、Meta 広告のレポートと配信状態、Instagram インサイト（03・04・05） |
| `api.x.com` | X API。有料の経路のみ（01・05・06） |
| `api.openai.com`、`api.perplexity.ai` | 12 の有料の経路 |
| 自社の WordPress のドメイン | 07 の下書き保存 |

## 認証情報

環境変数で渡すか、クラウド環境ではネットワークシークレットで渡します。リポジトリには入れないでください。

| 変数 | 用途 |
|---|---|
| `GOOGLE_ACCESS_TOKEN`、または `GOOGLE_REFRESH_TOKEN` + `GOOGLE_CLIENT_ID` + `GOOGLE_CLIENT_SECRET` | Search Console、GA4、Google 広告 |
| `GOOGLE_ADS_DEVELOPER_TOKEN`、`GOOGLE_ADS_LOGIN_CUSTOMER_ID` | Google 広告 |
| `YOUTUBE_API_KEY` | YouTube Data API |
| `META_ACCESS_TOKEN` | Meta 広告ライブラリ、Marketing API |
| `IG_ACCESS_TOKEN` | Instagram インサイト |
| `X_BEARER_TOKEN` | X API（有料） |
| `OPENAI_API_KEY`、`PERPLEXITY_API_KEY` | AI 検索の API（有料） |
| `WP_USER`、`WP_APP_PASSWORD` | WordPress への下書き保存 |
| `MKT_TIMEZONE`（任意） | データ用リポジトリにタイムゾーンの設定がない場合に使うタイムゾーン |

## 費用と安全性

- 費用の上限は、特定の依頼にあなたが金額を承認しない限り 0 です。承認は、料金の出典と為替レートとともに `budget.json` に記録され、依頼が終われば閉じます。
- スクリプトは有料の呼び出しのたびに費用を先に予約し、承認額を超える呼び出しと、単価が不明な呼び出しを拒否します。
- アウトリーチ（`mkt-14`）には次の制限があります。
  - 別の相手への同じような文面を拒否します。
  - 送信者の明記と配信停止の案内を必須にします。
  - 返信がない限り、1社に送るのは1通までです。
  - 1日の送信数の上限は、あなたが設定します。
- `mkt-10` は、同意の記録がない限り、人物の顔や声を変える企画を作りません。
- 個人情報は保存しません。ソーシャルリスニングは名前やアカウント名を捨て、問い合わせはマスクし、ライフサイクルの試算は人数だけを保存します。

## 責任ある利用

これらのスキルと一緒に使う各プラットフォームの利用規約と、適用される法令（広告、迷惑メール、個人情報、著作権、肖像権・パブリシティ権）を守る責任は利用者にあります。スキルはそれらを守るように作られており、回避するためのものではありません。大量の収集、レート制限やログインの回避、同意のない一斉送信には使わないでください。

## 開発

```
python3 tools/sync.py          # lib/common_rules.md と lib/mkt_common.py を各スキルにコピー
python3 -m pytest              # テスト（通信なし）
python3 tools/package.py       # dist/<skill>.zip を作成
claude plugin validate .       # プラグインとマーケットプレイスの定義を検証
```

- 正本は `lib/mkt_common.py` と `lib/common_rules.md` です。`skills/` 内のコピーは編集しないでください。
- [CONTRIBUTING.md](CONTRIBUTING.md) も参照してください。

## ライセンス

[Apache License 2.0](LICENSE)
