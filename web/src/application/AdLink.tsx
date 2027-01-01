// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";
import { adLink, type Application, api, siteOf } from "../api";
import { useWords } from "../i18n";
import { useShared } from "../ui";

/** The way back to the page the job was found on. An ad that came as text or a file has none until someone adds it. */
export function AdLink({ app, setApp }: { app: Application; setApp: (app: Application) => void }) {
  const t = useWords();
  const { say, attempt } = useShared();
  const [url, setUrl] = useState<string | null>(null); // null: nobody is typing
  const [busy, setBusy] = useState(false);
  const link = adLink(app.url);
  if (link) {
    return (
      <a className="ad-link" href={link} target="_blank" rel="noreferrer">
        {t.job.openAd}
      </a>
    );
  }
  if (!app.job.title) return null; // the ad comes first
  if (url === null) {
    return (
      <button type="button" className="link ad-link" onClick={() => setUrl("")}>
        {t.job.linkAd}
      </button>
    );
  }
  const keep = (url: string) => attempt(() => api.patch<Application>(`/applications/${app.id}`, { url }));
  const save = async () => {
    if (!url.trim() || busy) return;
    setBusy(true);
    const next = await keep(url);
    setBusy(false);
    if (!next) return; // it stays in the field, so that a typo can be put right
    setApp(next);
    setUrl(null);
    say(siteOf(next.url), { label: t.docs.undo, run: () => void keep("").then((before) => before && setApp(before)) });
  };
  return (
    <form
      className="row"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
      onKeyDown={(e) => e.key === "Escape" && setUrl(null)}
    >
      <input className="input" inputMode="url" autoFocus aria-label={t.job.linkAd} placeholder="https://" value={url} onChange={(e) => setUrl(e.target.value)} />
      <button type="submit" className="button quiet small" disabled={!url.trim() || busy}>
        {t.app.save}
      </button>
    </form>
  );
}
