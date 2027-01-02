import { lazy, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  Upload,
  TextAlignStart,
  ArrowRight,
  Languages,
  LockKeyhole,
  Sparkles,
  X,
  ArrowUpRight,
  ChevronDown,
} from "lucide-react";
import { toast } from "sonner";
import { useWork, patch, task, work, get } from "../stores/work";
import { api, cache } from "../services/api";
import { validate } from "../utils/files";
import { Button } from "../components/ui/button";
import type { Doc, Analysis } from "../types";
const Pdf = lazy(() => import("../features/Pdf"));
const Result = lazy(() => import("../features/Result"));
export async function analyze(existing?: Doc) {
  await task(
    "Analyzing document",
    async () => {
      const { file, paste, input, user } = get();
      let doc = existing;
      if (!doc) {
        const upload =
          input === "Upload file"
            ? file
            : new File([paste], "Pasted text.txt", { type: "text/plain" });
        if (!upload?.size) throw Error("Select a file or paste some text.");
        const data = new FormData();
        data.append("file", upload);
        try {
          doc = await api<Doc>("documents", data);
        } catch (e) {
          if (
            !/duplicate|already/i.test((e as Error).message) ||
            get().user !== user
          )
            throw e;
          const hash = Array.from(
            new Uint8Array(
              await crypto.subtle.digest("SHA-256", await upload.arrayBuffer()),
            ),
          )
            .map((x) => x.toString(16).padStart(2, "0"))
            .join("");
          if (get().user !== user) throw e;
          doc = (await api<{ documents: Doc[] }>("documents")).documents.find(
            (d) => d.sha256 === hash,
          );
          if (!doc) throw e;
        }
        cache.invalidateQueries({ queryKey: ["documents"] });
      }
      if (get().user !== user) return {};
      const analysis = await work<Analysis>("document", {
        document_id: doc.document_id,
      });
      return { analysis, doc, chat: [], file: undefined, paste: "" };
    },
    "analysis",
  );
}
function Preview({ file }: { file: File }) {
  const [preview, set] = useState("");
  useEffect(() => {
    let current = true;
    if (/\.txt$/i.test(file.name))
      file
        .slice(0, 16000)
        .text()
        .then((text) => {
          if (current) set(text);
        })
        .catch(() => {
          if (current) set("Preview unavailable");
        });
    return () => {
      current = false;
    };
  }, [file]);
  return (
    <div className="stack">
      <button
        aria-label={"Remove " + file.name}
        onClick={() => patch({ file: undefined })}
      >
        <X />
        {file.name} · {Math.ceil(file.size / 1024)} KB
      </button>
      {/\.pdf$/i.test(file.name) ? (
        <Pdf file={file} />
      ) : (
        /\.txt$/i.test(file.name) && (
          <div
            aria-label="Text preview"
            className="whitespace-pre-wrap overflow-auto max-h-64 wrap-anywhere"
          >
            {preview}
            {file.size > 16000 ? "…" : ""}
          </div>
        )
      )}
    </div>
  );
}
export default function Document() {
  const { analysis, busy, input, file, paste, options, language } = useWork(),
    pick = useRef<HTMLInputElement>(null),
    [drag, hover] = useState(false);
  const limit = options?.limit || 10485760,
    upload = input === "Upload file";
  function select(f?: File) {
    if (!f) return;
    const error = validate(f, limit);
    if (error) return toast.error(error);
    patch({ file: f, problem: "" });
  }
  if (analysis) return <Result result={analysis} />;
  return (
    <>
      <div className="intro">
        <div>
          <h1>Document Simplifier</h1>
          <p>
            Turn complex legal documents into plain language and spot potential
            risks.
          </p>
        </div>
        <img src="/court.svg" alt="" />
      </div>
      <section className="paper compose">
        <div className="tabs">
          {["Upload file", "Paste text"].map((t, i) => (
            <button
              key={t}
              aria-pressed={input === t}
              onClick={() => patch({ input: t })}
            >
              {i ? <TextAlignStart /> : <Upload />}
              {t}
            </button>
          ))}
        </div>
        <div className="inside">
          {upload ? (
            <>
              <input
                hidden
                ref={pick}
                type="file"
                accept=".pdf,.docx,.txt"
                onChange={(e) => {
                  select(e.target.files?.[0]);
                  e.target.value = "";
                }}
              />
              {file ? (
                <Preview file={file} />
              ) : (
                <div
                  className={"drop " + (drag ? "drag" : "")}
                  onDragOver={(e) => {
                    e.preventDefault();
                    hover(true);
                  }}
                  onDragLeave={() => hover(false)}
                  onDrop={(e) => {
                    e.preventDefault();
                    hover(false);
                    select(e.dataTransfer.files[0]);
                  }}
                  onClick={() => pick.current?.click()}
                >
                  <img src="/folder.svg" alt="" />
                  <h2>Drop your document here</h2>
                  <p>
                    PDF, DOCX or TXT · Up to {Math.round(limit / 1048576)} MB
                  </p>
                  <Button variant="outline">
                    <Upload />
                    Browse files
                  </Button>
                </div>
              )}
            </>
          ) : (
            <textarea
              aria-label="Document text"
              className="paste"
              placeholder="Paste your legal document here…"
              value={paste}
              onChange={(e) => patch({ paste: e.target.value })}
            />
          )}
          <div className="between controls">
            <label className="language">
              <Languages />
              <span>Output language</span>
              <div>
                <select
                  aria-label="Output language"
                  value={language}
                  onChange={(e) => patch({ language: e.target.value })}
                >
                  {[
                    "English",
                    "Hindi",
                    "Tamil",
                    "Bengali",
                    "Telugu",
                    "Marathi",
                    "Gujarati",
                    "Kannada",
                  ].map((l) => (
                    <option key={l}>{l}</option>
                  ))}
                </select>
                <ChevronDown />
              </div>
            </label>
            <Button
              disabled={!!busy}
              onClick={() =>
                upload && !file
                  ? pick.current?.click()
                  : !upload && !paste.trim()
                    ? toast.error("Paste your document first.")
                    : analyze()
              }
            >
              <Sparkles />
              {busy || "Analyze document"}
              <ArrowRight />
            </Button>
          </div>
        </div>
      </section>
      <p className="privacy">
        <LockKeyhole />
        Documents are encrypted at rest and access is restricted to authorized
        users.
      </p>
      <h2 className="more">More legal tools</h2>
      <div className="tools">
        {[
          [
            "research",
            "Case Research",
            "Find relevant Indian laws and sections.",
          ],
          [
            "compare",
            "Compare Contracts",
            "See clause changes and shifts in risk.",
          ],
        ].map(([path, title, desc]) => (
          <Link key={path} to={"/" + path} className="paper">
            <img src={"/" + path + ".svg"} alt="" />
            <div>
              <h3>{title}</h3>
              <p>{desc}</p>
            </div>
            <ArrowUpRight />
          </Link>
        ))}
      </div>
    </>
  );
}
