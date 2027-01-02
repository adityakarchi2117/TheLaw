import { QueryClient } from "@tanstack/react-query";
import type { User } from "../types";
export const cache = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 60000, retry: false, refetchOnWindowFocus: false },
  },
});
type Session = {
  user: User;
  access_token: string;
  refresh_token: string;
  expires_in: number;
};
let session: Session | undefined, expiry: number;
export function setSession(s?: Session) {
  session = s;
  clearTimeout(expiry);
  if (s)
    expiry = window.setTimeout(() => {
      window.dispatchEvent(new Event("expired"));
    }, s.expires_in * 1000);
}
export async function api<T>(
  path: string,
  data?: unknown,
  signal?: AbortSignal,
  method = data === undefined ? "GET" : "POST",
): Promise<T> {
  const current = session;
  const headers = new Headers();
  if (session) headers.set("Authorization", "Bearer " + session.access_token);
  const file = data instanceof FormData;
  if (!file && data !== undefined)
    headers.set("Content-Type", "application/json");
  const timeout = AbortSignal.timeout(300000);
  const res = await fetch("/api/v1/" + path, {
    method,
    cache: "no-store",
    credentials: "omit",
    headers,
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    body: file ? data : JSON.stringify(data),
  }).catch(() => {
    throw Error(
      timeout.aborted
        ? "Request timed out. Please retry."
        : "Cannot reach the API. Check the connection and retry.",
    );
  });
  if (!res.ok) {
    if (res.status === 401 && session && session === current)
      window.dispatchEvent(new Event("expired"));
    const body = await res.json().catch(() => ({}));
    throw Error(
      res.status >= 500 && res.status !== 503
        ? "Service unavailable. Please retry."
        : body.error ||
            body.detail?.[0]?.msg ||
            "Request failed (" + res.status + "). Please retry.",
    );
  }
  return path.endsWith("/download") ? (res.blob() as Promise<T>) : res.json();
}
export async function login(email: string, password: string) {
  const s = await api<Session>("auth/login", { email, password });
  setSession(s);
  return s.user;
}
export async function logout() {
  try {
    await api("auth/logout", { refresh_token: session?.refresh_token });
  } finally {
    setSession();
    cache.clear();
  }
}
