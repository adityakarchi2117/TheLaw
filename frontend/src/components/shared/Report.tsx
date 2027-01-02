import Markdown from "react-markdown";
import sanitize from "rehype-sanitize";
import { Copy, Download, Maximize, Minimize } from "lucide-react";
import { useState } from "react";
import { download, copy } from "../../utils/files";
import type { Meta } from "../../types";
export function Rich({ text }: { text: string }) {
  return (
    <div className="rich">
      <Markdown
        rehypePlugins={[sanitize]}
        skipHtml
        components={{
          img: () => null,
          a: ({ href, children }) =>
            href && /^https?:\/\//i.test(href) ? (
              <a href={href} target="_blank" rel="noopener noreferrer">
                {children}
              </a>
            ) : (
              <>{children}</>
            ),
        }}
      >
        {text}
      </Markdown>
    </div>
  );
}
export default function Report({
  result,
  text,
  children,
}: {
  result: Meta;
  text: string;
  children: React.ReactNode;
}) {
  const [full, toggle] = useState(false),
    s = result.security;
  return (
    <section
      className={"paper stack report " + (full ? "full" : "")}
      onKeyDown={(e) => {
        if (e.key === "Escape") toggle(false);
      }}
    >
      <div className="between">
        <p>
          {(result.processing_time_ms / 1000).toFixed(2)} s · Processing time
        </p>
        <div className="row">
          <button onClick={() => copy(text)}>
            <Copy />
            Copy
          </button>
          <button
            onClick={() =>
              download(new Blob([text], { type: "text/plain" }), "TheLaw.txt")
            }
          >
            <Download />
            Text
          </button>
          {result.pdf && (
            <button
              onClick={() =>
                download(
                  new Blob(
                    [
                      Uint8Array.from(atob(result.pdf!), (c) =>
                        c.charCodeAt(0),
                      ),
                    ],
                    { type: "application/pdf" },
                  ),
                  "TheLaw.pdf",
                )
              }
            >
              <Download />
              PDF
            </button>
          )}
          <button aria-label="Toggle full screen" onClick={() => toggle(!full)}>
            {full ? <Minimize /> : <Maximize />}
          </button>
        </div>
      </div>
      {s.truncated && (
        <strong>Input was shortened by the server’s character limit.</strong>
      )}
      {s.injection_detected && (
        <strong>Possible prompt injection detected.</strong>
      )}
      {result.flags.map((f) => (
        <strong key={f}>{f}</strong>
      ))}
      <details>
        <summary>Privacy review</summary>
        {s.sha256_prefix && <p>Encrypted · SHA-256 prefix {s.sha256_prefix}</p>}
        <p>
          PII detected ·{" "}
          {Object.entries(s.pii_counts)
            .map(([k, v]) => k + " " + v)
            .join(", ") || "None"}
        </p>
      </details>
      {children}
    </section>
  );
}
