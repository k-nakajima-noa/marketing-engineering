# Marketing Engineering skills for Claude（日本語）

[English](README.md)

日々のマーケティング業務を、Claude と一緒に回せる「仕組み」に変える16個のスキルです。対象は、競合監視、成長分析、広告、SNS、SEO、AI検索での引用、CVR改善、アウトリーチ、利用・課金の促進です。

- **一意に決まる処理はスクリプトが行います。** データの取得（公開Webページも含む）、期間の計算、CSV の取り込み、集計、前回との比較、統計検定、記録と保存は、同梱の Python スクリプト（標準ライブラリのみ）が行うので、結果を再現できます。
- **判断は Claude が行います。** 変化の読み取り、訴求の選択、文章やコードの作成を担当します。
- **決定はあなたが行います。** 公開・投稿・送信・広告の変更・プロダクトの変更は、必ずチャットであなたの承認を得てから行います。定期実行は下書きまでで止まります。
- **既定ではお金を使いません。** 有料の API とサービスの上限は 0 です。使う場合は、Claude が警告し、公式の料金で試算し、いくらまで許可するかを聞きます。スクリプトは、承認された額を超える呼び出しをしません。
- **データは非公開のままです。** 結果は、あなたが持つ別の非公開リポジトリに保存し、このリポジトリには保存しません。

## スキル一覧

| スキル | 内容 | 無料の経路 | 有料の経路（依頼したときだけ） |
|---|---|---|---|
| `mkt-00-context` | データ用リポジトリの準備、プロダクトの基本情報の記録、費用の上限の管理 | - | - |
| `mkt-01-competitor-watch` | 競合のページ・料金・リリース・採用・SNS・広告を追い、打ち出し方の修正案を出す | Webページの取得（robots.txt に従う）、前回との差分 | X API |
| `mkt-02-growth-strategy` | 認知から課金までの詰まっている段階を特定し、成功の基準付きで施策を提案する | GA4、自社DB、統計検定 | データ集約サービス |
| `mkt-03-competitor-ads` | 長く配信されている競合広告と繰り返される訴求を見つけ、自社の台本と制作指示を作る | 広告ライブラリのサイトとAPI | 広告調査サービス |
| `mkt-04-ad-rotation` | クリック率または CVR が落ちたクリエイティブを検出し、承認後に予算を変えずに入れ替える | Meta・Google 広告のレポートAPI、広告管理画面の CSV | データ連携サービス |
| `mkt-05-social-content` | ジャンルで伸びている投稿を分析し、台本を作り、自社の結果から学ぶ | YouTube API、Instagram インサイト、分析画面の CSV、公開ページ | X API |
| `mkt-06-social-listening` | 見込み客の不満や質問をまとめ、投稿の題材・訴求・FAQ にする | Web検索 | X API |
| `mkt-07-seo-articles` | キーワード調査、検索意図の整理、執筆、CMS への下書き保存 | Search Console、検索上位ページの見出しの取得、サイトマップ、WordPress | SEOツール |
| `mkt-08-programmatic-seo` | データからページを生成し、少数から公開し、需要のあるテーマを広げる | テンプレート、公開状態の確認、Search Console | SEOツール |
| `mkt-09-rank-recovery` | 順位の低下を検知してリライトし、回復を追う | Search Console（前年同期・サイト全体との比較）、ページの公開状態の確認 | SEOツール |
| `mkt-10-ugc-variants` | 当たった動画を1要素ずつ変えて展開し、比較する（先に権利を確認） | 企画、ffmpeg による編集、統計 | AI動画・音声サービス |
| `mkt-11-earned-media` | 比較記事や取材募集を見つけ、資料を用意し、承認を得た依頼を1件ずつ送る | Web検索、管理表 | プレス向けデータベース |
| `mkt-12-ai-search-citations` | AI の回答で自社と競合がどれだけ言及・引用されるかを、1つの質問につき複数回聞いて測り、コンテンツを提案する | Claude が Web 検索をして答えた回答（各サービスとは分けて集計） | OpenAI・Perplexity の API |
| `mkt-13-cvr-improvement` | LP の離脱を見つけ、コードで直し、効果を確かめる | GA4（変更前後の数値も自動取得）、統計 | テスト・録画ツール |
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

## スキルごとにできることと必要なもの

多くのことは、設定なしで使えます。画面から書き出したファイルや、コピーした本文を Claude に渡すだけです。認証情報が要るのは、自動で取りたいものだけです。スキルを使い始めると、Claude が、今できることと、それ以外のことに必要な設定（何を、どこに、どの権限で入れるか、どのドメインを許可するか）を案内します（`mkt_common.py setup --data-repo <path> --product <slug> --skill <スキル名>`。`--probe` を付けると、無料の読み取りを1回ずつ行ってつながるかを確かめます）。キーをチャットで聞くことはありません。

<!-- BEGIN SKILL SETUP (generated from SKILL_SETUP in lib/mkt_common.py by tools/sync.py; do not edit here) -->
| スキル | できること | 必要なもの |
|---|---|---|
| `mkt-01-competitor-watch` | ブラウザでコピーした本文から、競合のページの変化を調べる | 設定: `competitors` |
| `mkt-01-competitor-watch` | 競合のページを自動で読む | 設定: `competitors`<br>許可するドメイン: 競合のサイト |
| `mkt-01-competitor-watch` | 競合の X の投稿を集める | 認証情報: X API (paid)<br>許可するドメイン: `api.x.com`<br>有料：依頼して金額を承認したときだけ |
| `mkt-02-growth-strategy` | ファイルに書き出した段階ごとの人数から、詰まっている段階を見つける | 設定: `funnel_stages` |
| `mkt-02-growth-strategy` | GA4 からファネルを読む | 設定: `funnel_stages`、`ga4_property_id`、`funnel_ga4_events`<br>認証情報: Search Console / GA4 / Google Ads (OAuth)<br>許可するドメイン: `analyticsdata.googleapis.com`、`oauth2.googleapis.com` |
| `mkt-03-competitor-ads` | 広告ライブラリのサイトからコピーした広告を分析する | 設定: `competitors` |
| `mkt-03-competitor-ads` | Meta 広告ライブラリ API から広告を取る | 設定: `competitors`<br>認証情報: Meta ads, Ad Library, Instagram (Facebook Login)<br>許可するドメイン: `graph.facebook.com` |
| `mkt-04-ad-rotation` | 広告管理画面から書き出した CSV で、効果が落ちた広告を見つける | 設定は不要 |
| `mkt-04-ad-rotation` | Meta 広告の数字を自動で取る | 設定: `ad_accounts.meta`<br>認証情報: Meta ads, Ad Library, Instagram (Facebook Login)<br>許可するドメイン: `graph.facebook.com` |
| `mkt-04-ad-rotation` | Google 広告の数字を自動で取る | 設定: `ad_accounts.google_ads`<br>認証情報: Search Console / GA4 / Google Ads (OAuth)、Google Ads developer token<br>許可するドメイン: `googleads.googleapis.com`、`oauth2.googleapis.com` |
| `mkt-04-ad-rotation` | 承認した Meta 広告を停止・再開する | 設定: `ad_accounts.meta`<br>認証情報: Meta ads, Ad Library, Instagram (Facebook Login)<br>許可するドメイン: `graph.facebook.com` |
| `mkt-05-social-content` | 分析画面から書き出した CSV で、自分の投稿を順位付けする | 設定は不要 |
| `mkt-05-social-content` | YouTube の動画と数字を取る | 認証情報: YouTube Data API<br>許可するドメイン: `www.googleapis.com` |
| `mkt-05-social-content` | 自分の Instagram の投稿のインサイトを取る | 設定: `social_accounts.instagram`<br>認証情報: Meta ads, Ad Library, Instagram (Facebook Login)<br>許可するドメイン: `graph.facebook.com` |
| `mkt-05-social-content` | X の投稿を集める | 認証情報: X API (paid)<br>許可するドメイン: `api.x.com`<br>有料：依頼して金額を承認したときだけ |
| `mkt-06-social-listening` | Web 検索で見つけた声や、コピーした声をグループに分ける | 設定: `listening_queries` |
| `mkt-06-social-listening` | X から声を集める | 設定: `listening_queries`<br>認証情報: X API (paid)<br>許可するドメイン: `api.x.com`<br>有料：依頼して金額を承認したときだけ |
| `mkt-07-seo-articles` | コピーした検索上位ページの見出しから、記事を計画して書く | 設定: `site_url`、`language` |
| `mkt-07-seo-articles` | 検索上位のページと自社のサイトマップを自動で読む | 設定: `site_url`<br>許可するドメイン: 自社サイト |
| `mkt-07-seo-articles` | Search Console の検索語を使う | 設定: `gsc_property`<br>認証情報: Search Console / GA4 / Google Ads (OAuth)<br>許可するドメイン: `searchconsole.googleapis.com`、`oauth2.googleapis.com` |
| `mkt-07-seo-articles` | 記事を WordPress に下書きとして保存する | 設定: `site_url`<br>認証情報: WordPress (application password)<br>許可するドメイン: 自社の WordPress のサイト |
| `mkt-08-programmatic-seo` | データとひな形からページを作る | 設定は不要 |
| `mkt-08-programmatic-seo` | Search Console でテーマごとの成果を測る | 設定: `site_url`、`gsc_property`<br>認証情報: Search Console / GA4 / Google Ads (OAuth)<br>許可するドメイン: `searchconsole.googleapis.com`、`oauth2.googleapis.com`、自社サイト |
| `mkt-09-rank-recovery` | ファイルに書き出した Search Console のデータから、順位が落ちたページを見つける | 設定は不要 |
| `mkt-09-rank-recovery` | Search Console から順位の低下と回復を調べる | 設定: `gsc_property`<br>認証情報: Search Console / GA4 / Google Ads (OAuth)<br>許可するドメイン: `searchconsole.googleapis.com`、`oauth2.googleapis.com`、自社サイト |
| `mkt-09-rank-recovery` | 書き直しを WordPress 向けの提案として保存する | 設定: `site_url`<br>認証情報: WordPress (application password)<br>許可するドメイン: 自社の WordPress のサイト |
| `mkt-10-ugc-variants` | 1か所だけ変えた動画の案を計画し、結果を比べる | 設定は不要 |
| `mkt-10-ugc-variants` | 編集した動画を書き出す | インストール: `ffmpeg`、`ffprobe` |
| `mkt-11-earned-media` | 掲載先を管理し、依頼を1件ずつ用意する | 設定: `competitors` |
| `mkt-12-ai-search-citations` | Claude が Web 検索から書いた回答で、言及と引用を測る | 設定: `ai_search_questions`、`brand_terms` |
| `mkt-12-ai-search-citations` | OpenAI のモデルに Web 検索付きで質問する | 設定: `ai_search_questions`、`brand_terms`<br>認証情報: OpenAI (paid)<br>許可するドメイン: `api.openai.com`<br>有料：依頼して金額を承認したときだけ |
| `mkt-12-ai-search-citations` | Perplexity に質問する | 設定: `ai_search_questions`、`brand_terms`<br>認証情報: Perplexity (paid)<br>許可するドメイン: `api.perplexity.ai`<br>有料：依頼して金額を承認したときだけ |
| `mkt-13-cvr-improvement` | ファイルの数字から、A/B テストや変更前後を判定する | 設定は不要 |
| `mkt-13-cvr-improvement` | GA4 から、ランディングページの離脱と変更前後を調べる | 設定: `funnel_stages`、`ga4_property_id`、`funnel_ga4_events`<br>認証情報: Search Console / GA4 / Google Ads (OAuth)<br>許可するドメイン: `analyticsdata.googleapis.com`、`oauth2.googleapis.com` |
| `mkt-13-cvr-improvement` | 訪問者が検索した言葉を見る（Search Console） | 設定: `gsc_property`<br>認証情報: Search Console / GA4 / Google Ads (OAuth)<br>許可するドメイン: `searchconsole.googleapis.com`、`oauth2.googleapis.com` |
| `mkt-14-outreach` | 見込み客を管理し、1社ずつ個別の文面を下書きする | 設定: `outreach_sender`、`outreach_daily_limit` |
| `mkt-15-lifecycle` | 案内のルールを確かめ、届く人数を試算し、問い合わせをグループに分ける | 設定: `funnel_stages` |
<!-- END SKILL SETUP -->

## 通信先

スクリプトが通信するのは次のホストだけです。使うスキルに必要なものだけを許可してください。Claude アプリ、Claude Code のクラウド環境、手元の Claude Code それぞれでの許可手順は、各 `SKILL.md` の共通ルールに書いてあります。Claude Code のクラウド環境では、`*.googleapis.com` は最初から許可リストに入っています。また、ネットワークシークレットを登録したホストには、許可リストになくても接続できます。

| ホスト | 使うスキル |
|---|---|
| `searchconsole.googleapis.com`、`analyticsdata.googleapis.com`、`oauth2.googleapis.com` | Search Console と GA4（02・07・08・09・13）。`oauth2.googleapis.com` は Google 広告（04）でも使います |
| `googleads.googleapis.com` | Google 広告（04） |
| `www.googleapis.com` | YouTube（05） |
| `graph.facebook.com`（`graph.instagram.com`） | Meta 広告ライブラリ、Meta 広告のレポートと配信状態、Instagram インサイト（03・04・05） |
| `api.x.com` | X API。有料の経路のみ（01・05・06） |
| `api.openai.com`、`api.perplexity.ai` | 12 の有料の経路 |
| 自社の WordPress のドメイン | 07 の下書き保存と、09 の書き直しの提案 |
| 調べる対象の公開Webページ（競合のページ、検索上位のページ、自社サイトとサイトマップ） | 01・07・08・09。公開されているアドレスだけを読み、robots.txt に従い（転送先でも確かめます）、同じサイトには1秒以上あけて1ページずつ読みます。robots.txt で拒否されたページは、利用者がブラウザでコピーした本文だけを、届かなかったページは利用者のコピーか Claude の Web 取得ツールで読んだ内容を、`--supplement` で加えます |

## 認証情報

使うサービスの分だけ設定してください。キーをチャット、リポジトリ、データ用リポジトリのファイルに書かないでください。

### 置き場所

| スキルを動かす場所 | 認証情報の置き場所 |
|---|---|
| Claude Code のクラウドセッション（claude.ai/code、および Claude のデスクトップアプリ・モバイルアプリから始めるクラウドセッション） | クラウド環境。下の表で可能なものは**ネットワークシークレット**、それ以外は**環境変数**に入れます。新しいセッションを始める画面で、メッセージ欄の下にある環境の選択から環境を編集します（公式ガイド: [クラウド環境を設定する](https://code.claude.com/docs/ja/cloud-environments)）。 |
| 手元の Claude Code | シェルの環境変数（またはどのリポジトリにも含めない場所に置いた `.env`）。 |
| Claude アプリのチャット（claude.ai） | 認証情報を保存できる場所は、公式ドキュメントでは見つかりませんでした。認証情報が必要な作業は、Claude Code のクラウドセッションで行ってください。 |

ネットワークシークレットと環境変数の違いは次のとおりです。

- **ネットワークシークレット**はセッションの外に保存されます。指定したホストへの通信にだけプロキシが付けるので、セッションの中には現れず、保存した後は値を再表示できません。1つのホストに付けられるのは1つだけです。
- クラウド環境の**環境変数**は、その環境を使う人と、セッション内の Claude が読めます。自分だけが使う環境で、ネットワークシークレットにできない認証情報にだけ使ってください。

スクリプトは認証情報を必ずリクエストのヘッダーで送り、URL には入れず、表示もしません。環境変数が未設定のときは認証情報を付けずに送るので、ネットワークシークレットがあればプロキシが付けます。

### サービスごとの設定

| サービス | 環境変数 | ネットワークシークレット（ホスト／ヘッダー名／プレフィックス） | 補足 |
|---|---|---|---|
| Search Console、GA4、Google 広告 | `GOOGLE_REFRESH_TOKEN`、`GOOGLE_CLIENT_ID`、`GOOGLE_CLIENT_SECRET` | 不可 | 更新トークンの交換でクライアントシークレットをリクエスト本文に入れて送るためです。アクセストークンは約1時間で切れます。 |
| Google 広告の開発者トークン | `GOOGLE_ADS_DEVELOPER_TOKEN`（必要なら `GOOGLE_ADS_LOGIN_CUSTOMER_ID`） | `googleads.googleapis.com`／`developer-token`／なし | |
| YouTube Data API | `YOUTUBE_API_KEY` | `www.googleapis.com`／`x-goog-api-key`／なし | |
| Meta 広告、広告ライブラリ、Facebook ログイン経由の Instagram | `META_ACCESS_TOKEN`（Instagram に別のトークンを使う場合は `IG_ACCESS_TOKEN`） | `graph.facebook.com`／`Authorization`／`Bearer` | 1つのホストに1つなので、使う Meta 関連の作業すべての権限を1つのトークンに持たせます。 |
| Instagram ログイン経由の Instagram（`graph.instagram.com`） | `IG_ACCESS_TOKEN` | 使わない | 公式リファレンスでは、このホストのトークンは URL のパラメーターで渡す方法しか示されていないためです。 |
| X API（有料） | `X_BEARER_TOKEN` | `api.x.com`／`Authorization`／`Bearer` | |
| OpenAI（有料） | `OPENAI_API_KEY` | `api.openai.com`／`Authorization`／`Bearer` | |
| Perplexity（有料） | `PERPLEXITY_API_KEY` | `api.perplexity.ai`／`Authorization`／`Bearer` | |
| WordPress | `WP_USER`、`WP_APP_PASSWORD` | 自社サイトのホスト／種類「ユーザー名とパスワード」 | ログイン用のパスワードではなく、アプリケーションパスワードを使います。 |
| （任意） | `MKT_TIMEZONE` | | データ用リポジトリにタイムゾーンの設定がない場合に使うタイムゾーン。 |

### 確認

```
python3 skills/mkt-00-context/scripts/mkt_common.py credentials            # 名前だけ：どの環境変数が設定済みか
python3 skills/mkt-00-context/scripts/mkt_common.py credentials --probe    # 無料の読み取りを1回ずつ：google youtube meta openai
python3 skills/mkt-00-context/scripts/mkt_common.py credentials --probe google --ga4-property 123456789
python3 skills/mkt-00-context/scripts/mkt_common.py credentials --probe wordpress --wp-site https://example.com --data-repo <path> --product <slug>
```

WordPress の確認には、データリポジトリと商品の指定が必要です。パスワードを商品自身のサイト（`cms_site_url`、または `site_url` とそのサブドメイン）にだけ送るためです。

確認は環境変数でもネットワークシークレットでも同じように動きます。値は表示せず、有料の X と Perplexity は呼びません。

### Google（Search Console・GA4・Google 広告）

Search Console と GA4 を読み取り専用で使う手順です。画面の項目名は公式ドキュメントの英語表記で書いています。公式の OAuth 2.0 Playground の手順（[Google Ads API: OAuth Playground](https://developers.google.com/google-ads/api/docs/oauth/playground)）に基づいています。

1. Google Cloud コンソールでプロジェクトを作り（既存でも可）、**Google Search Console API** と **Google Analytics Data API** を有効にします（04 を使う場合は **Google Ads API** も）。
2. OAuth 同意画面をユーザーの種類 **External** で設定し、自分をテストユーザーに追加します。
3. 種類が **Web application** の OAuth クライアント ID を作り、承認済みのリダイレクト URI に `https://developers.google.com/oauthplayground` を追加します。クライアント ID とクライアントシークレットを控えます。
4. 同意画面の公開ステータス（Publishing status）を **In production** にします。**Testing** のままだと、更新トークンは7日で切れます。アプリが確認済みになるまでは、ログイン時に同意画面の前に「確認されていないアプリ」の画面が出ることがあります。
5. OAuth 2.0 Playground を開き、歯車アイコンから **Use your own OAuth credentials** にチェックを入れ、クライアント ID とシークレットを入力します。
6. Step 1 にスコープ `https://www.googleapis.com/auth/webmasters.readonly` と `https://www.googleapis.com/auth/analytics.readonly` を入力し（04 を使う場合だけ `https://www.googleapis.com/auth/adwords` も。Google 広告には読み取り専用のスコープがありません）、承認します。Step 2 でコードをトークンに交換し、更新トークン（Refresh token）を控えます。
7. 公式の推奨どおり、OAuth クライアントから Playground のリダイレクト URI を削除します（リダイレクト URI は最低1つ残す必要があります）。
8. `GOOGLE_REFRESH_TOKEN`、`GOOGLE_CLIENT_ID`、`GOOGLE_CLIENT_SECRET` を、自分だけが使うクラウド環境の環境変数に入れ、確認コマンドを実行します。

漏れた場合は、Google アカウントのサードパーティ接続のページでこのアプリのアクセスを削除し、Google Cloud コンソールで OAuth クライアントを削除してください。読み取り専用のスコープなので、この認証情報で Search Console や GA4 のデータは読めますが、変更はできません。

### そのほかのサービス

- **YouTube:** Google Cloud コンソールで **YouTube Data API v3** を有効にし、API キーを作って、その API だけに使えるよう制限します。
- **Meta:** 公式の [Marketing API の認証](https://developers.facebook.com/docs/marketing-api/get-started/authentication)ガイドのとおり、グラフ API エクスプローラでトークンを取得します。作業に必要な権限（`ads_read`、04 の配信状態の変更には `ads_management`、05 には Instagram インサイトの権限）を付けます。広告ライブラリ API には、公式ガイドにある本人確認も必要です。トークンの有効期限はアクセストークンデバッガーで確認し、切れる前に差し替えてください。
- **X・OpenAI・Perplexity:** 各サービスの開発者向け画面でキーを作ります。どれも有料なので、スキルは特定の依頼であなたが金額を承認したときだけ使います。
- **WordPress:** WordPress のユーザープロフィールでアプリケーションパスワードを作ります。

## 費用と安全性

- 費用の上限は、特定の依頼にあなたが金額を承認しない限り 0 です。承認は、料金の出典と為替レートとともに `budget.json` に記録され、依頼が終われば閉じます。
- スクリプトは有料の呼び出しのたびに費用を先に予約し、承認額を超える呼び出しと、単価が不明な呼び出しを拒否します。同じ承認額から2つの実行が同時に使うことはできません。予約を戻すのは、確実に費用がかからなかった分だけです。4xx のエラーで拒否された呼び出し、返らなかった件数（X の検索）、API が返した利用量から見て使わなかった分（OpenAI・Perplexity）が当たります。サーバーのエラーや応答が失われたときは、費用がかかったものとして扱います。
- `save` はデータリポジトリの `products/` と `mkt-data.json` だけをコミットし、認証情報らしいファイルがあれば拒否します。
- API の呼び出しは別のホストへの転送に従わないので、認証のヘッダーがそのホストに届くことはありません。
- アウトリーチ（`mkt-14`）には次の制限があります。
  - 別の相手への同じような文面を拒否します。
  - 送信者の明記と配信停止の案内を必須にします。
  - 返信がない限り、1社に送るのは1通までです。
  - 1日の送信数の上限は、あなたが設定します。
- `mkt-10` は、同意の記録がない限り、人物の顔や声を変える企画を作りません。
- 個人情報は保存しません。ソーシャルリスニングは名前、アカウント名、メールアドレス、電話番号と、個人を示す URL を捨て、問い合わせのグループ分けは本文を保存せず、ライフサイクルの試算は人数だけを保存します。

## 責任ある利用

これらのスキルと一緒に使う各プラットフォームの利用規約と、適用される法令（広告、迷惑メール、個人情報、著作権、肖像権・パブリシティ権）を守る責任は利用者にあります。スキルはそれらを守るように作られており、回避するためのものではありません。大量の収集、レート制限やログインの回避、同意のない一斉送信には使わないでください。

## 開発

```
python3 tools/sync.py          # lib/common_rules.md、lib/mkt_common.py、共有のスクリプトを各スキルにコピー
python3 -m pytest              # テスト（通信なし）
python3 tools/package.py       # dist/<skill>.zip を作成
python3 tools/run_evals.py -h  # 評価のケースを、作業中の Claude のセッションの中で実行
claude plugin validate .       # プラグインとマーケットプレイスの定義を検証
```

- 編集するのは `lib/mkt_common.py` と `lib/common_rules.md` です。`skills/` 内のコピーは `tools/sync.py` が上書きするので、編集しないでください。あるスキルの手順が別のスキルのスクリプトを使う場合（`tools/sync.py` の `SHARED` の一覧）も、スキルは1つずつインストールされるためコピーします。編集するのは元のスキルのものだけです。
- `evals/<skill>/<case>/` に、各スキルの動作確認用のテストケース（1スキルにつき3件以上）があります。中身は、利用者のメッセージ（`prompt.md`）、起きるべきことと起きてはいけないこと（`graders/`）、ケースの開始時点のデータリポジトリを `tools/eval_fixture.py` とケースの `fixture.json` で作る `place-files.sh` です。
- スキルを変えるたびに、ケースを実行してください。実行するのは、作業をしている Claude 自身です。別の Claude は起動せず、インストールやサインインも要りません。
  1. `python3 tools/run_evals.py prepare` で、ケースごとの作業フォルダを作り、各ケースのメッセージを表示します。
  2. ケースごとに、Claude がメッセージからスキルを選び（`python3 tools/run_evals.py start <ケース> --skill <スキル名>`）、そのスキルの `SKILL.md` に従って、全てのコマンドを `python3 tools/run_evals.py run <ケース> '<コマンド>'` で実行し（ケースの作業フォルダで実行され、記録されます）、利用者に送る回答を記録します（`reply <ケース> --file <ファイル>`）。
  3. `python3 tools/run_evals.py check` が、記録されたスキル・コマンド・書いたファイルを判定の基準と照らし合わせます。回答を読む基準は、基準の文と回答を並べて表示するので、Claude が `judge <ケース> <基準の名前> pass|fail --reason "<理由>"` で結果を記録します。全てのケースの全ての基準が通ったときだけ、`check` は 0 で終わります。
- [CONTRIBUTING.md](CONTRIBUTING.md) も参照してください。

## ライセンス

[Apache License 2.0](LICENSE)
