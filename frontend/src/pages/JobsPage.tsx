import { useState } from "react";
import { Link } from "react-router-dom";
import { listRuns, runJob } from "../api/client";
import Icon, { type IconName } from "../components/Icon";
import { formatDateTime, useAsync } from "../hooks";
import type { JobName, JobRun } from "../types";

const JOBS: { job: JobName; label: string; icon: IconName; desc: string }[] = [
  {
    job: "latest",
    label: "每日最新論文",
    icon: "sparkle",
    desc: "從 arXiv 的 cs.AI / cs.LG / cs.CL / cs.CV 取最新一篇還沒收錄的論文。",
  },
  {
    job: "classic",
    label: "365 經典論文",
    icon: "book",
    desc: "依清單順序取下一篇待讀的經典，在 arXiv 上比對標題後讀全文。",
  },
  {
    job: "citations",
    label: "更新引用次數",
    icon: "quote",
    desc: "向 Semantic Scholar 查詢所有已收錄論文的被引用次數。不會呼叫 Claude，幾秒內完成。",
  },
  {
    job: "facebook",
    label: "發佈到 Facebook",
    icon: "share",
    desc: "把最新一篇還沒發過的摘要發到粉絲專頁。需在 backend/.env 設定 webhook 或粉專 token，不會呼叫 Claude。",
  },
];
const JOB_LABEL: Record<JobName, string> = {
  latest: "每日最新",
  classic: "365 經典",
  citations: "引用次數",
  facebook: "Facebook",
};
const STATUS_LABEL: Record<JobRun["status"], string> = {
  success: "成功",
  skipped: "略過",
  failed: "失敗",
};

export default function JobsPage() {
  const { data: runs, error, reload } = useAsync(listRuns, []);
  const [running, setRunning] = useState<JobName | null>(null);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);

  const trigger = async (job: JobName) => {
    setRunning(job);
    setNotice(null);
    try {
      const run = await runJob(job);
      setNotice({
        ok: run.status !== "failed",
        text: `${JOB_LABEL[job]}：${STATUS_LABEL[run.status]} — ${run.message}`,
      });
    } catch (e) {
      setNotice({ ok: false, text: `${JOB_LABEL[job]} 失敗：${(e as Error).message}` });
    } finally {
      setRunning(null);
      reload();
    }
  };

  return (
    <section>
      <div className="page-head">
        <p className="eyebrow">自動化</p>
        <h1 className="page-title">排程</h1>
        <p className="muted">
          各 job 依 backend/.env 的排程自動執行。也可以在這裡立刻執行；兩個摘要 job
          讀 PDF 加摘要大約要一兩分鐘，每次都會呼叫 Claude API。
        </p>
      </div>

      <div className="job-cards">
        {JOBS.map(({ job, label, icon, desc }) => (
          <div key={job} className={`job-card accent-${job}`}>
            <div className="job-icon">
              <Icon name={icon} size={20} />
            </div>
            <h2>{label}</h2>
            <p className="muted">{desc}</p>
            <button
              className="btn btn-primary"
              disabled={running !== null}
              onClick={() => trigger(job)}
            >
              {running === job ? (
                <>
                  <span className="spinner" /> 執行中…
                </>
              ) : (
                <>
                  <Icon name="play" size={14} /> 立即執行
                </>
              )}
            </button>
          </div>
        ))}
      </div>

      {notice && <p className={`notice ${notice.ok ? "notice-ok" : "notice-bad"}`}>{notice.text}</p>}
      {error && <p className="error">載入失敗：{error}</p>}

      <h2 className="section-title">最近執行紀錄</h2>
      {runs && runs.length === 0 && <div className="empty">還沒有執行紀錄。</div>}
      <ol className="timeline">
        {runs?.map((r) => (
          <li key={r.id} className={`run run-${r.status}`}>
            <span className="run-dot" />
            <div className="run-body">
              <div className="run-head">
                <span className={`status status-${r.status}`}>{STATUS_LABEL[r.status]}</span>
                <span className="run-job">{JOB_LABEL[r.job]}</span>
                <span className="muted run-time">{formatDateTime(r.started_at)}</span>
              </div>
              <p className="run-msg">
                {r.paper_id ? <Link to={`/papers/${r.paper_id}`}>{r.message}</Link> : r.message}
              </p>
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}
