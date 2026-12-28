// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";
import { Link } from "wouter";
import type { PersonCard } from "../api";
import { useWords } from "../i18n";
import { useShared } from "../ui";

export function Face({ person }: { person: PersonCard }) {
  const initials = person.name
    .split(/\s+/)
    .map((w) => w[0])
    .filter((_, i, all) => i === 0 || i === all.length - 1)
    .join("");
  const [broken, setBroken] = useState(false);
  return person.has_photo && !broken ? (
    <img className="face" src={`/api/people/${person.id}/photo`} alt="" onError={() => setBroken(true)} />
  ) : (
    <span className="face">{initials || "?"}</span>
  );
}

/** Where to go from anywhere: the profile, somebody else, the settings. */
export function People({ person }: { person?: PersonCard }) {
  const t = useWords();
  const { state, quit, feedback } = useShared();
  return (
    <>
      {person && !person.empty && <Link href={`/p/${person.id}/profile`}>{t.app.profile}</Link>}
      {state.people
        .filter((p) => p.id !== person?.id && !p.empty)
        .map((p) => (
          <Link key={p.id} href={`/p/${p.id}`}>
            <Face person={p} />
            {p.name || t.app.profile}
          </Link>
        ))}
      {state.people.length > 0 && <Link href="/new">{t.app.newPerson}</Link>}
      <hr />
      <Link href="/settings">{t.app.settings}</Link>
      <button type="button" onClick={() => feedback(person)}>
        {t.app.feedback}
      </button>
      {state.app && (
        <button type="button" onClick={quit}>
          {t.app.quit}
        </button>
      )}
    </>
  );
}
