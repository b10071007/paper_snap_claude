import { formatDate } from "../hooks";
import type { PaperListItem } from "../types";
import Icon from "./Icon";

type Counts = Pick<
  PaperListItem,
  "citation_count" | "influential_citation_count" | "citations_updated_at"
>;

/** "被引用 N" chip; nothing when Semantic Scholar has no count for the paper yet. */
export default function CitationBadge({ paper, long = false }: { paper: Counts; long?: boolean }) {
  if (paper.citation_count == null) return null;
  const n = paper.citation_count.toLocaleString("en-US");
  const influential = paper.influential_citation_count ?? 0;
  const title =
    `Semantic Scholar：被引用 ${n} 次，其中 ${influential.toLocaleString("en-US")} 次具影響力` +
    `（更新於 ${formatDate(paper.citations_updated_at)}）`;
  return (
    <span className={`citations ${paper.citation_count >= 1000 ? "citations-hot" : ""}`} title={title}>
      <Icon name="quote" size={13} />
      {long ? `被引用 ${n} 次` : n}
      {long && influential > 0 && (
        <span className="citations-sub">・{influential.toLocaleString("en-US")} 次具影響力</span>
      )}
    </span>
  );
}
