import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { getClassics, retryClassic } from "../api/client";
import { useAsync } from "../hooks";
import type { ClassicStatus } from "../types";

const STATUS_LABEL: Record<ClassicStatus, string> = {
  pending: "待讀",
  done: "已摘要",
  not_found: "arXiv 找不到",
  failed: "失敗",
};

export default function ClassicsPage() {
  const { data, error, loading, reload } = useAsync(getClassics, []);
  const [topic, setTopic] = useState("");
  const [status, setStatus] = useState<ClassicStatus | "">("");

  const topics = useMemo(
    () => [...new Set(data?.items.map((i) => i.topic) ?? [])].sort(),
    [data],
  );
  const items = (data?.items ?? []).filter(
    (i) => (!topic || i.topic === topic) && (!status || i.status === status),
  );

  const onRetry = async (position: number) => {
    try {
      await retryClassic(position);
      reload();
    } catch (e) {
      alert((e as Error).message);
    }
  };

  if (error) return <p className="error">載入失敗：{error}</p>;
  if (loading && !data) return <p className="muted">載入中…</p>;
  if (!data) return null;
  const pct = data.total ? Math.round((data.done / data.total) * 100) : 0;

  return (
    <section>
      <h1>365 篇經典 AI 論文</h1>
      <p className="muted">每天依序讀一篇，從 arXiv 抓全文後整理重點。</p>
      <div className="progress">
        <div className="progress-bar" style={{ width: `${pct}%` }} />
      </div>
      <p>
        已完成 {data.done} / {data.total}（{pct}%）
      </p>

      <div className="toolbar">
        <select value={topic} onChange={(e) => setTopic(e.target.value)}>
          <option value="">所有主題</option>
          {topics.map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
        <select value={status} onChange={(e) => setStatus(e.target.value as ClassicStatus | "")}>
          <option value="">所有狀態</option>
          {Object.entries(STATUS_LABEL).map(([v, label]) => (
            <option key={v} value={v}>
              {label}
            </option>
          ))}
        </select>
      </div>

      <table className="table">
        <thead>
          <tr>
            <th>#</th>
            <th>標題</th>
            <th>年份</th>
            <th>主題</th>
            <th>狀態</th>
          </tr>
        </thead>
        <tbody>
          {items.map((i) => (
            <tr key={i.position}>
              <td>{i.position}</td>
              <td>
                {i.paper_id ? <Link to={`/papers/${i.paper_id}`}>{i.title}</Link> : i.title}
              </td>
              <td>{i.year}</td>
              <td>{i.topic}</td>
              <td>
                <span className={`status status-${i.status}`}>{STATUS_LABEL[i.status]}</span>
                {(i.status === "failed" || i.status === "not_found") && (
                  <button className="link-button" onClick={() => onRetry(i.position)}>
                    重試
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
