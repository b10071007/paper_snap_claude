import type { ClassicProgress, JobRun, PaperDetail, PaperPage, Source } from "../types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, init);
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* not JSON */
    }
    throw new Error(detail);
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

export interface PaperQuery {
  source?: Source;
  q?: string;
  page?: number;
  pageSize?: number;
}

export function listPapers({ source, q, page = 1, pageSize = 20 }: PaperQuery): Promise<PaperPage> {
  const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  if (source) params.set("source", source);
  if (q) params.set("q", q);
  return request(`/papers?${params}`);
}

export const getPaper = (id: number) => request<PaperDetail>(`/papers/${id}`);
export const getClassics = () => request<ClassicProgress>("/classics");
export const listRuns = () => request<JobRun[]>("/jobs/runs");
export const runJob = (job: Source) => request<JobRun>(`/jobs/${job}/run`, { method: "POST" });
export const retryClassic = (position: number) =>
  request<void>(`/classics/${position}/retry`, { method: "POST" });
