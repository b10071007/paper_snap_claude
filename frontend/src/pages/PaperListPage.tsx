import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { listPapers } from "../api/client";
import SourceBadge from "../components/SourceBadge";
import { formatDate, useAsync } from "../hooks";
import type { Source } from "../types";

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
  const [draft, setDraft] = useState(q);

  const { data, error, loading } = useAsync(
    () => listPapers({ source, q: q || undefined, page, pageSize: PAGE_SIZE }),
    [source, q, page],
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
      <div className="toolbar">
        <div className="tabs">
          {TABS.map((t) => (
            <button
              key={t.value}
              className={(source ?? "") === t.value ? "tab active" : "tab"}
              onClick={() => update({ source: t.value || undefined, page: undefined })}
            >
              {t.label}
            </button>
          ))}
        </div>
        <form onSubmit={onSearch} className="search">
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="搜尋標題或摘要…"
          />
          <button type="submit">搜尋</button>
        </form>
      </div>

      {error && <p className="error">載入失敗：{error}</p>}
      {loading && !data && <p className="muted">載入中…</p>}
      {data && data.items.length === 0 && (
        <p className="muted">
          還沒有論文。到「排程」頁手動執行一次 job，或等每天的排程跑完。
        </p>
      )}

      <ul className="paper-list">
        {data?.items.map((p) => (
          <li key={p.id} className="paper-card">
            <Link to={`/papers/${p.id}`} className="paper-title">
              {p.title}
            </Link>
            <div className="meta">
              <SourceBadge source={p.source} />
              <span>arXiv {p.arxiv_id}</span>
              <span>發表 {formatDate(p.published_at)}</span>
              <span>收錄 {formatDate(p.created_at)}</span>
            </div>
            {p.authors.length > 0 && (
              <div className="authors">
                {p.authors.slice(0, 5).join(", ")}
                {p.authors.length > 5 && " 等"}
              </div>
            )}
            {p.tldr && <p className="tldr">{p.tldr}</p>}
          </li>
        ))}
      </ul>

      {data && pages > 1 && (
        <div className="pager">
          <button disabled={page <= 1} onClick={() => update({ page: String(page - 1) })}>
            上一頁
          </button>
          <span>
            {page} / {pages}（共 {data.total} 篇）
          </span>
          <button disabled={page >= pages} onClick={() => update({ page: String(page + 1) })}>
            下一頁
          </button>
        </div>
      )}
    </section>
  );
}
