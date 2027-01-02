import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api, cache } from "../services/api";
import { task } from "../stores/work";
import { toast } from "sonner";
import Grid from "../components/shared/Grid";
export default function Admin() {
  const [severity, set] = useState("");
  const logs = useQuery({
    queryKey: ["events", severity],
    queryFn: ({ signal }) =>
      api<{ events: Record<string, string>[] }>(
        "admin/audit?limit=500&severity=" + severity,
        undefined,
        signal,
      ),
  });
  const status = useQuery({
    queryKey: ["security"],
    queryFn: ({ signal }) =>
      Promise.all([
        api<{ valid: boolean; total_checked: number; first_bad_seq: number }>(
          "admin/audit/verify",
          undefined,
          signal,
        ),
        api<{ alerts: unknown[] }>(
          "admin/alerts?window_minutes=60",
          undefined,
          signal,
        ),
      ]),
  });
  const refresh = () => {
    logs.refetch();
    status.refetch();
  };
  const events = logs.data?.events || [];
  return (
    <div className="stack">
      <h1>Security Admin</h1>
      <section className="paper pad stack">
        <div className="between">
          <button onClick={refresh}>
            {logs.error || status.error ? "Request failed · Retry" : "Refresh"}
          </button>
          <button
            onClick={() =>
              confirm("Purge expired documents?") &&
              task("Purging", async () => {
                const r = await api<{ purged_count: number }>(
                  "admin/retention/purge",
                  {},
                );
                toast.success(r.purged_count + " purged");
                cache.invalidateQueries({ queryKey: ["documents"] });
                refresh();
                return {};
              })
            }
          >
            Purge expired documents
          </button>
        </div>
        {status.data && (
          <>
            <h2>
              {status.data[0].total_checked} records ·{" "}
              {status.data[0].valid
                ? "Verified"
                : "Broken chain at " + status.data[0].first_bad_seq}
            </h2>
            <details>
              <summary>
                {status.data[1].alerts.length} alerts in the last hour
              </summary>
              {JSON.stringify(status.data[1].alerts)}
            </details>
          </>
        )}
        <label>
          Severity
          <select value={severity} onChange={(e) => set(e.target.value)}>
            <option value="">All</option>
            {["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"].map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </label>
        {logs.isPending ? (
          <div className="skeleton" />
        ) : (
          <>
            <div className="row">
              {[...new Set(events.map((e) => e.severity))].map((s) => (
                <button key={s} onClick={() => set(s)}>
                  {s}{" "}
                  <progress
                    aria-label={s + " events"}
                    max={events.length}
                    value={events.filter((e) => e.severity === s).length}
                  />
                  {events.filter((e) => e.severity === s).length}
                </button>
              ))}
            </div>
            <Grid<Record<string, string>>
              data={events}
              columns={Object.keys(events[0] || {}).map((k) => ({
                accessorKey: k,
                header: k,
                cell: (c: { getValue: () => unknown }) =>
                  typeof c.getValue() === "object"
                    ? JSON.stringify(c.getValue())
                    : String(c.getValue()),
              }))}
            />
          </>
        )}
      </section>
    </div>
  );
}
