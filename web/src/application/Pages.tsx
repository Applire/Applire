// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { type CSSProperties, useEffect, useLayoutEffect, useRef, useState } from "react";
import { type Application, api, type Box, type DocName, type Paper, type PaperLine, type Setting } from "../api";
import { useWords } from "../i18n";
import { useShared } from "../ui";
import { ArrowDown, ArrowUp } from "../ui/icons";
import { Stamp } from "../ui/Stamp";

interface Props {
  app: Application;
  doc: DocName;
  paper: Paper;
  changed: Set<string>;
  /** Its status has just changed. */
  stamped: boolean;
  locked: boolean;
  act: (work: () => Promise<Application>) => Promise<unknown>;
  revise: (request: string, line?: string) => Promise<unknown>;
}

const percent = (n: number) => `${n * 100}%`;

/** The real pages, exactly as they will be downloaded. Whatever is written on them can be clicked. */
/** Whether the letter still greets somebody who is no longer above it. */
function greets(paper: Paper, before: string, now: string): boolean {
  const gone = (before.match(/\p{L}{3,}/gu) ?? []).filter((word) => !now.includes(word));
  return Object.values(paper.lines).some((line) => line.text !== before && /,$/.test(line.text) && gone.some((word) => line.text.includes(word)));
}

export function Pages({ app, doc, paper, changed, stamped, locked, act, revise }: Props) {
  const t = useWords();
  const { say } = useShared();
  const [open, setOpen] = useState("");
  const [preview, setPreview] = useState<Setting | null>(null);
  const seen = preview ?? paper;
  const path = `/applications/${app.id}/${doc}`;

  useEffect(() => setPreview(null), [paper]);
  useEffect(() => setOpen(""), [doc]);

  return (
    <div className="papers">
      {Array.from({ length: seen.pages }, (_, i) => i + 1).map((page) => (
        <Sheet key={page} src={`/api/paper/${seen.key}/${page}.svg`}>
          {seen.boxes
            .filter((box) => box.page === page && box.id in paper.lines)
            .map((box) => (
              <Spot
                key={box.id}
                box={box}
                text={paper.lines[box.id].text}
                className={`${open === box.id ? "on" : ""} ${changed.has(box.id) ? "new" : ""}`}
                locked={locked}
                onOpen={() => setOpen(box.id)}
              />
            ))}
          {seen.boxes
            .filter((box) => box.page === page && box.id === open && paper.lines[box.id])
            .map((box) => (
              <LineEditor
                key={box.id}
                box={box}
                line={paper.lines[box.id]}
                onTry={(text) => {
                  if (text.trim()) void api.post<Setting>(`${path}/preview`, { line: box.id, text }).then(setPreview).catch(() => {});
                }}
                onSave={(text) => {
                  setOpen("");
                  const before = paper.lines[box.id].text;
                  if (text !== before) {
                    const save = (words: string) => act(() => api.patch(`${path}/line`, { line: box.id, text: words }));
                    void save(text).then(() => {
                      if (box.id === "recipient" && greets(paper, before, text)) {
                        say(t.docs.greeting, { label: t.docs.undo, run: () => void save(before) });
                      }
                    });
                  }
                  else setPreview(null);
                }}
                onMove={(by) => void act(() => api.post(`${path}/move`, { line: box.id, by }))}
                onRephrase={(request) => {
                  setOpen("");
                  void revise(request, box.id);
                }}
                onClose={() => {
                  setOpen("");
                  setPreview(null);
                }}
              />
            ))}
          {page === 1 && (
            <div className="seal" role="status">
              {app.status !== "draft" && <Stamp key={app.status} status={app.status} sent={app.sent} fresh={stamped} />}
            </div>
          )}
        </Sheet>
      ))}
    </div>
  );
}

/** Swap the picture only once the new one is there, so that the page never flickers. */
function Sheet({ src, children }: { src: string; children: React.ReactNode }) {
  const [shown, setShown] = useState(src);
  useEffect(() => {
    if (src === shown) return;
    const next = new Image();
    let current = true;
    next.onload = () => current && setShown(src);
    next.src = src;
    return () => {
      current = false;
    };
  }, [src, shown]);
  return (
    <div className="paper">
      <img src={shown} alt="" />
      {children}
    </div>
  );
}

function Spot({ box, text, className, locked, onOpen }: { box: Box; text: string; className: string; locked: boolean; onOpen: () => void }) {
  const edge = 0.003;
  const style: CSSProperties = {
    left: percent(box.x - edge * 1.4),
    top: percent(box.y - edge),
    width: percent(box.w + edge * 2.8),
    height: percent(box.h + edge * 2),
  };
  return <button type="button" className={`spot ${className}`} style={style} aria-label={text} disabled={locked} onClick={onOpen} />;
}

function LineEditor({ box, line, onTry, onSave, onMove, onRephrase, onClose }: {
  box: Box;
  line: PaperLine;
  onTry: (text: string) => void;
  onSave: (text: string) => void;
  onMove: (by: number) => void;
  onRephrase: (request: string) => void;
  onClose: () => void;
}) {
  const t = useWords();
  const [text, setText] = useState(line.text);
  const [asking, setAsking] = useState(false);
  const [request, setRequest] = useState("");
  const host = useRef<HTMLDivElement>(null);
  const [above, setAbove] = useState(false);
  const latest = useRef({ text, onSave, onClose });
  latest.current = { text, onSave, onClose };

  useLayoutEffect(() => {
    const element = host.current;
    if (!element) return;
    if (getComputedStyle(element).position === "fixed") return; // on a phone it has its own place
    // The dock floats over the page. The evidence is the point of this, so it must not hide there.
    const floor = document.querySelector(".dock")?.getBoundingClientRect().top ?? window.innerHeight;
    const { top, bottom } = element.getBoundingClientRect();
    const hidden = bottom + 16 - floor;
    if (hidden <= 0) return;
    const left = document.documentElement.scrollHeight - window.innerHeight - window.scrollY;
    if (left >= hidden && top - hidden > 160) window.scrollBy({ top: hidden, behavior: "smooth" });
    else if (box.y > 0.3) setAbove(true);
  }, [box.y]);
  useEffect(() => {
    if (text === line.text) return;
    const timer = window.setTimeout(() => onTry(text), 180);
    return () => window.clearTimeout(timer);
    // biome-ignore lint: only typing should set the page again
  }, [text]);
  useEffect(() => {
    // Clicking anywhere else keeps what was typed. Losing words is never the default.
    const away = (event: PointerEvent) => {
      if (!host.current?.contains(event.target as Node)) latest.current.onSave(latest.current.text);
    };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, []);

  const place: CSSProperties = {
    left: percent(Math.min(Math.max(0.01, box.x - 0.02), 0.32)),
    ...(above ? { bottom: percent(1 - box.y + 0.008) } : { top: percent(box.y + box.h + 0.008) }),
  };
  return (
    <div
      className="line-editor deep-ink"
      ref={host}
      style={place}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          onClose();
        }
      }}
    >
      {!line.fixed && (
        <textarea
          className="input"
          autoFocus
          aria-label={t.docs.line}
          rows={line.block ? 5 : undefined}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onFocus={(e) => e.target.setSelectionRange(e.target.value.length, e.target.value.length)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !line.block && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              onSave(text);
            }
          }}
        />
      )}
      {asking ? (
        <form
          className="row"
          onSubmit={(e) => {
            e.preventDefault();
            onRephrase(request.trim() || t.docs.rephrase);
          }}
        >
          <input className="input" autoFocus aria-label={t.docs.ask} placeholder={t.docs.ask} value={request} onChange={(e) => setRequest(e.target.value)} />
          <button type="submit" className="button small">
            {t.docs.send}
          </button>
        </form>
      ) : (
        <div className="tools">
          {!line.fixed && (
            <>
              <button type="button" className="button small" onClick={() => onSave(text)}>
                {t.docs.keep}
              </button>
              {!line.block && (
                <button type="button" className="button quiet small" onClick={() => setAsking(true)}>
                  {t.docs.rephrase}
                </button>
              )}
            </>
          )}
          {!line.block && (
            <button type="button" className="button bare small" onClick={() => onSave("")}>
              {t.docs.drop}
            </button>
          )}
          <span className="grow" />
          {!line.fixed && !line.block && (
            <>
              <button type="button" className="icon-button" aria-label={t.docs.up} title={t.docs.up} onClick={() => onMove(-1)}>
                <ArrowUp />
              </button>
              <button type="button" className="icon-button" aria-label={t.docs.down} title={t.docs.down} onClick={() => onMove(1)}>
                <ArrowDown />
              </button>
            </>
          )}
        </div>
      )}
      {line.by === "user" ? (
        <p className="small soft">{t.docs.yours}</p>
      ) : line.facts.length > 0 ? (
        <Basis line={line} />
      ) : null}
    </div>
  );
}

function Basis({ line }: { line: PaperLine }) {
  const t = useWords();
  return (
    <ul className="basis">
      <li className="sr">{t.docs.basis}</li>
      {line.facts.map((fact) => {
        const quotes = fact.quotes.length ? fact.quotes.slice(0, 2) : [{ quote: fact.text, source: "", kind: "typed", via: "" }];
        return quotes.map((q, i) => (
          <li key={`${fact.id}-${i}`}>
            <mark>{q.quote}</mark> {q.kind === "file" ? `${t.profile.from} ${q.source}` : t.profile.typed}
            {q.via && `, ${t.profile.through(q.via)}`}
          </li>
        ));
      })}
    </ul>
  );
}
