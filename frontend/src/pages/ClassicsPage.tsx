import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { getClassics, retryClassic } from "../api/client";
import Icon from "../components/Icon";
import { useAsync } from "../hooks";
import type { ClassicItem, ClassicStatus } from "../types";

const STATUS_LABEL: Record<ClassicStatus, string> = {
  pending: "待讀",
  done: "已摘要",
  not_found: "arXiv 找不到",
  failed: "失敗",
};
const STATUSES = Object.keys(STATUS_LABEL) as ClassicStatus[];

export default function ClassicsPage() {
  const { data, error, loading, reload } = useAsync(getClassics, []);
  const [topic, setTopic] = useState("");
  const [status, setStatus] = useState<ClassicStatus | "">("");

  const topics = useMemo(
    () => [...new Set(data?.items.map((i) => i.topic) ?? [])].sort(),
    [data],
  );
  const counts = useMemo(() => {
    const c = { pending: 0, done: 0, not_found: 0, failed: 0 } as Record<ClassicStatus, number>;
    for (const i of data?.items ?? []) c[i.status]++;
    return c;
  }, [data]);

  const matches = (i: ClassicItem) =>
    (!topic || i.topic === topic) && (!status || i.status === status);
  const items = (data?.items ?? []).filter(matches);
  const filtering = Boolean(topic || status);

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
  const pct = data.total ? (data.done / data.total) * 100 : 0;
  const next = data.items.find((i) => i.status === "pending");

  return (
    <section>
      <div className="page-head">
        <p className="eyebrow">一年讀完 AI 的經典</p>
        <h1 className="page-title">365 篇經典論文</h1>
        <p className="muted">
          從 2012 年的 AlexNet、Dropout 到近年的大型語言模型，依年份排序，每天讀一篇。
        </p>
      </div>

      <div className="panel">
        <div className="progress-head">
          <div>
            <span className="big-number">{data.done}</span>
            <span className="muted"> / {data.total} 篇已讀</span>
          </div>
          <span className="pct">{pct.toFixed(1)}%</span>
        </div>
        <div className="progress">
          <div className="progress-bar" style={{ width: `${Math.max(pct, 0.6)}%` }} />
        </div>
        {next && (
          <p className="next-up">
            <Icon name="clock" size={14} /> 下一篇：#{next.position} {next.title}（{next.year}）
          </p>
        )}

        <DayGrid items={data.items} dim={filtering ? (i) => !matches(i) : undefined} />

        <div className="legend">
          {STATUSES.map((s) => (
            <button
              key={s}
              className={`legend-item ${status === s ? "active" : ""}`}
              onClick={() => setStatus(status === s ? "" : s)}
            >
              <span className={`cell cell-${s}`} />
              {STATUS_LABEL[s]} <b>{counts[s]}</b>
            </button>
          ))}
        </div>
      </div>

      <div className="toolbar">
        <div className="filters">
          <select value={topic} onChange={(e) => setTopic(e.target.value)}>
            <option value="">所有主題</option>
            {topics.map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
          <select value={status} onChange={(e) => setStatus(e.target.value as ClassicStatus | "")}>
            <option value="">所有狀態</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {STATUS_LABEL[s]}
              </option>
            ))}
          </select>
        </div>
        <span className="muted">{items.length} 篇</span>
      </div>

      <div className="table-wrap">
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
                <td className="mono muted">{i.position}</td>
                <td className="title-cell">
                  {i.paper_id ? <Link to={`/papers/${i.paper_id}`}>{i.title}</Link> : i.title}
                </td>
                <td className="mono">{i.year}</td>
                <td>
                  <span className="tag">{i.topic}</span>
                </td>
                <td>
                  <span className={`status status-${i.status}`}>{STATUS_LABEL[i.status]}</span>
                  {(i.status === "failed" || i.status === "not_found") && (
                    <button className="link-button" onClick={() => onRetry(i.position)}>
                      <Icon name="refresh" size={13} /> 重試
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** One square per classic, 5 rows x 73 columns, like a contribution graph; done squares open the summary. */
function DayGrid({ items, dim }: { items: ClassicItem[]; dim?: (i: ClassicItem) => boolean }) {
  const navigate = useNavigate();
  return (
    <div className="day-grid">
      {items.map((i) => (
        <span
          key={i.position}
          className={`cell cell-${i.status} ${i.paper_id ? "clickable" : ""} ${dim?.(i) ? "dim" : ""}`}
          title={`#${i.position} ${i.title}（${i.year}）· ${STATUS_LABEL[i.status]}`}
          onClick={i.paper_id ? () => navigate(`/papers/${i.paper_id}`) : undefined}
        />
      ))}
    </div>
  );
}
