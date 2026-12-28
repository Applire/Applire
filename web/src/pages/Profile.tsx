// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";
import { Link, useLocation, useSearch } from "wouter";
import { api, type Conflict, type Contact, type Fact, type Person, type Station, type StationKind, upload } from "../api";
import { dayMonth, longDate, period, shortDate } from "../dates";
import { useLocale, useWords } from "../i18n";
import { Confirm, copy, CV_FILES, FilePick, Lost, Menu, useData, useShared } from "../ui";
import { Cross, Dots, Plus, Trash } from "../ui/icons";

const KINDS: StationKind[] = ["work", "project", "education", "volunteer", "other"];

export function ProfilePage({ id }: { id: string }) {
  const t = useWords();
  const { attempt, refresh } = useShared();
  const [, go] = useLocation();
  const fresh = new URLSearchParams(useSearch()).get("new");
  const { data: person, setData, reload, error } = useData<Person>(`/people/${id}`);
  const [deleting, setDeleting] = useState(false);
  const [photo, setPhoto] = useState(0);
  if (!person) return error ? <Lost error={error} reload={reload} /> : null;

  const { profile } = person;
  // The server answers every change with the new record; files and sources stay as they were.
  const change = (work: () => Promise<Person>) =>
    attempt(async () => {
      const next = await work();
      setData({ ...person, ...next });
    });
  const remove = (thing: string) => void change(() => api.delete(`/people/${id}/record/${thing}`));
  const pictured = () => {
    setPhoto(photo + 1);
    void reload();
    void refresh();
  };
  const conflict = profile.conflicts[0];
  const files = Object.values(person.sources).filter((s) => s.kind === "file");

  return (
    <main className="page">
      <div className="profile">
        <aside>
          <section className="stack">
            {person.has_photo && <img className="portrait" src={`/api/people/${id}/photo?${photo}`} alt="" />}
            <ContactCard contact={profile.contact} onSave={(contact) => change(() => api.patch(`/people/${id}/contact`, contact)).then(refresh)} />
            <div className="row">
              <FilePick
                accept=".jpg,.jpeg,.png,.webp"
                className="link"
                onPick={([file]) => attempt(() => api.put(`/people/${id}/photo`, upload([file]))).then(pictured)}
              >
                {person.has_photo ? t.profile.newPhoto : t.profile.photo}
              </FilePick>
              {person.has_photo && (
                <button type="button" className="icon-button" aria-label={`${t.app.remove}: ${t.profile.photo}`} onClick={() => attempt(() => api.delete(`/people/${id}/photo`)).then(pictured)}>
                  <Trash />
                </button>
              )}
            </div>
          </section>
          {conflict && (
            <Clarify
              key={conflict.id}
              conflict={conflict}
              left={profile.conflicts.length - 1}
              sources={person.sources}
              onPick={(value) => change(() => api.post(`/people/${id}/conflicts`, { conflict: conflict.id, value }))}
            />
          )}
          {fresh && !conflict && (
            <section className="stack">
              <h2>{t.profile.imported(...(fresh.split("-").map(Number) as [number, number]))}</h2>
              <div>
                <Link href={`/p/${id}`} className="button big">
                  {t.profile.next}
                </Link>
              </div>
            </section>
          )}
          <section className="stack-s">
            <h3>{t.profile.sources}</h3>
            <ul className="soft" style={{ overflowWrap: "anywhere" }}>
              {files.map((s) => (
                <li key={s.name + s.created}>{s.name}</li>
              ))}
            </ul>
            <div>
              <FilePick
                accept={CV_FILES}
                multiple
                className="button quiet small"
                onPick={(picked) =>
                  attempt(async () => {
                    const { task } = await api.post<{ task: string }>(`/people/${id}/files`, upload(picked, "files"));
                    await refresh();
                    go(`/p/${id}?task=${task}`);
                  })
                }
              >
                {t.profile.more}
              </FilePick>
            </div>
          </section>
          <section className="stack-s">
            <h3>{t.profile.attachments}</h3>
            <p className="soft">{t.profile.attachmentsLead}</p>
            <ul>
              {person.attachments.map((file) => (
                <li key={file.id} className="list-line">
                  <a href={`/api/files/${file.id}`}>{file.name}</a>
                  <button type="button" className="icon-button" aria-label={`${t.app.remove}: ${file.name}`} onClick={() => attempt(() => api.delete(`/files/${file.id}`)).then(reload)}>
                    <Cross />
                  </button>
                </li>
              ))}
            </ul>
            <div>
              <FilePick
                accept=".pdf"
                className="button quiet small"
                onPick={([file]) => attempt(() => api.post(`/people/${id}/attachments`, upload([file]))).then(reload)}
              >
                {t.profile.add}
              </FilePick>
            </div>
          </section>
          <Agents person={person} reload={reload} />
          <section className="row wrap between">
            <a href={`/api/people/${id}/export`}>{t.profile.export}</a>
            <button type="button" className="link" onClick={() => setDeleting(true)}>
              {t.profile.delete}
            </button>
          </section>
        </aside>

        <article className="sheet paper-ink record">
          {KINDS.map((kind) => {
            const stations = profile.stations.filter((s) => s.kind === kind);
            return stations.length ? (
              <section key={kind}>
                <h2>{t.profile.kinds[kind]}</h2>
                {stations.map((station) => (
                  <StationView key={station.id} station={station} person={person} change={change} />
                ))}
              </section>
            ) : null;
          })}
          {profile.general.length > 0 && (
            <section>
              <h2>{t.profile.general}</h2>
              <Facts facts={profile.general} person={person} change={change} />
            </section>
          )}
          <Tags title={t.profile.skills} items={profile.skills.map((s) => [s.id, s.name])} onRemove={remove} />
          <Tags title={t.profile.languages} items={profile.languages.map((s) => [s.id, [s.name, s.level].filter(Boolean).join(", ")])} onRemove={remove} />
          <Tags title={t.profile.certificates} items={profile.certificates.map((c) => [c.id, [c.name, c.issuer, c.date.slice(0, 4)].filter(Boolean).join(", ")])} onRemove={remove} />
          <Tags title={t.profile.limits} lead={t.profile.limitsLead} items={profile.limits.map((l) => [l.id, l.text])} onRemove={remove} />
        </article>
      </div>
      {deleting && (
        <Confirm
          text={t.profile.deleteSure}
          action={t.profile.delete}
          onClose={() => setDeleting(false)}
          onYes={() =>
            attempt(async () => {
              await api.delete(`/people/${id}`);
              await refresh();
              go("/");
            })
          }
        />
      )}
    </main>
  );
}

/** Keys for other programs that work for this person. Each is shown once and can be taken back. */
function Agents({ person, reload }: { person: Person; reload: () => Promise<void> }) {
  const t = useWords();
  const locale = useLocale();
  const { attempt } = useShared();
  const [name, setName] = useState<string | null>(null);
  const [made, setMade] = useState<{ key: string; program: string } | null>(null);
  const [desktop, setDesktop] = useState(false);
  const [copied, setCopied] = useState(false);
  const connect = () =>
    attempt(async () => {
      setMade(await api.post<{ key: string; program: string }>(`/people/${person.id}/agents`, { name }));
      setCopied(false);
      setName(null);
      await reload();
    });
  const { origin } = window.location;
  const applire = desktop
    ? { command: made?.program || "applire", args: ["mcp"], env: { APPLIRE_URL: origin, APPLIRE_KEY: made?.key } }
    : { type: "http", url: `${origin}/mcp`, headers: { Authorization: `Bearer ${made?.key}` } };
  const setup = JSON.stringify({ mcpServers: { applire } }, null, 2);
  const choose = (way: boolean) => {
    setDesktop(way);
    setCopied(false);
  };
  return (
    <section className="stack-s">
      <h3>{t.profile.agents}</h3>
      <p className="soft">{t.profile.agentsLead}</p>
      {person.agents.length > 0 && (
        <ul>
          {person.agents.map((agent) => (
            <li key={agent.id} className="list-line">
              <span>
                {agent.name} {agent.used && <span className="soft">{t.profile.agentUsed(dayMonth(agent.used, locale))}</span>}
              </span>
              <button type="button" className="icon-button" aria-label={`${t.app.remove}: ${agent.name}`} onClick={() => attempt(() => api.delete(`/people/${person.id}/agents/${agent.id}`)).then(() => { setMade(null); return reload(); })}>
                <Cross />
              </button>
            </li>
          ))}
        </ul>
      )}
      {made && (
        <div className="stack-s" role="status">
          <p>{t.profile.agentKey}</p>
          <div className="row">
            <button type="button" className="chip" aria-pressed={!desktop} onClick={() => choose(false)}>
              {t.profile.agentByAddress}
            </button>
            <button type="button" className="chip" aria-pressed={desktop} onClick={() => choose(true)}>
              {t.profile.agentByProgram}
            </button>
          </div>
          {desktop && !made.program && <p className="soft">{t.profile.agentElsewhere}</p>}
          <pre className="code">{setup}</pre>
          <div>
            <button type="button" className="button small" onClick={() => copy(setup).then(() => setCopied(true))}>
              {copied ? t.docs.copied : t.docs.copy}
            </button>
          </div>
        </div>
      )}
      {name === null ? (
        <div>
          <button type="button" className="button quiet small" onClick={() => setName("")}>
            {t.profile.agentAdd}
          </button>
        </div>
      ) : (
        <form
          className="stack-s"
          onSubmit={(event) => {
            event.preventDefault();
            void connect();
          }}
        >
          <label className="field">
            <span>{t.profile.agentName}</span>
            <input className="input" autoFocus maxLength={40} value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <div className="row">
            <button type="submit" className="button small" disabled={!name.trim()}>
              {t.profile.agentAdd}
            </button>
            <button type="button" className="button bare small" onClick={() => setName(null)}>
              {t.app.cancel}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

type Change = (work: () => Promise<Person>) => Promise<unknown>;

const CONTACT = ["name", "email", "phone", "street", "city", "birth_date", "birth_place", "links"] as const;

function ContactCard({ contact, onSave }: { contact: Contact; onSave: (contact: Contact) => Promise<unknown> }) {
  const t = useWords();
  const locale = useLocale();
  const [draft, setDraft] = useState<Contact | null>(null);
  const show = (value: string | string[]) => (Array.isArray(value) ? value.join(", ") : value);

  if (!draft) {
    const { name, birth_date, ...rest } = contact;
    const lines = [rest.street, rest.city, rest.email, rest.phone, show(rest.links), [longDate(birth_date, locale), rest.birth_place].filter(Boolean).join(", ")];
    return (
      <button type="button" className="editable" onClick={() => setDraft(contact)} title={t.profile.edit}>
        <h1 className="calm">{name || t.profile.fields.name}</h1>
        <span>
          {lines.filter(Boolean).map((value) => (
            <span key={value} style={{ display: "block" }}>
              {value}
            </span>
          ))}
        </span>
      </button>
    );
  }
  return (
    <form
      className="stack-s"
      onSubmit={async (event) => {
        event.preventDefault();
        await onSave(draft);
        setDraft(null);
      }}
    >
      {CONTACT.map((name) => (
        <label key={name} className="field">
          <span>{t.profile.fields[name]}</span>
          <input
            className="input"
            value={show(draft[name])}
            onChange={(e) =>
              setDraft({ ...draft, [name]: name === "links" ? e.target.value.split(/,\s*/).filter(Boolean) : e.target.value })
            }
          />
        </label>
      ))}
      <SaveRow onCancel={() => setDraft(null)} />
    </form>
  );
}

function SaveRow({ onCancel }: { onCancel: () => void }) {
  const t = useWords();
  return (
    <div className="row">
      <button type="submit" className="button small">
        {t.app.save}
      </button>
      <button type="button" className="button bare small" onClick={onCancel}>
        {t.app.cancel}
      </button>
    </div>
  );
}

function Clarify({ conflict, left, sources, onPick }: {
  conflict: Conflict;
  left: number;
  sources: Person["sources"];
  onPick: (value: string) => void;
}) {
  const t = useWords();
  const locale = useLocale();
  const isDate = ["start", "end", "date"].includes(conflict.field);
  return (
    <section className="stack">
      <h2>{conflict.question}</h2>
      <div className="choices">
        {conflict.options.map((option) => (
          <button key={option.value} type="button" className="choice paper-ink" onClick={() => onPick(option.value)}>
            {conflict.field === "same" ? (option.value ? t.profile.same : t.profile.different) : isDate ? shortDate(option.value, locale) : option.value}
            <span className="small soft">{sources[option.source]?.name}</span>
          </button>
        ))}
      </div>
      <p className="soft">{t.profile.clarifyLead(left)}</p>
    </section>
  );
}

function StationView({ station, person, change }: { station: Station; person: Person; change: Change }) {
  const t = useWords();
  const locale = useLocale();
  const [editing, setEditing] = useState(false);
  return (
    <article className="station">
      <span className="when">{period(station.start, station.end, locale)}</span>
      <div>
        {editing ? (
          <StationForm
            station={station}
            onSave={(values) => change(() => api.patch(`/people/${person.id}/record`, { id: station.id, values })).then(() => setEditing(false))}
            onCancel={() => setEditing(false)}
          />
        ) : (
          <div className="row between" style={{ alignItems: "start" }}>
            <div>
              <h3>{station.title}</h3>
              <p className="soft">{[station.organisation, station.location].filter(Boolean).join(", ")}</p>
            </div>
            <Menu label={t.app.menu} trigger={<Dots />}>
              <button type="button" onClick={() => setEditing(true)}>
                {t.profile.edit}
              </button>
              <button type="button" className="danger" onClick={() => change(() => api.delete(`/people/${person.id}/record/${station.id}`))}>
                {t.app.remove}
              </button>
            </Menu>
          </div>
        )}
        <Facts facts={station.facts} person={person} change={change} station={station.id} />
      </div>
    </article>
  );
}

const STATION = ["title", "organisation", "location", "start", "end"] as const;

function StationForm({ station, onSave, onCancel }: { station: Station; onSave: (values: Record<string, string>) => void; onCancel: () => void }) {
  const t = useWords();
  const [values, setValues] = useState(() => Object.fromEntries(STATION.map((name) => [name, station[name]])));
  return (
    <form
      className="stack-s"
      onSubmit={(event) => {
        event.preventDefault();
        onSave(values);
      }}
    >
      {STATION.map((name) => (
        <label key={name} className="field">
          <span>{t.profile.fields[name]}</span>
          <input
            className="input"
            placeholder={name === "start" || name === "end" ? t.profile.dates : ""}
            value={values[name]}
            onChange={(e) => setValues({ ...values, [name]: e.target.value })}
          />
        </label>
      ))}
      <SaveRow onCancel={onCancel} />
    </form>
  );
}

function Facts({ facts, person, change, station = "" }: { facts: Fact[]; person: Person; change: Change; station?: string }) {
  const t = useWords();
  const [open, setOpen] = useState("");
  const close = () => setOpen("");
  return (
    <div className="facts">
      {facts.map((fact) =>
        open === fact.id ? (
          <FactEditor
            key={fact.id}
            text={fact.text}
            origin={fact.evidence.map((e) => person.sources[e.source]?.name || t.profile.typed)}
            onSave={(text) =>
              change(() =>
                text
                  ? api.patch(`/people/${person.id}/record`, { id: fact.id, values: { text } })
                  : api.delete(`/people/${person.id}/record/${fact.id}`),
              ).then(close)
            }
            onRemove={() => change(() => api.delete(`/people/${person.id}/record/${fact.id}`)).then(close)}
            onCancel={close}
          />
        ) : (
          <button key={fact.id} type="button" className="fact" onClick={() => setOpen(fact.id)}>
            {fact.text}
          </button>
        ),
      )}
      {open === "new" ? (
        <FactEditor
          text=""
          onSave={(text) => change(() => api.post(`/people/${person.id}/facts`, { station, text })).then(close)}
          onCancel={close}
        />
      ) : (
        <div>
          <button type="button" className="button bare small" style={{ paddingInline: 0 }} onClick={() => setOpen("new")}>
            <span style={{ width: "1rem" }}>
              <Plus />
            </span>
            {t.profile.addFact}
          </button>
        </div>
      )}
    </div>
  );
}

function FactEditor({ text, origin = [], onSave, onCancel, onRemove }: {
  text: string;
  origin?: string[];
  onSave: (text: string) => void;
  onCancel: () => void;
  onRemove?: () => void;
}) {
  const t = useWords();
  const [value, setValue] = useState(text);
  return (
    <form
      className="editor"
      onSubmit={(event) => {
        event.preventDefault();
        onSave(value.trim());
      }}
    >
      <textarea
        className="input"
        autoFocus
        rows={2}
        aria-label={t.profile.factHint}
        placeholder={t.profile.factHint}
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") onCancel();
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            onSave(value.trim());
          }
        }}
      />
      {origin.length > 0 && <span className="origin">{`${t.profile.from} ${[...new Set(origin)].join(", ")}`}</span>}
      <div className="row between">
        <SaveRow onCancel={onCancel} />
        {onRemove && (
          <button type="button" className="icon-button" aria-label={t.app.remove} onClick={onRemove}>
            <Trash />
          </button>
        )}
      </div>
    </form>
  );
}

function Tags({ title, lead, items, onRemove }: { title: string; lead?: string; items: [string, string][]; onRemove: (id: string) => void }) {
  const t = useWords();
  if (!items.length) return null;
  return (
    <section>
      <h2>{title}</h2>
      {lead && (
        <p className="soft small" style={{ marginBottom: "0.7rem" }}>
          {lead}
        </p>
      )}
      <ul className="tags">
        {items.map(([id, text]) => (
          <li key={id} className="tag">
            {text}
            <button type="button" aria-label={`${t.app.remove}: ${text}`} onClick={() => onRemove(id)}>
              ×
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
