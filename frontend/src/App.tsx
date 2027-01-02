import { lazy, Suspense, useEffect, useState } from "react";
import {
  Routes,
  Route,
  NavLink,
  useLocation,
  useNavigate,
  Navigate,
} from "react-router-dom";
import {
  FileText,
  BookOpen,
  GitCompareArrows,
  FolderClosed,
  ShieldCheck,
  Scale,
  Settings,
  Search,
  PanelLeft,
  ChevronRight,
  Sun,
  Moon,
  Monitor,
  CircleHelp,
  UserRound,
  ChevronsUpDown,
  LoaderCircle,
} from "lucide-react";
import { MotionConfig, LazyMotion, domAnimation, m } from "motion/react";
import { useQuery } from "@tanstack/react-query";
import { toast, Toaster } from "sonner";
import { api, setSession } from "./services/api";
import { patch, useWork, reset } from "./stores/work";
import type { Options } from "./types";
import { Skeleton } from "./components/ui/skeleton";
import Document from "./pages/Document";
const Modal = lazy(() => import("./components/layout/Modal")),
  Research = lazy(() => import("./pages/Research")),
  Compare = lazy(() => import("./pages/Compare")),
  Library = lazy(() => import("./pages/Library")),
  Admin = lazy(() => import("./pages/Admin"));
export const links = [
  ["/", "Document Simplifier", FileText],
  ["/research", "Case Research", BookOpen],
  ["/compare", "Compare Contracts", GitCompareArrows],
  ["/library", "My Documents", FolderClosed],
  ["/admin", "Security Admin", ShieldCheck],
] as const;
export default function App() {
  const { user, busy, dialog, problem, used, cases } = useWork(),
    { pathname } = useLocation(),
    navigate = useNavigate();
  const [collapsed, collapse] = useState(false),
    [mobile, show] = useState(false),
    [theme, setTheme] = useState(localStorage.theme || "System");
  const pages = links.filter(
    ([path]) => path != "/admin" || user?.role === "admin",
  );
  const options = useQuery({
    queryKey: ["options"],
    queryFn: ({ signal }) => api<Options>("workspace", undefined, signal),
  });
  useEffect(() => {
    patch({ options: options.data });
  }, [options.data]);
  useEffect(() => {
    localStorage.theme = theme;
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  useEffect(() => {
    show(false);
    window.scrollTo(0, 0);
  }, [pathname]);
  useEffect(() => {
    function expire() {
      setSession();
      reset();
      toast.error("Session expired. Please sign in again.");
      navigate("/");
      patch({ dialog: "Sign in" });
    }
    function keys(e: KeyboardEvent) {
      if (e.key === "Escape") show(false);
      if ((e.ctrlKey || e.metaKey) && e.key === "k") {
        e.preventDefault();
        patch({ dialog: "Quick search" });
      }
    }
    window.addEventListener("expired", expire);
    window.addEventListener("keydown", keys);
    return () => {
      window.removeEventListener("expired", expire);
      window.removeEventListener("keydown", keys);
    };
  }, [navigate]);
  const Theme = theme === "System" ? Monitor : theme === "Dark" ? Moon : Sun;
  return (
    <MotionConfig reducedMotion="user">
      <LazyMotion features={domAnimation}>
        <div
          className={
            "shell " + (collapsed ? "small " : "") + (mobile ? "open" : "")
          }
        >
          {mobile && (
            <button
              className="shade"
              aria-label="Close navigation"
              onClick={() => show(false)}
            />
          )}
          <aside>
            <div className="brand">
              <Scale /> <span>TheLaw</span>
            </div>
            <button
              className="search"
              title="Quick search"
              onClick={() => patch({ dialog: "Quick search" })}
            >
              <Search />
              <span>Quick search</span>
              <kbd>Ctrl K</kbd>
            </button>
            <nav aria-label="Main">
              <small>Workspace</small>
              {pages.map(([path, title, Icon]) => (
                <NavLink
                  key={path}
                  title={title}
                  aria-label={title}
                  to={path}
                  onClick={() => show(false)}
                >
                  <Icon />
                  <span>{title}</span>
                </NavLink>
              ))}
            </nav>
            <div className="mt-auto">
              {user && (
                <div className="usage">
                  <small>Session usage</small>Analyses {used}/10
                  <progress aria-label="Analyses used" max="10" value={used} />
                  Case searches {cases.length}/10
                  <progress
                    aria-label="Case searches used"
                    max="10"
                    value={cases.length}
                  />
                </div>
              )}
              {[
                ["Settings", Settings],
                ["Help & shortcuts", CircleHelp],
              ].map(([name, Icon]) => (
                <button
                  key={String(name)}
                  title={String(name)}
                  onClick={() => {
                    show(false);
                    patch({ dialog: String(name) });
                  }}
                >
                  <Icon />
                  <span>{String(name)}</span>
                </button>
              ))}
              <button
                className="account"
                title={user ? "Account" : "Sign in"}
                onClick={() => {
                  show(false);
                  patch({ dialog: user ? "Account" : "Sign in" });
                }}
              >
                <i>
                  <UserRound />
                </i>
                <span>
                  {user?.email || "Sign in"}
                  <em>{user?.role || "Access your workspace"}</em>
                </span>
                <ChevronsUpDown />
              </button>
            </div>
          </aside>
          <div className="min-w-0">
            <header>
              <button
                aria-label="Toggle navigation"
                onClick={() =>
                  window.innerWidth <= 800
                    ? show(!mobile)
                    : collapse(!collapsed)
                }
              >
                <PanelLeft />
              </button>
              <NavLink to="/">Workspace</NavLink>
              <ChevronRight size={14} />
              <strong>{pages.find(([p]) => p === pathname)?.[1]}</strong>
              <div className="ml-auto flex items-center gap-3">
                {options.data?.mock && <small>Mock LLM</small>}
                <label className="theme">
                  <Theme />
                  <select
                    aria-label="Theme"
                    value={theme}
                    onChange={(e) => setTheme(e.target.value)}
                  >
                    {["Light", "Dark", "System"].map((t) => (
                      <option key={t}>{t}</option>
                    ))}
                  </select>
                </label>
                <button
                  aria-label="Settings"
                  onClick={() => patch({ dialog: "Settings" })}
                >
                  <Settings />
                </button>
              </div>
            </header>
            <main>
              {busy && (
                <div role="status" className="notice sticky top-2 z-10">
                  <LoaderCircle className="animate-spin" />
                  {busy}…
                </div>
              )}
              {problem && (
                <div role="alert" className="notice">
                  {problem}
                  <button onClick={() => patch({ problem: "" })}>
                    Dismiss
                  </button>
                </div>
              )}
              <Suspense fallback={<Skeleton />}>
                <m.div key={pathname} initial={{ y: 5 }} animate={{ y: 0 }}>
                  <Routes>
                    <Route path="/" element={<Document />} />
                    <Route path="/research" element={<Research />} />
                    <Route path="/compare" element={<Compare />} />
                    <Route path="/library" element={<Library />} />
                    {user?.role === "admin" && (
                      <Route path="/admin" element={<Admin />} />
                    )}
                    <Route path="*" element={<Navigate to="/" replace />} />
                  </Routes>
                </m.div>
              </Suspense>
            </main>
          </div>
          <Suspense>{dialog && <Modal key={dialog} />}</Suspense>
          <Toaster richColors />
        </div>
      </LazyMotion>
    </MotionConfig>
  );
}
