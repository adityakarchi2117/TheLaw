import { Virtuoso } from "react-virtuoso";
import { useEffect, useState } from "react";
import { PanelGroup, Panel, PanelResizeHandle } from "react-resizable-panels";
import { useWork, task, work, patch } from "../stores/work";
import type { Analysis, Answer, Clause } from "../types";
import Report, { Rich } from "../components/shared/Report";
import { Button } from "../components/ui/button";
import { analyze } from "../pages/Document";
export default function Result({ result: r }: { result: Analysis }) {
  const { doc, chat, busy } = useWork(),
    [tab, set] = useState("Simplified"),
    [q, ask] = useState(""),
    [high, filter] = useState(false),
    [search, find] = useState("");
  const [narrow, resize] = useState(window.innerWidth < 700);
  useEffect(() => {
    const update = () => resize(window.innerWidth < 700);
    window.addEventListener("resize", update);
    return () => window.removeEventListener("resize", update);
  }, []);
  const document_id = doc!.document_id;
  function send(question: string) {
    task("Finding answer", async () => {
      const a = await work<Answer>("ask", { document_id, other: question });
      ask("");
      return { chat: [...chat, { ...a, question }] };
    });
  }
  const clauses = (r.clauses || []).filter(
    (c) =>
      (!high || c.risk_level === "High") &&
      c.text.toLowerCase().includes(search.toLowerCase()),
  );
  return (
    <div className="stack">
      <div className="between">
        <h2>{doc?.filename}</h2>
        <button
          disabled={!!busy}
          onClick={() =>
            patch({ analysis: undefined, doc: undefined, chat: [] })
          }
        >
          Clear document
        </button>
      </div>
      <Report
        result={r}
        text={[
          r.legal_explanation,
          r.simplified_text,
          r.risk_analysis,
          ...chat.flatMap((a) => [a.question, a.answer]),
        ].join("\n\n")}
      >
        <h2>
          {r.is_legal ? "Legal document" : "No legal document detected"} ·{" "}
          {Math.trunc(r.legal_confidence * 100)}% confidence
        </h2>
        <p>{r.legal_explanation}</p>
        <p>
          {r.chunk_count} chunks · {r.detected_terms.length} legal terms ·{" "}
          {r.detected_terms.join(" · ")}
        </p>
        {r.is_legal && (
          <div className="tabs">
            {["Simplified", "Risk analysis", "Clauses", "Q&A"].map((t) => (
              <button aria-pressed={tab === t} key={t} onClick={() => set(t)}>
                {t}
              </button>
            ))}
          </div>
        )}
        <PanelGroup
          direction={narrow ? "vertical" : "horizontal"}
          style={{ height: 540 }}
          key={document_id + String(narrow)}
        >
          <Panel minSize={15} defaultSize={35}>
            <div className="scroll">
              <h3>Source text</h3>
              <div className="whitespace-pre-wrap">{r.raw_text}</div>
            </div>
          </Panel>
          {r.is_legal && (
            <>
              <PanelResizeHandle
                aria-label="Resize source text"
                className="divider"
              />
              <Panel minSize={25}>
                <div className="scroll stack">
                  {tab === "Clauses" ? (
                    <>
                      <input
                        placeholder="Search clauses"
                        aria-label="Search clauses"
                        value={search}
                        onChange={(e) => find(e.target.value)}
                      />
                      <label>
                        <input
                          type="checkbox"
                          checked={high}
                          onChange={(e) => filter(e.target.checked)}
                        />{" "}
                        High risk only
                      </label>
                      <Button
                        disabled={!!busy}
                        onClick={() =>
                          task("Simplifying clauses", async () => {
                            const data = await work<{ clauses: Clause[] }>(
                              "clauses",
                              { document_id, high },
                            );
                            return {
                              analysis: {
                                ...r,
                                clauses: r.clauses?.map(
                                  (c) =>
                                    data.clauses.find(
                                      (a) => a.index === c.index,
                                    ) || c,
                                ),
                              },
                            };
                          })
                        }
                      >
                        Plain English · first 15 {high ? "high risk" : ""}
                      </Button>
                      {!clauses.length && <p>No matching clauses.</p>}
                      {!!clauses.length && (
                        <Virtuoso
                          style={{ height: 300 }}
                          data={clauses}
                          itemContent={(_, c) => (
                            <details key={c.index}>
                              <summary>
                                #{c.index} {c.type} · {c.risk_level} risk
                              </summary>
                              <p>
                                Risk {Math.round(c.risk_score * 100)}% ·
                                Confidence {Math.round(c.confidence * 100)}%
                              </p>
                              {c.text}
                              {c.summary && (
                                <Rich
                                  text={
                                    c.summary +
                                    "\n\n" +
                                    (c.negotiation_tip || "")
                                  }
                                />
                              )}
                            </details>
                          )}
                        />
                      )}
                    </>
                  ) : tab === "Q&A" ? (
                    <>
                      {chat.map((a, i) => (
                        <article key={i}>
                          <b>{a.question}</b>
                          <Rich text={a.answer} />
                          <p>
                            {a.flags.join(" ")} {a.valid.join(", ")}{" "}
                            {a.invalid.length
                              ? "Unverified citations " + a.invalid.join(", ")
                              : ""}
                          </p>
                        </article>
                      ))}
                      {[
                        "What are my obligations?",
                        "How can this agreement be terminated?",
                      ].map((t) => (
                        <button key={t} onClick={() => ask(t)}>
                          {t}
                        </button>
                      ))}
                      <form
                        className="stack"
                        onSubmit={(e) => {
                          e.preventDefault();
                          send(q);
                        }}
                      >
                        <input
                          aria-label="Question"
                          required
                          minLength={2}
                          maxLength={1000}
                          placeholder="Ask about this document…"
                          value={q}
                          onChange={(e) => ask(e.target.value)}
                        />
                        <Button disabled={!!busy}>Ask question</Button>
                      </form>
                    </>
                  ) : (
                    <Rich
                      text={
                        tab === "Simplified"
                          ? r.simplified_text
                          : r.risk_analysis
                      }
                    />
                  )}
                </div>
              </Panel>
            </>
          )}
        </PanelGroup>
        <Button
          variant="outline"
          disabled={!!busy}
          onClick={() => analyze(doc)}
        >
          Regenerate analysis
        </Button>
      </Report>
    </div>
  );
}
