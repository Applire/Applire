// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";
import { useWords } from "../i18n";
import { copy, useShared } from "../ui";
import { Cross } from "../ui/icons";

/** After the first application that was sent, once and never again. Two links, and nobody counts who clicks. */
export function Thanks({ onClose }: { onClose: () => void }) {
  const t = useWords();
  const { attempt } = useShared();
  const [copied, setCopied] = useState(false);
  return (
    <section className="thanks paper-ink">
      <button type="button" className="icon-button" aria-label={t.app.close} onClick={onClose}>
        <Cross />
      </button>
      <h3>{t.thanks.title}</h3>
      <p>{t.thanks.text}</p>
      <div className="stack-s">
        <a className="button small" href="https://github.com/Applire/Applire" target="_blank" rel="noreferrer">
          {t.thanks.star}
        </a>
        <button type="button" className="button quiet small" onClick={() => attempt(() => copy("https://applire.de")).then(() => setCopied(true))}>
          {copied ? t.thanks.copied : t.thanks.tell}
        </button>
      </div>
    </section>
  );
}
