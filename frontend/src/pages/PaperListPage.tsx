import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { getClassics, listPapers } from "../api/client";
import CitationBadge from "../components/CitationBadge";
import Icon from "../components/Icon";
import Markdown from "../components/Markdown";
import SourceBadge from "../components/SourceBadge";
import { formatDate, useAsync } from "../hooks";
import type { PaperListItem, PaperSort, Source } from "../types";

const TABS: { value: Source | ""; label: string }[] = [
  { value: "", label: "全部" },
  { value: "latest", label: "每日最新" },
  { value: "classic", label: "經典" },
];
const PAGE_SIZE = 20;

export default function PaperListPage() {
  // Filters live in the URL so the back button and links keep them.
  const [params, setParams] = useSearchParams();
  const source = (params.get("source") as Source | null) ?? undefined;
  const q = params.get("q") ?? "";
  const page = Number(params.get("page") ?? 1);
  const sort: PaperSort = params.get("sort") === "citations" ? "citations" : "added";
  const [draft, setDraft] = useState(q);

  const { data, error, loading } = useAsync(
    () => listPapers({ source, q: q || undefined, page, pageSize: PAGE_SIZE, sort }),
    [source, q, page, sort],
  );

  const update = (next: Record<string, string | undefined>) => {
    const merged = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) {
      if (v) merged.set(k, v);
      else merged.delete(k);
    }
    setParams(merged);
  };

  const onSearch = (e: FormEvent) => {
    e.preventDefault();
    update({ q: draft.trim() || undefined, page: undefined });
  };

  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <section>
      <Hero />

      <div className="toolbar">
        <div className="segmented" role="tablist">
          {TABS.map((t) => (
            <button
              key={t.value}
              role="tab"
              aria-selected={(source ?? "") === t.value}
              className={(source ?? "") === t.value ? "active" : ""}
              onClick={() => update({ source: t.value || undefined, page: undefined })}
            >
              {t.label}
            </button>
          ))}
        </div>
        <label className="sort-select">
          <Icon name="sort" size={14} />
          <select
            value={sort}
            onChange={(e) =>
              update({ sort: e.target.value === "citations" ? "citations" : undefined, page: undefined })
            }
            aria-label="排序"
          >
            <option value="added">最新收錄</option>
            <option value="citations">引用最多</option>
          </select>
        </label>
        <form onSubmit={onSearch} className="search">
          <Icon name="search" />
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="搜尋標題或摘要…"
          />
        </form>
      </div>

      {error && <p className="error">載入失敗：{error}</p>}
      {loading && !data && <SkeletonList />}
      {data && data.items.length === 0 && (
        <div className="empty">
          {q ? `找不到符合「${q}」的論文。` : "還沒有論文。到「排程」頁手動執行一次 job，或等每天的排程跑完。"}
        </div>
      )}

      <ul className="paper-list">
        {data?.items.map((p) => <PaperCard key={p.id} paper={p} />)}
      </ul>

      {data && pages > 1 && (
        <div className="pager">
          <button
            className="btn"
            disabled={page <= 1}
            onClick={() => update({ page: String(page - 1) })}
          >
            <Icon name="arrowLeft" /> 上一頁
          </button>
          <span className="muted">
            {page} / {pages} · 共 {data.total} 篇
          </span>
          <button
            className="btn"
            disabled={page >= pages}
            onClick={() => update({ page: String(page + 1) })}
          >
            下一頁 <Icon name="arrowRight" />
          </button>
        </div>
      )}
    </section>
  );
}

function Hero() {
  const { data: all } = useAsync(() => listPapers({ page: 1, pageSize: 1 }), []);
  const { data: classics } = useAsync(getClassics, []);
  const today = new Date().toLocaleDateString("zh-TW", {
    month: "long",
    day: "numeric",
    weekday: "long",
  });

  return (
    <div className="hero">
      <div>
        <p className="eyebrow">{today}</p>
        <h1 className="hero-title">
          每天一篇，<span className="ink">讀懂 AI 研究</span>
        </h1>
        <p className="hero-sub">
          每天從 arXiv 挑出最新的 AI 論文，再從 365 篇經典中依序讀一篇，交給 Claude
          讀完全文、整理成重點筆記。
        </p>
      </div>
      <dl className="stats">
        <div>
          <dt>已收錄</dt>
          <dd>{all?.total ?? "—"}</dd>
          <span>篇論文</span>
        </div>
        <div>
          <dt>經典進度</dt>
          <dd>
            {classics?.done ?? "—"}
            <small>/{classics?.total ?? 365}</small>
          </dd>
          <span>篇已讀</span>
        </div>
      </dl>
    </div>
  );
}

function PaperCard({ paper: p }: { paper: PaperListItem }) {
  const added = new Date(p.created_at);
  return (
    <li className={`paper-card accent-${p.source}`}>
      <div className="date-tile" title={`收錄於 ${formatDate(p.created_at)}`}>
        <span className="date-month">{added.getMonth() + 1} 月</span>
        <span className="date-day">{added.getDate()}</span>
      </div>
      <div className="paper-body">
        <div className="meta">
          <SourceBadge source={p.source} />
          <span className="mono">arXiv {p.arxiv_id}</span>
          {p.published_at && <span>發表於 {formatDate(p.published_at)}</span>}
          <CitationBadge paper={p} />
        </div>
        <Link to={`/papers/${p.id}`} className="paper-title stretched">
          {p.title}
        </Link>
        {p.tldr && (
          <div className="tldr">
            <Markdown inline>{p.tldr}</Markdown>
          </div>
        )}
        <div className="card-foot">
          {p.authors.length > 0 && (
            <span className="authors">
              {p.authors.slice(0, 3).join(", ")}
              {p.authors.length > 3 && ` 等 ${p.authors.length} 位作者`}
            </span>
          )}
          <span className="tags">
            {p.categories.slice(0, 3).map((c) => (
              <span key={c} className="tag">
                {c}
              </span>
            ))}
          </span>
        </div>
      </div>
    </li>
  );
}

function SkeletonList() {
  return (
    <ul className="paper-list">
      {[0, 1, 2].map((i) => (
        <li key={i} className="paper-card skeleton">
          <div className="sk sk-tile" />
          <div className="paper-body">
            <div className="sk sk-line short" />
            <div className="sk sk-line" />
            <div className="sk sk-line" />
          </div>
        </li>
      ))}
    </ul>
  );
}
