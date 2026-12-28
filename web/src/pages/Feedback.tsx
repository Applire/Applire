// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useRef, useState } from "react";
import { api, type PersonCard } from "../api";
import { useWords } from "../i18n";
import { copy, useShared } from "../ui";
import { Cross } from "../ui/icons";

const ADDRESS = "kontakt@applire.de";

/** A mail from the person's own mail program. Applire sends nothing, and it cannot attach the report either. */
export function Feedback({ person, onClose }: { person?: PersonCard; onClose: () => void }) {
  const t = useWords();
  const { state, attempt } = useShared();
  const [report, setReport] = useState(false);
  const [copied, setCopied] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => dialog.current?.showModal(), []);

  const about = [`Applire ${state.version}`, state.system, state.llm.model].filter(Boolean).join(", ");
  // A CV can tell of health or religion. Reading that takes consent, and their own mail is where they give it.
  const below = report ? [about, t.feedback.consent] : [about];
  const mail = `mailto:${ADDRESS}?subject=${encodeURIComponent(`Applire ${state.version}`)}&body=${encodeURIComponent(`\r\n\r\n\r\n${below.join("\r\n\r\n")}`)}`;

  /** First the file, then the mail: opening the mail would break off a download that has only begun. */
  const withReport = async (id: string) => {
    const file = await attempt(() => api.file(`/people/${id}/report`));
    if (!file) return dialog.current?.close(); // what went wrong is said behind this
    const link = document.createElement("a");
    link.href = URL.createObjectURL(file.content);
    link.download = file.name;
    link.click();
    window.setTimeout(() => {
      URL.revokeObjectURL(link.href);
      window.location.href = mail;
    }, 400);
  };

  return (
    <dialog ref={dialog} className="paper-ink" aria-label={t.app.feedback} onClose={onClose}>
      <div className="stack">
        <div className="row between">
          <h2>{t.app.feedback}</h2>
          <button type="button" className="icon-button" aria-label={t.app.close} onClick={() => dialog.current?.close()}>
            <Cross />
          </button>
        </div>
        <p>
          {t.feedback.lead} <strong>{ADDRESS}</strong>
        </p>
        {person && !person.empty && (
          <label className="switch">
            <span>
              {t.feedback.report}
              <span className="soft small" style={{ display: "block" }}>{t.feedback.holds}</span>
            </span>
            <input type="checkbox" checked={report} onChange={(e) => {
                setReport(e.target.checked);
                setCopied(false);
              }} />
          </label>
        )}
        {below.map((text) => (
          <p key={text} className="soft small">
            {text}
          </p>
        ))}
        <div className="row wrap">
          <a
            className="button"
            href={mail}
            onClick={(event) => {
              if (!report || !person) return;
              event.preventDefault();
              void withReport(person.id);
            }}
          >
            {t.feedback.go}
          </a>
          <button type="button" className="button quiet" onClick={() => copy([ADDRESS, ...below].join("\n\n")).then(() => setCopied(true))}>
            {copied ? t.docs.copied : t.docs.copy}
          </button>
        </div>
      </div>
    </dialog>
  );
}
