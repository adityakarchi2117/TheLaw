import { create } from "zustand";
import { api, cache } from "../services/api";
import { toast } from "sonner";
import type {
  User,
  Analysis,
  Research,
  Comparison,
  Answer,
  Options,
  Doc,
} from "../types";
type State = {
  user?: User;
  dialog?: string;
  options?: Options;
  provider: string;
  model: string;
  language: string;
  busy: string;
  used: number;
  cases: Research[];
  current?: Research;
  comparison?: Comparison;
  analysis?: Analysis;
  doc?: Doc;
  chat: (Answer & { question: string })[];
  file?: File;
  paste: string;
  input: string;
  description: string;
  a: string;
  b: string;
  problem: string;
};
const initial: State = {
  input: "Upload file",
  paste: "",
  description: "",
  a: "",
  b: "",
  provider: "",
  model: "",
  language: "English",
  busy: "",
  used: 0,
  cases: [],
  chat: [],
  problem: "",
};
export const useWork = create<State>(() => initial);
export const patch = useWork.setState,
  get = useWork.getState;
export function reset() {
  cache.clear();
  patch({ ...initial, options: get().options }, true);
}
export async function task(
  label: string,
  fn: () => Promise<Partial<State>>,
  kind?: "analysis" | "case",
) {
  const state = get();
  if (!state.user) return patch({ dialog: "Sign in" });
  if (state.busy) return;
  if (
    (kind === "analysis" && state.used >= 10) ||
    (kind === "case" && state.cases.length >= 10)
  )
    return toast.error(
      "Session limit reached. Sign in again to start a new session.",
    );
  patch({ busy: label, problem: "" });
  try {
    const result = await fn();
    if (get().user === state.user)
      patch({ ...result, used: state.used + Number(kind === "analysis") });
  } catch (e) {
    if (get().user === state.user) {
      const problem = (e as Error).message;
      patch({ problem });
      toast.error(problem);
    }
  } finally {
    if (get().user === state.user) patch({ busy: "" });
  }
}
export async function work<T>(
  mode: string,
  body: Record<string, unknown> = {},
) {
  const { options, language, model, provider } = get();
  const config = options || (await api<Options>("workspace"));
  return api<T>("workspace/" + mode, {
    language,
    model: model || config.model,
    provider: provider || config.provider,
    ...body,
  });
}
