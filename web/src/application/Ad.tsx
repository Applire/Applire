// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import type { Application, Requirement, Standing, Verdict } from "../api";
import { useWords } from "../i18n";

type Piece = { text: string; requirement?: Requirement };

/** Cut a line into plain text and the passages the requirements come from. */
function cut(line: string, requirements: Requirement[]): Piece[] {
  let pieces: Piece[] = [{ text: line }];
  for (const requirement of requirements) {
    // A quote may run over a line break. Its parts are marked line by line.
    for (const part of requirement.quote.split("\n").map((p) => p.trim()).filter((p) => p.length > 2)) {
      pieces = pieces.flatMap((piece) => {
        const at = piece.requirement ? -1 : piece.text.indexOf(part);
        if (at < 0) return [piece];
        return [
          { text: piece.text.slice(0, at) },
          { text: part, requirement },
          { text: piece.text.slice(at + part.length) },
        ].filter((p) => p.text);
      });
    }
  }
  return pieces;
}

/** Ads come as plain text. What was a heading or a list there is set as one here. */
function shape(line: string, next: string | undefined): "head" | "bullet" | "line" {
  const text = line.trim();
  if (/^[•\-–*·]\s/.test(text)) return "bullet";
  if (text && text.length < 60 && next?.trim() && !/[.,;:!?]$/.test(text.replace(/:$/, ""))) return "head";
  return "line";
}

export function Ad({ app, asked, onAsk }: { app: Application; asked: string[]; onAsk: (questionId: string) => void }) {
  const t = useWords();
  const [open, setOpen] = useState<{ id: string; x: number; y: number } | null>(null);
  const sheet = useRef<HTMLDivElement>(null);
  const verdicts = useMemo(() => new Map(app.match.verdicts.map((v) => [v.requirement, v])), [app.match.verdicts]);
  const blocks = useMemo(
    () =>
      app.job_text.split(/\n{2,}/).map((block) =>
        block.split("\n").map((line, i, all) => ({
          shape: shape(line, all[i + 1]),
          pieces: cut(line.replace(/^\s*[•\-–*·]\s+/, ""), app.job.requirements),
        })),
      ),
    [app.job_text, app.job.requirements],
  );

  useEffect(() => {
    if (!open) return;
    const close = (event: PointerEvent) => {
      if (!(event.target as Element).closest(".note, .mark")) setOpen(null);
    };
    document.addEventListener("pointerdown", close);
    return () => document.removeEventListener("pointerdown", close);
  }, [open]);

  // The passage the question is about comes into view by itself.
  const wanted = asked.join(" ");
  // biome-ignore lint: only a new question should move the page
  useEffect(() => {
    const host = sheet.current;
    const passage = host?.querySelector<HTMLElement>(".mark.asked");
    if (!host || !passage || host.scrollHeight <= host.clientHeight) return;
    const top = passage.getBoundingClientRect().top - host.getBoundingClientRect().top + host.scrollTop;
    host.scrollTo({ top: Math.max(0, top - host.clientHeight * 0.4), behavior: "smooth" });
  }, [wanted, verdicts.size > 0]);

  if (!app.job_text) return <article className="ad paper-ink" style={{ minHeight: "60vh" }} />;

  const show = (requirement: Requirement, element: HTMLElement) => {
    const host = sheet.current?.getBoundingClientRect();
    if (!host) return;
    const box = element.getClientRects()[0];
    setOpen({ id: requirement.id, x: Math.max(8, Math.min(box.left - host.left, host.width - 350)), y: box.bottom - host.top + (sheet.current?.scrollTop ?? 0) + 8 });
  };
  const mark = (piece: Piece, key: number): ReactNode => {
    const requirement = piece.requirement;
    const verdict = requirement && verdicts.get(requirement.id);
    if (!requirement || !verdict) return piece.text;
    return (
      <span
        key={key}
        role="button"
        tabIndex={0}
        className={`mark ${verdict.status} fresh ${asked.includes(requirement.id) ? "asked" : ""}`}
        style={{ cursor: "pointer", animationDelay: `${app.job.requirements.indexOf(requirement) * 0.12}s` }}
        onClick={(e) => show(requirement, e.currentTarget)}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            show(requirement, e.currentTarget);
          }
          if (e.key === "Escape") setOpen(null);
        }}
      >
        {piece.text}
      </span>
    );
  };
  const requirement = app.job.requirements.find((r) => r.id === open?.id);

  return (
    <article className="ad paper-ink">
      <div className="text" ref={sheet}>
        {blocks.map((block, b) => (
          <p key={b}>
            {block.map((line, l) => (
              <span key={l} className={line.shape}>
                {line.pieces.map(mark)}
              </span>
            ))}
          </p>
        ))}
        {open && requirement && (
          <div className="note deep-ink" ref={(note) => note?.scrollIntoView({ block: "nearest", behavior: "smooth" })} style={{ left: open.x, top: open.y }} role="status">
            <Note
              requirement={requirement}
              verdict={verdicts.get(requirement.id)}
              question={app.match.questions.find((q) => q.requirements.includes(requirement.id) && ["open", "skipped", "failed"].includes(q.state))?.id}
              onAsk={(id) => {
                setOpen(null);
                onAsk(id);
              }}
            />
            <span className="sr">{t.app.close}</span>
          </div>
        )}
      </div>
      {verdicts.size > 0 && <Legend present={[...verdicts.values()].map((v) => v.status)} />}
    </article>
  );
}

function Note({ requirement, verdict, question, onAsk }: { requirement: Requirement; verdict?: Verdict; question?: string; onAsk: (id: string) => void }) {
  const t = useWords();
  return (
    <>
      <strong>{requirement.text}</strong>
      {verdict?.note && <span>{verdict.note}</span>}
      {question && (
        <button type="button" className="link" style={{ justifySelf: "start" }} onClick={() => onAsk(question)}>
          {t.job.answer}
        </button>
      )}
    </>
  );
}

function Legend({ present }: { present: Standing[] }) {
  const t = useWords();
  return (
    <div className="legend">
      {(["yes", "partly", "open", "no"] as const)
        .filter((s) => present.includes(s))
        .map((s) => (
          <span key={s}>
            <span className={`mark ${s}`}>{t.job.legend[s]}</span>
          </span>
        ))}
    </div>
  );
}
