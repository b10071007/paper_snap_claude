import type { Source } from "../types";

const LABEL: Record<Source, string> = { latest: "每日最新", classic: "經典" };

export default function SourceBadge({ source }: { source: Source }) {
  return (
    <span className={`badge badge-${source}`}>
      <span className="badge-dot" />
      {LABEL[source]}
    </span>
  );
}
