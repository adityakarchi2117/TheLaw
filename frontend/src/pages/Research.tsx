import { useState } from "react";
import { useWork, patch, work, task } from "../stores/work";
import type { Research } from "../types";
import { Button } from "../components/ui/button";
import Report, { Rich } from "../components/shared/Report";
import { api } from "../services/api";
const examples = {
  "Robbery & assault":
    "Three armed people robbed a jewellery shop and injured the owner. One accused was a minor.",
  "Cyber crime":
    "Someone accessed my bank account and used false identity documents to transfer money.",
  "Domestic violence":
    "A woman faces physical abuse from her husband over dowry demands and wants to file a case.",
};
export default function Research() {
  const { description, current: r, cases, busy } = useWork(),
    [laws, set] = useState<Record<string, string>[]>();
  return (
    <div className="stack">
      <h1>Case Research</h1>
      <form
        className="paper pad stack"
        onSubmit={(e) => {
          e.preventDefault();
          task(
            "Researching Indian law",
            async () => {
              const current = await work<Research>("research", {
                text: description,
              });
              set(undefined);
              return { cases: [current, ...cases], current };
            },
            "case",
          );
        }}
      >
        <label>
          Describe your case
          <textarea
            placeholder="What happened, where, and who was involved?"
            required
            minLength={3}
            value={description}
            onChange={(e) => patch({ description: e.target.value })}
          />
        </label>
        <div className="row">
          Examples{" "}
          {Object.entries(examples).map(([k, v]) => (
            <button
              type="button"
              key={k}
              onClick={() => patch({ description: v })}
            >
              {k}
            </button>
          ))}
        </div>
        <div className="row">
          <Button disabled={!!busy}>Research case</Button>
          <Button
            type="button"
            variant="outline"
            disabled={
              !!busy || description.length < 3 || description.length > 1000
            }
            onClick={() =>
              task("Searching statutes", async () => {
                set(
                  (
                    await api<{ results: Record<string, string>[] }>(
                      "laws/search",
                      { query: description },
                    )
                  ).results,
                );
                return { current: undefined };
              })
            }
          >
            Search statutes only
          </Button>
        </div>
      </form>
      {!!cases.length && (
        <details>
          <summary>Session history ({cases.length})</summary>
          {cases.map((v, i) => (
            <button
              key={i}
              onClick={() => {
                set(undefined);
                patch({ current: v, description: v.case_description });
              }}
            >
              {v.case_description.slice(0, 90)}
            </button>
          ))}
        </details>
      )}
      {laws && (
        <section className="paper stack pad">
          <h2>Matching statutes ({laws.length})</h2>
          {laws.map((v, i) => (
            <p key={i}>{Object.values(v).filter(Boolean).join(" · ")}</p>
          ))}
        </section>
      )}
      {r && (
        <Report
          result={r}
          text={
            r.case_analysis + "\n" + JSON.stringify(r.retrieved_laws, null, 2)
          }
        >
          <h2>Applicable sections ({r.retrieved_laws.length})</h2>
          <p>{r.case_description}</p>
          {r.retrieved_laws.map((v, i) => (
            <details key={i}>
              <summary>
                {v.act_name} § {v.section} · {v.title}
              </summary>
              {Object.entries(v).map(([k, x]) => (
                <p key={k}>
                  {k.replaceAll("_", " ")} ·{" "}
                  {k === "confidence"
                    ? Math.round(+x * (+x <= 1 ? 100 : 1)) + "%"
                    : String(x)}
                </p>
              ))}
            </details>
          ))}
          <Rich text={r.case_analysis} />
          <button
            onClick={() => patch({ current: undefined, description: "" })}
          >
            Clear case results
          </button>
        </Report>
      )}
    </div>
  );
}
