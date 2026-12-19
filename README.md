# Paper Snap

自動摘要 AI 論文的系統：每天從 arXiv 抓論文，讓 Claude 讀 PDF 全文，把重點整理成結構化筆記寫進資料庫，前端可以瀏覽。

- **每日最新**：每天抓 arXiv 上 cs.AI / cs.LG / cs.CL / cs.CV 最新提交、還沒摘要過的一篇。
- **365 篇經典**：`backend/app/data/classic_papers.json` 收錄 365 篇 2012–2025 的經典 AI 論文（依年份排序），每天依序讀一篇。
  清單只存標題，執行時才用標題在 arXiv 找到對應論文。
- **前端**：論文清單（篩選、搜尋、分頁）、摘要內容、經典清單進度、手動執行 job 與執行紀錄。

技術：FastAPI + SQLAlchemy（預設 SQLite）+ APScheduler（後端）、React 19 + TypeScript + Vite（前端）、Claude API（摘要）。

## 快速開始

需要 [uv](https://docs.astral.sh/uv/) 與 Node.js。

```bash
# 後端
cd backend
cp .env.example .env          # 預設 SUMMARIZER=mock，不需要金鑰就能跑
uv sync
uv run uvicorn app.main:app --reload --port 8000

# 前端（另開終端機）
cd frontend
npm install
npm run dev                   # http://localhost:5173，/api 會轉到 :8000
```

### 改用 Claude 產生真正的摘要

1. 登入：`ant auth login`（或在 `backend/.env` 設 `ANTHROPIC_API_KEY`）
2. `backend/.env` 設 `SUMMARIZER=anthropic`
3. 重啟後端，到前端「排程」頁按「立即執行」測試

預設模型 `claude-opus-5-5`，effort `medium`，並開啟 server-side refusal fallback（`ANTHROPIC_ENABLE_FALLBACK`）。
PDF 以 document block 直接交給 Claude 讀；PDF 超過 `MAX_PDF_BYTES` 或下載失敗時改用 abstract，前端會標示。

## 排程

後端啟動時會一併啟動 APScheduler（`SCHEDULER_ENABLED=true`），時間用 crontab 語法設定：

| 設定 | 預設 | 說明 |
|---|---|---|
| `LATEST_JOB_CRON` | `0 9 * * *` | 每日最新論文 |
| `CLASSIC_JOB_CRON` | `30 9 * * *` | 365 經典 |
| `CITATIONS_JOB_CRON` | `0 10 * * *` | 更新所有論文的被引用次數（Semantic Scholar，不呼叫 Claude） |
| `FACEBOOK_CLASSIC_CRON` | `0 12 * * *` | 依清單順序發下一篇經典論文到 Facebook 粉專（有設定 webhook 或粉專 token 才會啟用） |
| `FACEBOOK_LATEST_CRON` | `0 20 * * *` | 發最新一篇還沒發過的每日論文到 Facebook 粉專 |
| `SCHEDULER_TIMEZONE` | `Asia/Taipei` | |

兩個摘要 job 一天只會成功執行一次（重複觸發會 skip）；前端或 API 的「立即執行」會強制執行。
被引用次數來自 [Semantic Scholar](https://www.semanticscholar.org/product/api)，不需要 API key（共用額度，偶爾會被限流，job 會自動重試）；有 key 的話設 `SEMANTIC_SCHOLAR_API_KEY` 可提高額度。新論文摘要完成時也會順便查一次。
經典論文摘要失敗會重試，連續 3 次失敗標記為 `failed`；arXiv 找不到標記為 `not_found`。這兩種都可以在前端按「重試」放回佇列。

若要用多個 worker 跑 API，請設 `SCHEDULER_ENABLED=false`，改用系統排程（cron / Windows 工作排程器）呼叫：

```bash
cd backend
uv run python -m app.cli latest
uv run python -m app.cli classic
uv run python -m app.cli citations
```

改了摘要 prompt 後，可以重新摘要已收錄的論文（每篇一次 Claude 呼叫）：

```bash
uv run python -m app.cli resummarize 3 5     # 指定 id
uv run python -m app.cli resummarize --all
```

### Facebook 粉專自動發文

每天兩個時段各發一篇：中午發下一篇經典論文（依清單順序，不跳號），晚上發最新一篇還沒發過的每日論文；CLI 不加 `--source` 時發最新一篇（不分類）。貼文架構是「論文摘要：精簡改寫的原文摘要」、「1. 問題 2. 方法 3. 結論」、「論文連結」加上關鍵字 hashtag；這四段由 Claude 從 arXiv 原文摘要與已有的摘要濃縮成純文字（不重讀 PDF，模型與 effort 見 `FACEBOOK_DIGEST_MODEL`、`FACEBOOK_DIGEST_EFFORT`），每篇只濃縮一次並存在 `papers.fb_digest`。發過的論文記在 `papers.fb_post_id`，不會重複發。發文有兩種方式，設了 `FACEBOOK_WEBHOOK_URL` 就用 webhook。

**方式 A：透過 Make（不需要自己的 Meta App 上線，也不需要商家驗證）**

1. 在 [Make](https://www.make.com/) 建一個 Scenario：
   - **Webhooks → Custom webhook**：取得 webhook 網址。後端會送 JSON `{"message": "...", "link": "..."}`。
   - **Facebook Pages → Create a Post**：授權並選粉專；Message 對應 `message`、Link 對應 `link`。
   - **Webhooks → Webhook response**：Status `200`，Body `{"id": "{{上一步的 Post ID}}"}`，讓後端記下貼文 ID（沒加這步也能發，但紀錄只會是 `webhook:時間`）。
2. 把 Scenario 打開（Scheduling 設 Immediately），在 `backend/.env` 設 `FACEBOOK_WEBHOOK_URL`。這個網址等同發文權限，別外流。

**方式 B：Graph API + 自己的 Meta App**（App 要切到上線模式，貼文別人才看得到；可能要求商家驗證）

1. 在 [Meta for Developers](https://developers.facebook.com/) 建一個 App，用 Graph API Explorer 取得有 `pages_manage_posts`、`pages_read_engagement`、`pages_show_list` 權限的 user token。
2. 換成 long-lived user token 後呼叫 `GET /me/accounts`，取得粉專的 Page access token（由 long-lived token 換出來的 page token 不會過期）。
3. 在 `backend/.env` 設 `FACEBOOK_PAGE_ID`、`FACEBOOK_PAGE_TOKEN`。

網站上線後設 `SITE_URL`，貼文就會連到網站的論文頁（否則連 arXiv）。

```bash
uv run python -m app.cli facebook --dry-run       # 只印出下一篇貼文，不發佈
uv run python -m app.cli facebook                 # 發下一篇
uv run python -m app.cli facebook --paper 12      # 發指定的論文
uv run python -m app.cli facebook --source classic  # 發下一篇經典（或 latest：最新的每日論文）
uv run python -m app.cli facebook --paper 12 --repost  # 重發已發過的論文（舊貼文請自己到粉專刪除）
uv run python -m app.cli facebook --dry-run --paper 12 --redigest  # 不滿意濃縮結果時重新濃縮（呼叫一次 Claude）
```

## API

| Method | Path | 說明 |
|---|---|---|
| GET | `/api/papers?source=latest\|classic&q=&page=&page_size=&sort=added\|citations` | 論文清單（可依引用次數排序） |
| GET | `/api/papers/{id}` | 論文與摘要 |
| GET | `/api/classics` | 365 經典清單與進度 |
| POST | `/api/classics/{position}/retry` | 把失敗的經典論文放回佇列 |
| POST | `/api/jobs/{latest\|classic\|citations\|facebook}/run` | 立即執行 job |
| GET | `/api/jobs/runs` | 執行紀錄 |

互動文件：http://localhost:8000/docs

## 開發

```bash
cd backend && uv run pytest && uv run ruff check .
cd frontend && npm run build
```
