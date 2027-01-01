// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { Link } from "wouter";
import { api, follow, Problem, type State, type TaskView } from "../api";
import { useWords } from "../i18n";

// --- What the whole app knows ---------------------------------------------------------------

export interface Shared {
  state: State;
  refresh: () => Promise<void>;
  /** Show a short message, optionally with one thing to do about it and a page to look at first. */
  say: (text: string, action?: { label: string; run: () => void }, link?: { label: string; href: string }) => void;
  /** Run something the person asked for and explain it if it fails. */
  attempt: <T>(work: () => Promise<T>) => Promise<T | undefined>;
  /** End the program itself. Only the desktop app can. */
  quit: () => void;
  /** Write to the people who make Applire. The menu it is opened from is gone by then. */
  feedback: () => void;
}

export const SharedContext = createContext<Shared | null>(null);

export function useShared(): Shared {
  const shared = useContext(SharedContext);
  if (!shared) throw new Error("outside of the app");
  return shared;
}

export function useExplain(): (error: unknown) => string {
  const t = useWords();
  return useCallback(
    (error) => {
      const code = error instanceof Problem ? error.code : "internal";
      return t.errors[code] ?? t.errors.internal;
    },
    [t],
  );
}

// --- Loading ----------------------------------------------------------------------------------

/** Data from the server, with a way to load it again and to put in what an action returned. */
export function useData<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const current = useRef(path);
  current.current = path;

  const reload = useCallback(async () => {
    if (!path) return;
    try {
      const fresh = await api.get<T>(path);
      if (current.current === path) {
        setData(fresh);
        setError(null);
      }
    } catch (problem) {
      if (current.current === path) setError(problem);
    }
  }, [path]);

  useEffect(() => {
    setData(null);
    setError(null);
    void reload();
  }, [reload]);
  useEffect(() => {
    // Coming back to this tab, perhaps from an agent's chat: show what has changed meanwhile.
    const look = () => {
      if (document.visibilityState !== "visible" || !path) return;
      api.get<T>(path).then((fresh) => current.current === path && setData(fresh), () => {});
    };
    document.addEventListener("visibilitychange", look);
    return () => document.removeEventListener("visibilitychange", look);
  }, [path]);

  return { data, error, reload, setData };
}

/** Instead of an empty page: what is wrong, and a way on. If Applire was only restarted, it goes on by itself. */
export function Lost({ error, reload }: { error: unknown; reload: () => Promise<void> }) {
  const t = useWords();
  const explain = useExplain();
  const offline = error instanceof Problem && error.code === "offline";
  const gone = error instanceof Problem && error.code === "not_found"; // asking again brings nothing back
  useEffect(() => {
    if (!offline) return;
    const timer = window.setInterval(() => void reload(), 3000);
    return () => window.clearInterval(timer);
  }, [offline, reload]);
  return (
    <main className="page narrow stack" role="alert">
      <p>{explain(error)}</p>
      <div>
        {gone ? (
          <Link href="/" className="button">
            {t.job.home}
          </Link>
        ) : (
          <button type="button" className="button" onClick={() => void reload()}>
            {t.app.again}
          </button>
        )}
      </div>
    </main>
  );
}

/** Follow a running task. `onEnd` is called once, when it is over. */
export function useTask(taskId: string, onEnd: (view: TaskView) => void, onStep?: (view: TaskView) => void) {
  const [view, setView] = useState<TaskView | null>(null);
  const callbacks = useRef({ onEnd, onStep });
  callbacks.current = { onEnd, onStep };

  useEffect(() => {
    setView(null);
    if (!taskId) return;
    return follow(taskId, (next) => {
      setView(next);
      if (next.state === "running") callbacks.current.onStep?.(next);
      else callbacks.current.onEnd(next);
    });
  }, [taskId]);

  return view;
}

// --- Pieces -------------------------------------------------------------------------------------

export function Menu({ label, children, trigger, className = "icon-button", up = false }: {
  label: string;
  children: ReactNode;
  trigger: ReactNode;
  className?: string;
  up?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const anchor = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const away = (event: Event) => {
      if (event instanceof KeyboardEvent ? event.key === "Escape" : !anchor.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", away);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("keydown", away);
    };
  }, [open]);

  return (
    <div className="menu-anchor" ref={anchor}>
      <button type="button" className={className} aria-label={label} aria-expanded={open} onClick={() => setOpen(!open)}>
        {trigger}
      </button>
      {open && (
        // biome-ignore lint: clicks bubble up from real buttons and links inside
        <div className={`menu paper-ink ${up ? "up" : ""}`} onClick={() => setOpen(false)}>
          {children}
        </div>
      )}
    </div>
  );
}

export function FilePick({ accept, multiple = false, onPick, className = "button", children }: {
  accept: string;
  multiple?: boolean;
  onPick: (files: File[]) => void;
  className?: string;
  children: ReactNode;
}) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <button type="button" className={className} onClick={() => input.current?.click()}>
        {children}
      </button>
      <input
        ref={input}
        type="file"
        hidden
        accept={accept}
        multiple={multiple}
        onChange={(event) => {
          const files = [...(event.target.files ?? [])];
          event.target.value = "";
          if (files.length) onPick(files);
        }}
      />
    </>
  );
}

/** Make an element accept dropped files. */
export function useDrop(onFiles: (files: File[]) => void) {
  const [over, setOver] = useState(false);
  return {
    over,
    handlers: {
      onDragOver: (event: React.DragEvent) => {
        event.preventDefault();
        setOver(true);
      },
      onDragLeave: (event: React.DragEvent) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOver(false);
      },
      onDrop: (event: React.DragEvent) => {
        event.preventDefault();
        setOver(false);
        const files = [...event.dataTransfer.files];
        if (files.length) onFiles(files);
      },
    },
  };
}

export function Confirm({ text, action, onYes, onClose }: {
  text: string;
  action: string;
  onYes: () => void;
  onClose: () => void;
}) {
  const t = useWords();
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => dialog.current?.showModal(), []);
  return (
    <dialog ref={dialog} className="paper-ink" onClose={onClose}>
      <div className="stack">
        <p>{text}</p>
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="button quiet" autoFocus onClick={() => dialog.current?.close()}>
            {t.app.cancel}
          </button>
          <button
            type="button"
            className="button danger"
            onClick={() => {
              onYes();
              dialog.current?.close();
            }}
          >
            {action}
          </button>
        </div>
      </div>
    </dialog>
  );
}

export const CV_FILES = ".pdf,.docx,.odt,.txt,.md,.html,.png,.jpg,.jpeg,.webp";
export const AD_FILES = ".pdf,.docx,.txt,.html,.png,.jpg,.jpeg,.webp";

/** Browsers keep the clipboard to secure pages. At home, over plain HTTP, the old way still works. */
export async function copy(text: string): Promise<void> {
  if (navigator.clipboard) return navigator.clipboard.writeText(text);
  const area = document.createElement("textarea");
  area.value = text;
  document.body.append(area);
  area.select();
  document.execCommand("copy");
  area.remove();
}
