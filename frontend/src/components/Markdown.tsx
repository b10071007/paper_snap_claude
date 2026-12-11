import "katex/dist/katex.min.css";
import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";

/**
 * Summary fields are Markdown (lists, bold, GFM tables) with LaTeX math:
 * `$...$` inline, `$$...$$` display, rendered by KaTeX. Raw HTML is not rendered.
 */
export default function Markdown({ children, inline = false }: { children: string; inline?: boolean }) {
  return (
    <div className={inline ? "markdown markdown-inline" : "markdown"}>
      <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]}>
        {children}
      </ReactMarkdown>
    </div>
  );
}
