import { useState } from "react";
import { Link } from "react-router-dom";
import { listRuns, runJob } from "../api/client";
import { formatDateTime, useAsync } from "../hooks";
import type { Source } from "../types";

const JOB_LABEL: Record<Source, string> = { latest: "每日最新論文", classic: "365 經典論文" };

export default function JobsPage() {
  const { data: runs, error, reload } = useAsync(listRuns, []);
  const [running, setRunning] = useState<Source | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const trigger = async (job: Source) => {
    setRunning(job);
    setNotice(null);
    try {
      const run = await runJob(job);
      setNotice(`${JOB_LABEL[job]}：${run.status} — ${run.message}`);
    } catch (e) {
      setNotice(`${JOB_LABEL[job]} 失敗：${(e as Error).message}`);
    } finally {
      setRunning(null);
      reload();
    }
  };

  return (
    <section>
      <h1>排程</h1>
      <p className="muted">
        兩個 job 每天各自動執行一次（時間見 backend/.env）。也可以在這裡立刻執行一次；
        讀 PDF 加摘要大約要一兩分鐘。
      </p>
      <div className="job-buttons">
        {(["latest", "classic"] as Source[]).map((job) => (
          <button key={job} disabled={running !== null} onClick={() => trigger(job)}>
            {running === job ? "執行中…" : `立即執行：${JOB_LABEL[job]}`}
          </button>
        ))}
      </div>
      {notice && <p className="notice">{notice}</p>}
      {error && <p className="error">載入失敗：{error}</p>}

      <h2>最近執行紀錄</h2>
      <table className="table">
        <thead>
          <tr>
            <th>時間</th>
            <th>Job</th>
            <th>結果</th>
            <th>訊息</th>
          </tr>
        </thead>
        <tbody>
          {runs?.map((r) => (
            <tr key={r.id}>
              <td>{formatDateTime(r.started_at)}</td>
              <td>{JOB_LABEL[r.job]}</td>
              <td>
                <span className={`status status-${r.status}`}>{r.status}</span>
              </td>
              <td>
                {r.paper_id ? <Link to={`/papers/${r.paper_id}`}>{r.message}</Link> : r.message}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
