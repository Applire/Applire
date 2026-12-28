// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from "react";
import type { Shown, Suggestion } from "../api";
import { period } from "../dates";
import { useLocale, useWords } from "../i18n";

/** What agents would like to correct. Before, after and the words it rests on; the person decides. */
export function Suggestions({ suggestions, decide }: {
  suggestions: Suggestion[];
  decide: (choice: { accept?: string[]; decline?: string[] }) => void;
}) {
  const t = useWords();
  const agents = [...new Set(suggestions.map((s) => s.via))].join(", ");
  // Words that are not theirs are agreed to one by one. The server sees to that as well.
  const plain = suggestions.filter((s) => !s.own.length).map((s) => s.id);
  return (
    <section className="stack suggestions" aria-label={t.profile.suggests(agents)}>
      <div className="row wrap between">
        <h2>{t.profile.suggests(agents)}</h2>
        {plain.length > 1 && (
          // By id: what arrives after this page was drawn has not been seen by anyone.
          <button type="button" className="button quiet small" onClick={() => decide({ accept: plain })}>
            {t.profile.all}
          </button>
        )}
      </div>
      <ul className="stack">
        {suggestions.map((s) => (
          <li key={s.id} className="suggestion paper-ink">
            <Heading suggestion={s} />
            <div className="compare">
              <Side title={t.profile.before} entries={s.before} />
              <Side title={t.profile.after} entries={s.after} own={s.own} agent={s.via} />
            </div>
            {s.own.length > 0 && <p className="small soft">{t.profile.own(s.via)}</p>}
            <p className="basis">
              <span>
                <mark>{s.words}</mark> {`${t.profile.typed}, ${t.profile.through(s.via)}`}
              </span>
            </p>
            <div className="row wrap">
              <button type="button" className="button small" onClick={() => decide({ accept: [s.id] })}>
                {t.docs.keep}
              </button>
              <button type="button" className="button quiet small" onClick={() => decide({ decline: [s.id] })}>
                {t.profile.decline}
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Heading({ suggestion: s }: { suggestion: Suggestion }) {
  const t = useWords();
  const what = { reword: t.profile.edit, merge: t.profile.join, remove: t.app.remove, add: t.profile.addFact }[s.change];
  const kind = { fact: "", skill: t.profile.skills, language: t.profile.languages, certificate: t.profile.certificates }[s.kind];
  const where = s.place || (s.change === "add" ? kind || t.profile.general : "");
  return (
    <h3>
      {what}
      {where && <span className="soft">{` · ${where}`}</span>}
    </h3>
  );
}

/** The text with the agent's own words underlined, and named for whoever listens instead of looking. */
function marked(text: string, own: string[], agent: string): ReactNode {
  if (!own.length) return text;
  const words = [...own].sort((a, b) => b.length - a.length).join("|"); // letters only, the server split them
  const one = `(?<![\\p{L}])(?:${words})(?![\\p{L}])`;
  return text.split(new RegExp(`(${one}(?:\\s+${one})*)`, "u")).map((part, i) =>
    i % 2 ? (
      <span key={`${i}-${part}`} className="own">
        {part}
        <span className="sr">{` (${agent})`}</span>
      </span>
    ) : (
      part
    ),
  );
}

function Side({ title, entries, own = [], agent = "" }: { title: string; entries: Shown[]; own?: string[]; agent?: string }) {
  const locale = useLocale();
  if (!entries.length) return null;
  return (
    <div>
      <span className="small soft">{title}</span>
      <ul className="stack-s">
        {entries.map((entry, i) => (
          <li key={`${i}-${entry.text}`}>
            <span>{marked(entry.text, own, agent)}</span>
            {entry.start || entry.end ? <span className="soft">{` ${period(entry.start, entry.end, locale)}`}</span> : null}
            {entry.lines.length > 0 && (
              <ul className="small">
                {entry.lines.map((line, n) => (
                  <li key={`${n}-${line}`}>{line}</li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

