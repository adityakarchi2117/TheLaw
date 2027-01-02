import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { api } from "../services/api";
import type { Doc } from "../types";
import { task, useWork, patch, get } from "../stores/work";
import Grid from "../components/shared/Grid";
import { download } from "../utils/files";
import { Button } from "../components/ui/button";
import { analyze } from "./Document";
export default function Library() {
  const { user, busy } = useWork(),
    go = useNavigate();
  const list = useQuery({
    queryKey: ["documents", user?.user_id],
    enabled: !!user,
    queryFn: ({ signal }) =>
      api<{ documents: Doc[] }>("documents", undefined, signal),
  });
  function actions(d: Doc) {
    const path = "documents/" + d.document_id;
    return (
      <div className="row">
        <button
          disabled={!!busy}
          onClick={async () => {
            await analyze(d);
            if (get().doc === d) go("/");
          }}
        >
          Analyze
        </button>
        <button
          disabled={!!busy}
          onClick={() =>
            task("Downloading", async () => {
              download(await api<Blob>(path + "/download"), d.filename);
              return {};
            })
          }
        >
          Download
        </button>
        {user?.role !== "client" &&
          (["Share", "Revoke", "Delete"] as const).map((action) => (
            <button
              disabled={!!busy}
              key={action}
              onClick={() => {
                const id =
                  action === "Delete"
                    ? confirm("Permanently delete " + d.filename + "?")
                    : prompt(action + " read access · enter user ID");
                if (!id) return;
                task(action, async () => {
                  if (action === "Share")
                    await api(path + "/share", {
                      target_user_id: id,
                      permission: "read",
                    });
                  else
                    await api(
                      path +
                        (action === "Delete"
                          ? ""
                          : "/share/" + encodeURIComponent(String(id))),
                      undefined,
                      undefined,
                      "DELETE",
                    );
                  toast.success("Document updated");
                  await list.refetch();
                  return action === "Delete" &&
                    get().doc?.document_id === d.document_id
                    ? { analysis: undefined, doc: undefined, chat: [] }
                    : {};
                });
              }}
            >
              {action}
            </button>
          ))}
      </div>
    );
  }
  return (
    <div className="stack">
      <h1>My Documents</h1>
      <section className="paper pad stack">
        {!user ? (
          <Button onClick={() => patch({ dialog: "Sign in" })}>
            Sign in to see your documents
          </Button>
        ) : list.isError ? (
          <button onClick={() => list.refetch()}>
            Unable to load documents. Retry
          </button>
        ) : list.isPending ? (
          <div className="skeleton" />
        ) : !list.data.documents.length ? (
          <Button onClick={() => go("/")}>Upload your first document</Button>
        ) : (
          <Grid
            data={list.data.documents}
            columns={[
              { accessorKey: "filename", header: "Document" },
              {
                accessorKey: "created_at",
                header: "Uploaded",
                cell: (c) =>
                  new Date(c.row.original.created_at).toLocaleDateString(),
              },
              { accessorKey: "size_bytes", header: "Bytes" },
              { header: "Actions", cell: (c) => actions(c.row.original) },
            ]}
          />
        )}
      </section>
    </div>
  );
}
