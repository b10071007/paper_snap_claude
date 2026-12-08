import { Link, useParams } from "react-router-dom";
import { getPaper } from "../api/client";
import Markdown from "../components/Markdown";
import SourceBadge from "../components/SourceBadge";
import { formatDate, formatDateTime, useAsync } from "../hooks";

export default function PaperDetailPage() {
  const id = Number(useParams().id);
  const { data: paper, error, loading } = useAsync(() => getPaper(id), [id]);

  if (error) return <p className="error">載入失敗：{error}</p>;
  if (loading || !paper) return <p className="muted">載入中…</p>;
  const s = paper.summary;

  return (
    <article className="detail">
      <Link to="/" className="back">
        ← 回到清單
      </Link>
      <h1>{paper.title}</h1>
      <div className="meta">
        <SourceBadge source={paper.source} />
        <a href={paper.abs_url} target="_blank" rel="noreferrer">
          arXiv {paper.arxiv_id}
        </a>
        <a href={paper.pdf_url} target="_blank" rel="noreferrer">
          PDF
        </a>
        <span>發表 {formatDate(paper.published_at)}</span>
        {paper.categories.length > 0 && <span>{paper.categories.join(" · ")}</span>}
      </div>
      <p className="authors">{paper.authors.join(", ")}</p>

      {s ? (
        <>
          <div className="tldr-box">
            <h2>TL;DR</h2>
            <Markdown>{s.tldr}</Markdown>
          </div>
          <Section title="重點">
            <ul>
              {s.key_points.map((k, i) => (
                <li key={i}>
                  <Markdown>{k}</Markdown>
                </li>
              ))}
            </ul>
          </Section>
          <Section title="要解決的問題">{s.problem}</Section>
          <Section title="方法">{s.method}</Section>
          <Section title="結果">{s.results}</Section>
          <Section title="限制">{s.limitations}</Section>
          <Section title="為什麼重要">{s.why_it_matters}</Section>
          {s.keywords.length > 0 && (
            <div className="keywords">
              {s.keywords.map((k) => (
                <span key={k} className="chip">
                  {k}
                </span>
              ))}
            </div>
          )}
        </>
      ) : (
        <p className="muted">這篇還沒有摘要。</p>
      )}

      <details className="abstract">
        <summary>原文摘要（Abstract）</summary>
        <p>{paper.abstract}</p>
      </details>

      <p className="footnote">
        由 {paper.summarizer_model || "未知模型"} 根據
        {paper.content_source === "pdf" ? " PDF 全文 " : "摘要（無法取得全文）"}
        整理 · 收錄於 {formatDateTime(paper.created_at)}
      </p>
    </article>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="summary-section">
      <h2>{title}</h2>
      {typeof children === "string" ? <Markdown>{children}</Markdown> : children}
    </section>
  );
}
