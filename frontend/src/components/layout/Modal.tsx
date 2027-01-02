import * as Dialog from "@radix-ui/react-dialog";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { useNavigate } from "react-router-dom";
import { X } from "lucide-react";
import { toast } from "sonner";
import { links } from "../../App";
import { patch, useWork, reset, work, task } from "../../stores/work";
import { api, login, logout } from "../../services/api";
import { Button } from "../ui/button";
import { copy } from "../../utils/files";
type Fields = {
  email: string;
  password: string;
  role: string;
  org_name: string;
};
export default function Modal() {
  const { user, dialog, options, model, provider, busy } = useWork(),
    go = useNavigate(),
    [q, set] = useState(""),
    [error, fail] = useState(""),
    [custom, edit] = useState(false);
  const {
    register,
    handleSubmit,
    formState: { isSubmitting },
  } = useForm<Fields>();
  const create = dialog === "Create account",
    close = () => patch({ dialog: undefined });
  const prov = provider || options?.provider || "",
    name = model || options?.model || "",
    models = options?.models[prov] || [];
  return (
    <Dialog.Root open onOpenChange={close}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="modal stack" aria-describedby={undefined}>
          <Dialog.Title>{dialog}</Dialog.Title>
          <Dialog.Close className="absolute right-5 top-5" aria-label="Close">
            <X />
          </Dialog.Close>
          {dialog === "Quick search" ? (
            <>
              <input
                placeholder="Find a tool…"
                aria-label="Search tools"
                value={q}
                onChange={(e) => set(e.target.value)}
              />
              {links
                .filter(
                  ([p, t]) =>
                    (p != "/admin" || user?.role === "admin") &&
                    t.toLowerCase().includes(q.toLowerCase()),
                )
                .map(([p, t, I]) => (
                  <button
                    key={p}
                    onClick={() => {
                      go(p);
                      close();
                    }}
                  >
                    <I />
                    {t}
                  </button>
                ))}
            </>
          ) : dialog === "Settings" ? (
            <>
              {options ? (
                <>
                  <label>
                    AI provider
                    <select
                      value={prov}
                      onChange={(e) => {
                        edit(false);
                        patch({
                          provider: e.target.value,
                          model: options.models[e.target.value][0],
                        });
                      }}
                    >
                      {Object.keys(options.models).map((p) => (
                        <option key={p}>{p}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Model
                    <select
                      value={custom || !models.includes(name) ? "custom" : name}
                      onChange={(e) => {
                        edit(e.target.value === "custom");
                        if (e.target.value !== "custom")
                          patch({ model: e.target.value });
                      }}
                    >
                      {models.map((m) => (
                        <option key={m}>{m}</option>
                      ))}
                      <option value="custom">Custom model</option>
                    </select>
                  </label>
                  {(custom || !models.includes(name)) && (
                    <input
                      aria-label="Custom model"
                      value={name}
                      onChange={(e) => patch({ model: e.target.value })}
                    />
                  )}
                  <p>
                    {options.mock
                      ? "Offline mock mode is active."
                      : "Provider keys are managed on the server."}{" "}
                    Analysis uses up to {options.chars.toLocaleString()}{" "}
                    characters per input.
                  </p>
                  <Button
                    disabled={!!busy}
                    onClick={() =>
                      task("Checking connection", async () => {
                        const r = await work<{ connected: boolean }>("connect");
                        if (!r.connected)
                          throw Error(
                            "Connection failed. Check server keys and model.",
                          );
                        toast.success(
                          options.mock ? "Mock model responded" : "Connected",
                        );
                        return {};
                      })
                    }
                  >
                    Check connection
                  </Button>
                </>
              ) : (
                <Button onClick={() => location.reload()}>
                  Reconnect to API
                </Button>
              )}
            </>
          ) : dialog === "Help & shortcuts" ? (
            <>
              <p>
                Upload a contract or paste its text. Sign in to store and
                analyze it, then ask questions or download the report. Clearing
                results keeps the encrypted original in My Documents.
              </p>
              <p>
                Case Research searches Indian laws. Compare Contracts aligns
                clauses and measures the change in risk. Review AI output with a
                qualified lawyer.
              </p>
              <p>
                Ctrl / ⌘ K opens search. Escape closes dialogs. Use arrow keys
                on split dividers to resize.
              </p>
              <p>
                Powered by LangGraph, FAISS and the configured language model.
              </p>
            </>
          ) : dialog === "Account" ? (
            <>
              <p>
                {user?.email} · {user?.role}
              </p>
              <Button variant="outline" onClick={() => copy(user!.user_id)}>
                Copy user ID
              </Button>
              <Button
                onClick={async () => {
                  try {
                    await logout();
                  } catch {
                    toast.error(
                      "Server logout failed. Session cleared locally.",
                    );
                  }
                  reset();
                  go("/");
                }}
              >
                Sign out
              </Button>
            </>
          ) : (
            <form
              className="stack"
              onSubmit={handleSubmit(
                async ({ email, password, role, org_name }) => {
                  try {
                    if (!z.email().safeParse(email).success)
                      throw Error("Enter a valid email.");
                    if (create)
                      await api("auth/register", {
                        email,
                        password,
                        role,
                        org_name: org_name || null,
                      });
                    const account = await login(email, password);
                    patch({ user: account, problem: "" });
                    close();
                    toast.success("Signed in");
                  } catch (e) {
                    fail((e as Error).message);
                  }
                },
              )}
            >
              <label>
                Email
                <input
                  type="email"
                  required
                  autoComplete="username"
                  {...register("email")}
                />
              </label>
              <label>
                Password
                <input
                  type="password"
                  required
                  minLength={create ? 10 : 1}
                  maxLength={128}
                  autoComplete={create ? "new-password" : "current-password"}
                  {...register("password")}
                />
              </label>
              {create && (
                <>
                  <p>
                    Use 10+ characters with upper and lower case letters and a
                    number.
                  </p>
                  <label>
                    Workspace name
                    <input
                      minLength={2}
                      maxLength={120}
                      {...register("org_name")}
                    />
                  </label>
                  <label>
                    Role
                    <select {...register("role")}>
                      <option>lawyer</option>
                      <option>client</option>
                      <option>admin</option>
                    </select>
                  </label>
                </>
              )}
              {error && <p role="alert">{error}</p>}
              <Button disabled={isSubmitting}>
                {isSubmitting ? "Please wait…" : dialog}
              </Button>
              <button
                type="button"
                onClick={() =>
                  patch({ dialog: create ? "Sign in" : "Create account" })
                }
              >
                {create ? "Sign in instead" : "Create account"}
              </button>
            </form>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
