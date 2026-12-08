// Mirrors backend/app/schemas.py. Change both together.

export type Source = "latest" | "classic";

export interface PaperSummary {
  tldr: string;
  problem: string;
  method: string;
  key_points: string[];
  results: string;
  limitations: string;
  why_it_matters: string;
  keywords: string[];
}

export interface PaperListItem {
  id: number;
  arxiv_id: string;
  title: string;
  authors: string[];
  categories: string[];
  published_at: string | null;
  source: Source;
  tldr: string | null;
  created_at: string;
}

export interface PaperDetail extends PaperListItem {
  abstract: string;
  abs_url: string;
  pdf_url: string;
  summary: PaperSummary | null;
  content_source: "pdf" | "abstract";
  summarizer_model: string;
}

export interface PaperPage {
  items: PaperListItem[];
  total: number;
  page: number;
  page_size: number;
}

export type ClassicStatus = "pending" | "done" | "not_found" | "failed";

export interface ClassicItem {
  position: number;
  title: string;
  year: number;
  topic: string;
  arxiv_id: string | null;
  status: ClassicStatus;
  paper_id: number | null;
}

export interface ClassicProgress {
  total: number;
  done: number;
  items: ClassicItem[];
}

export interface JobRun {
  id: number;
  job: Source;
  status: "success" | "skipped" | "failed";
  message: string;
  paper_id: number | null;
  started_at: string;
  finished_at: string | null;
}
