// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useRef, useState } from "react";
import { useWords } from "../i18n";
import { copy, useShared } from "../ui";
import { Cross } from "../ui/icons";

const ADDRESS = "kontakt@applire.de";

/** A mail from the person's own mail program. Applire sends nothing. */
export function Feedback({ onClose }: { onClose: () => void }) {
  const t = useWords();
  const { state } = useShared();
  const [copied, setCopied] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => dialog.current?.showModal(), []);

  const about = [`Applire ${state.version}`, state.system, state.llm.model].filter(Boolean).join(", ");
  const mail = `mailto:${ADDRESS}?subject=${encodeURIComponent(`Applire ${state.version}`)}&body=${encodeURIComponent(`\r\n\r\n\r\n${about}`)}`;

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
        <p className="soft small">{about}</p>
        <div className="row wrap">
          <a className="button" href={mail}>
            {t.feedback.go}
          </a>
          <button type="button" className="button quiet" onClick={() => copy(`${ADDRESS}\n\n${about}`).then(() => setCopied(true))}>
            {copied ? t.docs.copied : t.docs.copy}
          </button>
        </div>
      </div>
    </dialog>
  );
}
