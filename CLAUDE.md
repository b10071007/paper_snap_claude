# CLAUDE.md

自動摘要 AI 論文：FastAPI 後端 + React/Vite 前端 + SQLite（SQLAlchemy）。
兩個每日 job（最新論文、365 經典）從 arXiv 取論文，用 Claude 讀 PDF 產生結構化摘要寫入 DB。

## 結構

```
backend/                     Python 3.12, uv 管理
  app/main.py                FastAPI app、lifespan（建表、seed 經典清單、啟動排程）
  app/jobs.py                摘要 job、引用次數 job、seed_classics、每日只跑一次的判斷、resummarize
  app/scheduler.py           APScheduler cron
  app/cli.py                 `python -m app.cli latest|classic [--force]`、`citations`、`resummarize <id...>|--all`（改 prompt 後重新摘要，會呼叫 Claude）、`video-script <id> [--json] [--regenerate]`（會呼叫 Claude）、`video-assets <id>`、`facebook [--paper N [--repost] | --source classic|latest] [--dry-run] [--redigest]`（濃縮貼文會呼叫 Claude）
  app/api/                   papers.py（清單/詳情/經典進度）、jobs.py（手動觸發/紀錄/重試）
  app/services/arxiv_client.py  arXiv 搜尋、標題比對、PDF 下載
  app/services/citations.py     Semantic Scholar 批次查被引用次數（refresh_citations job 每日更新）
  app/services/facebook.py      粉專發文（Graph API，或 webhook 例如 Make）、摘要 Markdown/LaTeX 轉純文字貼文
  app/services/post_digest.py   用 Claude 把原文摘要與摘要濃縮成貼文的「論文摘要／問題／方法／結論」四段（快取在 papers.fb_digest）
  app/services/video_script.py  用 Claude 寫短影片分鏡腳本（VideoScript，快取在 papers.video_script）與檢查（長度、語速、條列字數）
  app/services/video_assets.py  腳本 → 旁白音檔（台灣語音：edge-tts 免費、非官方會被限流，或 Azure Speech 需金鑰，`VIDEO_TTS`）＋ 依字詞時間對齊的字幕 ＋ video/public/video.json
  app/services/summarizer.py    ClaudeSummarizer（messages.parse + PDF document block）、MockSummarizer
  app/models.py              Paper、ClassicPaper、JobRun
  app/schemas.py             Pydantic 模型；PaperSummary 同時是 LLM 的 structured output schema
  app/data/classic_papers.json  365 篇經典清單（position/year/topic/title）
  tests/                     pytest；conftest 把 arXiv、Semantic Scholar、Facebook 網路呼叫全部 stub 掉
video/                       Remotion：依 public/video.json 渲染 1080×1920 短影片（src/PaperShort.tsx）
frontend/                    React 19 + TypeScript + Vite + react-router
  src/api/client.ts          API 呼叫
  src/types.ts               與 backend/app/schemas.py 對應的型別
  src/pages/                 清單、詳情、經典進度、排程
```

## 指令

後端（在 `backend/`）：`uv sync`、`uv run uvicorn app.main:app --reload --port 8000`、`uv run pytest`、`uv run ruff check . --fix`、`uv run ruff format .`
影片：`uv run python -m app.cli video-script <id>`（會呼叫 Claude）→ `uv run python -m app.cli video-assets <id>` → 在 `video/`：`npm run render`（或 `npm run studio` 預覽）
前端（在 `frontend/`）：`npm install`、`npm run dev`、`npm run build`

## 慣例

- 改 `PaperSummary` 或任何 API schema 時，同步改 `frontend/src/types.ts` 與前端顯示。
- 摘要欄位是 Markdown（GFM 表格）＋ LaTeX 數學（`$...$`、`$$...$$`，前端用 KaTeX 渲染，見 `build_prompt` 與 `components/Markdown.tsx`）。頂層 `katex` 必須與 `rehype-katex` 內含的版本同一個 minor（目前 0.16），否則 CSS 類名對不上、上下標會跑掉；`npm ls katex` 應顯示 deduped。
- 改 `VideoScript`／`Scene`（`video_script.py`）或 `video.json` 格式（`video_assets.py`）時，同步改 `video/src/types.ts` 與 `PaperShort.tsx`。
- 測試不打真實 API：summarizer 用 `MockSummarizer`，arXiv、Semantic Scholar、Facebook 由 `tests/conftest.py` 的 `no_network` stub。
- 經典清單必須剛好 365 筆、position 1..365、標題不重複（有測試）。只新增 position 不會覆蓋 DB 既有的列。
- DB 沒有 migration 工具。`init_db` 只會自動補上**新增的 nullable 欄位**（`_add_missing_columns`）；改名、改型別、加 NOT NULL 或新索引需要自己處理（或加 Alembic）。別刪 DB：裡面的摘要都是付費呼叫產生的。
- 秘密只放 `backend/.env`（已 gitignore），新增設定時同步更新 `.env.example`。
- 改完後端跑 `uv run pytest` 與 `uv run ruff check .`；改完前端跑 `npm run build`。
