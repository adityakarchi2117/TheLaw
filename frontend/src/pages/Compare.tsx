import { useState } from "react";
import { useWork, patch, work, task } from "../stores/work";
import type { Comparison } from "../types";
import { Button } from "../components/ui/button";
import Report, { Rich } from "../components/shared/Report";
export default function Compare() {
  const { a, b, comparison: r, busy } = useWork(),
    [status, set] = useState("All");
  return (
    <div className="stack">
      <h1>Compare Contracts</h1>
      <form
        className="paper stack pad"
        onSubmit={(e) => {
          e.preventDefault();
          set("All");
          task(
            "Comparing contracts",
            async () => ({
              comparison: await work<Comparison>("compare", {
                text: a,
                other: b,
              }),
            }),
            "analysis",
          );
        }}
      >
        <div className="tools">
          <label>
            Original
            <textarea
              disabled={!!busy}
              required
              value={a}
              onChange={(e) =>
                patch({ a: e.target.value, comparison: undefined })
              }
            />
          </label>
          <label>
            Revision
            <textarea
              disabled={!!busy}
              required
              value={b}
              onChange={(e) =>
                patch({ b: e.target.value, comparison: undefined })
              }
            />
          </label>
        </div>
        <Button disabled={!!busy}>Compare versions</Button>
      </form>
      {r && (
        <Report
          result={r}
          text={r.summary + "\n" + JSON.stringify(r.changes, null, 2)}
        >
          <h2>Risk {r.risk_delta.direction}</h2>
          {[
            r.risk_delta.original_avg_score,
            r.risk_delta.revised_avg_score,
          ].map((v, i) => (
            <label key={i}>
              {i ? "Revised" : "Original"} · {(v * 100).toFixed(1)}%
              <progress value={v} max={1} />
            </label>
          ))}
          <p>{r.risk_delta.new_high_risk} new high-risk clauses</p>
          <Rich text={r.summary} />
          <div className="tabs">
            {["All", "modified", "added", "removed", "unchanged"].map((t) => (
              <button
                key={t}
                aria-pressed={status === t}
                onClick={() => set(t)}
              >
                {t} (
                {r.changes.filter((c) => t === "All" || c.status === t).length})
              </button>
            ))}
          </div>
          {r.changes.map(
            (c, i) =>
              (status === "All" || status === c.status) && (
                <details key={i} open={c.status === "modified"}>
                  <summary>
                    Clause {i + 1} · {c.status} ·{" "}
                    {Math.round(100 * c.similarity)}% similar
                  </summary>
                  <div className="tools">
                    <div>
                      Original<p>{c.original || "—"}</p>
                    </div>
                    <div>
                      Revision<p>{c.revised || "—"}</p>
                    </div>
                  </div>
                </details>
              ),
          )}
          <button
            onClick={() => patch({ comparison: undefined, a: "", b: "" })}
          >
            Clear comparison
          </button>
        </Report>
      )}
    </div>
  );
}
