// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";
import { Link, useLocation, useSearch } from "wouter";
import { api, type Conflict, type Contact, type Entry, type Evidence, type Fact, type Person, type Station, type StationKind, upload } from "../api";
import { dayMonth, longDate, period, shortDate } from "../dates";
import { useLocale, useWords, type Words } from "../i18n";
import { Confirm, copy, CV_FILES, FilePick, Lost, Menu, useData, useShared } from "../ui";
import { Cross, Dots, Plus, Trash } from "../ui/icons";
import { Suggestions } from "./Suggestions";

const KINDS: StationKind[] = ["work", "project", "education", "volunteer", "other"];

export function ProfilePage({ id }: { id: string }) {
  const t = useWords();
  const { attempt, refresh, say } = useShared();
  const [, go] = useLocation();
  const query = new URLSearchParams(useSearch());
  const fresh = query.get("new");
  const skipped = query.getAll("skipped");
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
      return true as const; // so that a form only closes when it was saved
    });
  const decide = (choice: object) =>
    void change(async () => {
      const { complete, ...next } = await api.post<Person & { complete: boolean }>(`/people/${id}/suggestions`, choice);
      if (!complete) say(t.docs.missed);
      return next;
    });
  const remove = (thing: string) =>
    change(async () => {
      const next = await api.delete<Person>(`/people/${id}/record/${thing}`);
      say(t.profile.removed, { label: t.docs.undo, run: () => void change(() => api.post(`/people/${id}/restore`)) });
      return next;
    });
  const pictured = () => {
    setPhoto(photo + 1);
    void reload();
    void refresh();
  };
  const conflict = profile.conflicts[0];
  const files = Object.values(person.sources).filter((s) => s.kind === "file");

  return (
    <main className="page">
      {person.suggestions.length > 0 && <Suggestions suggestions={person.suggestions} decide={decide} />}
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
              {skipped.length > 0 && <p>{`${t.importing.skipped} ${skipped.join(", ")}`}</p>}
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
                  <StationView key={station.id} station={station} person={person} change={change} remove={remove} />
                ))}
              </section>
            ) : null;
          })}
          {profile.general.length > 0 && (
            <section>
              <h2>{t.profile.general}</h2>
              <Facts facts={profile.general} person={person} change={change} remove={remove} />
            </section>
          )}
          <Entries title={t.profile.skills} kind="skill" fields={["name"]} items={profile.skills} person={person} change={change} remove={remove} />
          <Entries title={t.profile.languages} kind="language" fields={["name", "level"]} items={profile.languages} person={person} change={change} remove={remove} />
          <Entries title={t.profile.certificates} kind="certificate" fields={["name", "issuer", "date"]} items={profile.certificates} person={person} change={change} remove={remove} />
          {profile.limits.length > 0 && (
            <section>
              <h2>{t.profile.limits}</h2>
              <p className="soft small" style={{ marginBottom: "0.7rem" }}>
                {t.profile.limitsLead}
              </p>
              <ul className="tags">
                {profile.limits.map((limit) => (
                  <Tag key={limit.id} text={limit.text} onRemove={() => void remove(limit.id)} />
                ))}
              </ul>
            </section>
          )}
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

type Change = (work: () => Promise<Person>) => Promise<true | undefined>;
type Remove = (thing: string) => Promise<unknown>;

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

function StationView({ station, person, change, remove }: { station: Station; person: Person; change: Change; remove: Remove }) {
  const t = useWords();
  const locale = useLocale();
  const [editing, setEditing] = useState(false);
  const [joining, setJoining] = useState(false);
  const others = person.profile.stations.filter((s) => s !== station);
  return (
    <article className="station">
      <span className="when">{period(station.start, station.end, locale)}</span>
      <div>
        {editing ? (
          <StationForm
            station={station}
            onSave={(values) => change(() => api.patch(`/people/${person.id}/record`, { id: station.id, values })).then((saved) => saved && setEditing(false))}
            onCancel={() => setEditing(false)}
          />
        ) : (
          <div className="row between" style={{ alignItems: "start" }}>
            <div>
              <h3>{station.title}</h3>
              {station.aliases.length > 0 && <p className="soft small">{station.aliases.join("; ")}</p>}
              <p className="soft">{[station.organisation, station.location].filter(Boolean).join(", ")}</p>
            </div>
            <Menu label={t.app.menu} trigger={<Dots />}>
              <button type="button" onClick={() => setEditing(true)}>
                {t.profile.edit}
              </button>
              {others.length > 0 && (
                <button type="button" onClick={() => setJoining(true)}>
                  {t.profile.join}
                </button>
              )}
              <button type="button" className="danger" onClick={() => void remove(station.id)}>
                {t.app.remove}
              </button>
            </Menu>
          </div>
        )}
        {joining && (
          <Join
            groups={[["", others.map((s) => [s.id, [s.title, s.organisation, period(s.start, s.end, locale)].filter(Boolean).join(", ")])]]}
            onJoin={(kept) => join(person, change, station.id, kept).then(() => setJoining(false))}
            onCancel={() => setJoining(false)}
          />
        )}
        <Facts facts={station.facts} person={person} change={change} remove={remove} station={station.id} />
      </div>
    </article>
  );
}

const STATION = ["title", "aliases", "organisation", "location", "start", "end"] as const;

function StationForm({ station, onSave, onCancel }: { station: Station; onSave: (values: Record<string, string | string[]>) => void; onCancel: () => void }) {
  const t = useWords();
  const locale = useLocale();
  const [values, setValues] = useState(() =>
    Object.fromEntries(STATION.map((name) => [name, name === "aliases" ? station.aliases.join("; ") : name === "start" || name === "end" ? shortDate(station[name], locale) : station[name]])),
  );
  return (
    <form
      className="stack-s"
      onSubmit={(event) => {
        event.preventDefault();
        onSave({ ...values, aliases: values.aliases.split(";").map((x) => x.trim()).filter(Boolean) });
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

function Facts({ facts, person, change, remove, station = "" }: { facts: Fact[]; person: Person; change: Change; remove: Remove; station?: string }) {
  const t = useWords();
  const [open, setOpen] = useState("");
  const close = () => setOpen("");
  const { profile } = person;
  // Its own place first: what is there twice mostly stands close together.
  const all: [string, Fact[]][] = [[t.profile.general, profile.general], ...profile.stations.map((s): [string, Fact[]] => [s.title, s.facts])];
  const places: Group[] = all
    .sort(([, a], [, b]) => Number(b === facts) - Number(a === facts))
    .map(([title, list]) => [title, list.filter((f) => f.id !== open).map((f) => [f.id, f.text])]);
  return (
    <div className="facts">
      {facts.map((fact) =>
        open === fact.id ? (
          <FactEditor
            key={fact.id}
            text={fact.text}
            origin={originOf(fact.evidence, person.sources, t)}
            groups={places}
            onJoin={(kept) => join(person, change, fact.id, kept).then(close)}
            onSave={(text) =>
              (text ? change(() => api.patch(`/people/${person.id}/record`, { id: fact.id, values: { text } })) : remove(fact.id)).then(close)
            }
            onRemove={() => remove(fact.id).then(close)}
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

function FactEditor({ text, origin = [], groups = [], onJoin, onSave, onCancel, onRemove }: {
  text: string;
  origin?: string[];
  groups?: Group[];
  onJoin?: (kept: string) => void;
  onSave: (text: string) => void;
  onCancel: () => void;
  onRemove?: () => void;
}) {
  const t = useWords();
  const [value, setValue] = useState(text);
  const [joining, setJoining] = useState(false);
  if (joining && onJoin) return <Join lead={text} groups={groups} onJoin={onJoin} onCancel={onCancel} />;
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
      {origin.length > 0 && <span className="origin">{`${t.profile.from} ${[...new Set(origin)].join("; ")}`}</span>}
      <div className="row wrap between">
        <SaveRow onCancel={onCancel} />
        {onRemove && <Tools groups={groups} onJoin={() => setJoining(true)} onRemove={onRemove} />}
      </div>
    </form>
  );
}

function Tools({ groups, onJoin, onRemove }: { groups: Group[]; onJoin: () => void; onRemove: () => void }) {
  const t = useWords();
  return (
    <div className="row">
      {groups.some(([, items]) => items.length) && (
        <button type="button" className="button bare small" onClick={onJoin}>
          {t.profile.join}
        </button>
      )}
      <button type="button" className="icon-button" aria-label={t.app.remove} onClick={onRemove}>
        <Trash />
      </button>
    </div>
  );
}

// --- Two that are one ------------------------------------------------------------------------------

/** Entries to choose from, under the name of the place they are in. */
type Group = [string, [string, string][]];

const join = (person: Person, change: Change, gone: string, kept: string) => change(() => api.post(`/people/${person.id}/merge`, { gone, kept }));

function Join({ lead = "", groups, onJoin, onCancel }: { lead?: string; groups: Group[]; onJoin: (kept: string) => void; onCancel: () => void }) {
  const t = useWords();
  const [kept, setKept] = useState("");
  const options = (items: [string, string][]) =>
    items.map(([id, text]) => (
      <option key={id} value={id}>
        {text}
      </option>
    ));
  return (
    <form
      className="editor"
      onSubmit={(event) => {
        event.preventDefault();
        if (kept) onJoin(kept);
      }}
    >
      {lead && <p>{lead}</p>}
      <label className="field">
        <span>{t.profile.joinWith}</span>
        <select className="input" autoFocus required value={kept} onChange={(e) => setKept(e.target.value)}>
          <option value="" />
          {groups.map(([title, items]) =>
            title && items.length ? (
              <optgroup key={title + items[0][0]} label={title}>
                {options(items)}
              </optgroup>
            ) : (
              options(items)
            ),
          )}
        </select>
      </label>
      <div className="row">
        <button type="submit" className="button small" disabled={!kept}>
          {t.profile.join}
        </button>
        <button type="button" className="button bare small" onClick={onCancel}>
          {t.app.cancel}
        </button>
      </div>
    </form>
  );
}

function originOf(evidence: Evidence[], sources: Person["sources"], t: Words): string[] {
  return evidence.map(({ source }) => {
    const { name = "", via = "" } = sources[source] ?? {};
    return [name || t.profile.typed, via && t.profile.through(via)].filter(Boolean).join(", ");
  });
}

// --- Skills, languages, certificates ---------------------------------------------------------------

type Field = "name" | "level" | "issuer" | "date";

function Entries({ title, kind, fields, items, person, change, remove }: {
  title: string;
  kind: string;
  fields: Field[];
  items: Entry[];
  person: Person;
  change: Change;
  remove: Remove;
}) {
  const t = useWords();
  const locale = useLocale();
  const [open, setOpen] = useState("");
  const close = () => setOpen("");
  const read = (item: Entry | undefined, field: Field) => (item as Partial<Record<Field, string>> | undefined)?.[field] ?? "";
  const show = (item: Entry) =>
    fields.map((f) => (f === "date" && read(item, f) ? shortDate(read(item, f), locale) : read(item, f))).filter(Boolean).join(", ");
  const item = items.find((x) => x.id === open);
  return (
    <section>
      <h2>{title}</h2>
      <ul className="tags">
        {items.map((x) => (
          <Tag key={x.id} text={show(x)} onEdit={() => setOpen(x.id)} onRemove={() => void remove(x.id).then(close)} />
        ))}
      </ul>
      {item || open === "new" ? (
        <EntryForm
          key={open}
          fields={fields}
          start={Object.fromEntries(fields.map((f) => [f, f === "date" && read(item, f) ? shortDate(read(item, f), locale) : read(item, f)]))}
          origin={originOf(item?.evidence ?? [], person.sources, t)}
          groups={[["", items.filter((x) => x !== item).map((x) => [x.id, show(x)])]]}
          onSave={(values) =>
            change(() =>
              item ? api.patch(`/people/${person.id}/record`, { id: item.id, values }) : api.post(`/people/${person.id}/entries`, { kind, values }),
            ).then((saved) => saved && close())
          }
          onJoin={item && ((kept) => join(person, change, item.id, kept).then(close))}
          onRemove={item && (() => void remove(item.id).then(close))}
          onCancel={close}
        />
      ) : (
        <button type="button" className="button bare small" style={{ paddingInline: 0 }} aria-label={`${t.profile.addFact}: ${title}`} onClick={() => setOpen("new")}>
          <span style={{ width: "1rem" }}>
            <Plus />
          </span>
          {t.profile.addFact}
        </button>
      )}
    </section>
  );
}

function EntryForm({ fields, start, origin, groups, onSave, onJoin, onRemove, onCancel }: {
  fields: Field[];
  start: Record<string, string>;
  origin: string[];
  groups: Group[];
  onSave: (values: Record<string, string>) => void;
  onJoin?: (kept: string) => void;
  onRemove?: () => void;
  onCancel: () => void;
}) {
  const t = useWords();
  const [values, setValues] = useState(start);
  const [joining, setJoining] = useState(false);
  if (joining && onJoin) return <Join lead={start.name} groups={groups} onJoin={onJoin} onCancel={onCancel} />;
  return (
    <form
      className="editor"
      onSubmit={(event) => {
        event.preventDefault();
        onSave(values);
      }}
      onKeyDown={(e) => e.key === "Escape" && onCancel()}
    >
      {fields.map((name, i) => (
        <label key={name} className="field">
          <span>{name === "name" ? t.profile.fields.title : t.profile.fields[name]}</span>
          <input
            className="input"
            autoFocus={i === 0}
            required={i === 0}
            placeholder={name === "date" ? "04/2021" : ""}
            value={values[name]}
            onChange={(e) => setValues({ ...values, [name]: e.target.value })}
          />
        </label>
      ))}
      {origin.length > 0 && <span className="origin">{`${t.profile.from} ${[...new Set(origin)].join("; ")}`}</span>}
      <div className="row wrap between">
        <SaveRow onCancel={onCancel} />
        {onRemove && <Tools groups={groups} onJoin={() => setJoining(true)} onRemove={onRemove} />}
      </div>
    </form>
  );
}

function Tag({ text, onEdit, onRemove }: { text: string; onEdit?: () => void; onRemove: () => void }) {
  const t = useWords();
  return (
    <li className="tag">
      {onEdit ? (
        <button type="button" className="text" title={t.profile.edit} onClick={onEdit}>
          {text}
        </button>
      ) : (
        text
      )}
      <button type="button" aria-label={`${t.app.remove}: ${text}`} onClick={onRemove}>
        ×
      </button>
    </li>
  );
}
