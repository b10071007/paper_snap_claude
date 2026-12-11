import { Link, useParams } from "react-router-dom";
import { getPaper } from "../api/client";
import CitationBadge from "../components/CitationBadge";
import Icon from "../components/Icon";
import Markdown from "../components/Markdown";
import SourceBadge from "../components/SourceBadge";
import { formatDate, formatDateTime, useAsync } from "../hooks";
import type { PaperSummary } from "../types";

type ProseKey = "problem" | "method" | "results" | "limitations" | "why_it_matters";

const SECTIONS: { key: ProseKey; title: string }[] = [
  { key: "problem", title: "要解決的問題" },
  { key: "method", title: "方法" },
  { key: "results", title: "結果" },
  { key: "limitations", title: "限制" },
  { key: "why_it_matters", title: "為什麼重要" },
];

export default function PaperDetailPage() {
  const id = Number(useParams().id);
  const { data: paper, error, loading } = useAsync(() => getPaper(id), [id]);

  if (error) return <p className="error">載入失敗：{error}</p>;
  if (loading || !paper) return <p className="muted">載入中…</p>;
  const s = paper.summary;

  return (
    <article className="detail">
      <Link to="/" className="back">
        <Icon name="arrowLeft" /> 回到清單
      </Link>

      <header className="detail-head">
        <div className="meta">
          <SourceBadge source={paper.source} />
          <span className="mono">arXiv {paper.arxiv_id}</span>
          <span>發表於 {formatDate(paper.published_at)}</span>
          <CitationBadge paper={paper} long />
        </div>
        <h1 className="detail-title">{paper.title}</h1>
        <p className="authors">{paper.authors.join(", ")}</p>
        <div className="detail-actions">
          <a className="btn" href={paper.abs_url} target="_blank" rel="noreferrer">
            <Icon name="external" /> arXiv 頁面
          </a>
          <a className="btn" href={paper.pdf_url} target="_blank" rel="noreferrer">
            <Icon name="file" /> PDF 全文
          </a>
          <a
            className="btn"
            href={`https://api.semanticscholar.org/arXiv:${paper.arxiv_id}`}
            target="_blank"
            rel="noreferrer"
          >
            <Icon name="quote" /> 引用列表
          </a>
          {paper.categories.map((c) => (
            <span key={c} className="tag">
              {c}
            </span>
          ))}
        </div>
      </header>

      {s ? <Summary s={s} /> : <div className="empty">這篇還沒有摘要。</div>}

      <details className="abstract">
        <summary>原文摘要（Abstract）</summary>
        <p>{paper.abstract}</p>
      </details>

      <p className="footnote">
        <Icon name="sparkle" size={14} /> 由 {paper.summarizer_model || "未知模型"} 根據
        {paper.content_source === "pdf" ? " PDF 全文 " : "摘要（無法取得全文）"}
        整理 · 收錄於 {formatDateTime(paper.created_at)}
      </p>
    </article>
  );
}

function Summary({ s }: { s: PaperSummary }) {
  return (
    <div className="detail-grid">
      <aside className="toc">
        <p className="toc-label">目錄</p>
        <a href="#tldr">TL;DR</a>
        <a href="#key-points">重點</a>
        {SECTIONS.map((sec) => (
          <a key={sec.key} href={`#${sec.key}`}>
            {sec.title}
          </a>
        ))}
      </aside>

      <div className="detail-main">
        <section id="tldr" className="tldr-box">
          <p className="tldr-label">
            <Icon name="sparkle" size={14} /> 一句話總結
          </p>
          <Markdown>{s.tldr}</Markdown>
        </section>

        <section id="key-points" className="summary-section">
          <h2 className="section-title">
            <span className="section-num">01</span>重點
          </h2>
          <ol className="key-points">
            {s.key_points.map((k, i) => (
              <li key={i}>
                <span className="kp-num">{i + 1}</span>
                <Markdown>{k}</Markdown>
              </li>
            ))}
          </ol>
        </section>

        {SECTIONS.map((sec, i) => (
          <section key={sec.key} id={sec.key} className="summary-section">
            <h2 className="section-title">
              <span className="section-num">{String(i + 2).padStart(2, "0")}</span>
              {sec.title}
            </h2>
            <Markdown>{s[sec.key]}</Markdown>
          </section>
        ))}

        {s.keywords.length > 0 && (
          <div className="keywords">
            {s.keywords.map((k) => (
              <span key={k} className="chip">
                # {k}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
