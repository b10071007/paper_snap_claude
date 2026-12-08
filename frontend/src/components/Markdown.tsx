import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

/** Summary fields are Markdown (lists, bold, GFM tables). Raw HTML is not rendered. */
export default function Markdown({ children }: { children: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{children}</ReactMarkdown>
    </div>
  );
}
