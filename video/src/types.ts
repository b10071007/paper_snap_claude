// Mirrors backend/app/services/video_assets.py (video.json) and video_script.py (Scene).

export type Visual =
  | "title"
  | "key_number"
  | "formula"
  | "diagram"
  | "bullets"
  | "illustration"
  | "figure"
  | "text";

export interface Subtitle {
  text: string;
  start: number; // seconds from the segment's start
  end: number;
}

export interface Segment {
  kind: "hook" | "scene" | "cta";
  narration: string;
  on_screen_text: string;
  visual: Visual;
  formula?: string;
  diagram_steps?: string[];
  figure_hint?: string;
  // Sanitized by the backend (video_script.sanitize_svg); <g data-step="n"> parts appear in order.
  illustration_svg?: string;
  seconds: number;
  planned_seconds: number;
  audio: string;
  audio_seconds: number;
  audio_start: number; // seconds of the clip skipped (the voice's leading silence)
  subtitles: Subtitle[];
}

export interface Manifest {
  paper_id: number;
  arxiv_id: string;
  title: string;
  source: "classic" | "latest";
  link: string;
  voice: string;
  caption: string;
  hashtags: string[];
  total_seconds: number;
  segments: Segment[];
}
