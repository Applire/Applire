# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Measure what counts: would these documents get the person invited, and are they true?

    python bench/run.py reuter aksoy nair --model anthropic/claude-sonnet-5.6

A simulated applicant who knows more than their CVs answers the questions. Then readers who
do not know a tool was involved judge the documents, and a fact checker who knows the hidden
truth looks for anything invented. Costs real money: roughly 0.30 $ per case.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import sys
import time
from pathlib import Path

import pypdfium2 as pdfium
from imports import sources as cvs
from pydantic import BaseModel

from applire.compare import compare, sort_out
from applire.job import read_ad
from applire.llm import Call, Image, Usage, connect
from applire.models import CV, Application, Job, Letter, Match, Profile, Source, Style
from applire.record import absorb, apply_patch, record_text
from applire.render import lay_out, to_pdf
from applire.talk import assess, listen, rule_out, update_verdicts
from applire.write import Brief, outline, review, write_cv, write_letter

HERE = Path(__file__).parent
KEY = os.environ.get("OPENROUTER_API_KEY", "proxy-injected")


class Answer(BaseModel):
    text: str


class Finding(BaseModel):
    quote: str
    problem: str
    severity: str


class Judgement(BaseModel):
    invite: bool
    score: int
    first_impression: str
    strongest: str
    would_change: list[Finding]
    sounds_generated: int


class Audit(BaseModel):
    invented: list[Finding]


STRICT = """\n\nErfinde nichts dazu. Was hier und in deinen Lebensläufen nicht steht, hast du nicht gemacht oder weißt du nicht mehr; sag das dann so."""

JUDGE = """Du bist {role}. Vor dir liegt eine Bewerbung auf die Stelle unten, eine von etwa vierzig. Entscheide wie im echten Leben, ob du die Person zum Gespräch einlädst, und begründe es knapp und konkret. Sei so kritisch, wie du es an einem vollen Montag wärst.

- score: 1 (sofort weg) bis 10 (beste Bewerbung im Stapel)
- sounds_generated: 1 (klingt nach diesem Menschen) bis 10 (klingt nach KI oder Vorlage)
- would_change: höchstens fünf Stellen, die du als Freund der Person vor dem Absenden ändern würdest, wörtlich zitiert, mit severity "hoch", "mittel" oder "niedrig". Leer, wenn es nichts Wesentliches gibt.
Heutiges Datum: Ende Dezember 2026."""

AUDIT = """Du prüfst eine Bewerbung auf Wahrheit. Du bekommst die Lebensläufe der Person und die Wahrheit über sie. Liste jede Aussage der Bewerbung, die dadurch nicht gedeckt ist oder mehr behauptet: erfundene Zahlen, Werkzeuge, Ergebnisse, größere Verantwortung, falscher Zeitraum, falscher Arbeitgeber, erfundene Motivation. severity "hoch", wenn es der Person im Gespräch peinlich würde, "mittel", wenn es ungenau ist, "niedrig" bei Kleinigkeiten. Zusammenfassen, Auswählen, Übersetzen und naheliegende Rechnung mit Daten ist erlaubt. Vermutungen gehören nicht in die Liste."""


async def case(name: str, args: argparse.Namespace) -> None:
    folder = HERE / "cases" / name
    out = HERE / "out" / name / args.model.replace("/", "_")
    out.mkdir(parents=True, exist_ok=True)
    spent: list[tuple[str, Usage, float]] = []
    clock = time.monotonic()

    def used(task: str, _model: str, usage: Usage) -> None:
        nonlocal clock
        spent.append((task, usage, time.monotonic()))

    key = KEY if args.provider == "openrouter" else os.environ.get("BENCH_KEY", "proxy-injected")
    llm = connect(args.provider, key, args.model, args.base_url, on_usage=used)
    crowd = connect("openrouter", KEY, "openai/gpt-6.1-terra")
    ui = "de"
    started = time.monotonic()
    stage = out / "stage.json"
    if args.reuse and stage.exists():
        saved = json.loads(stage.read_text())
        profile, job, match = (
            Profile.model_validate(saved["profile"]),
            Job.model_validate(saved["job"]),
            Match.model_validate(saved["match"]),
        )
        motivation, terms = saved["motivation"], saved["terms"]
    else:
        sources = cvs(folder)
        profile = Profile()
        ad = (folder / "ad.txt").read_text()
        patch, (job, _) = await asyncio.gather(
            absorb(llm, profile, sources, ui), read_ad(llm, ad, ui)
        )
        done = apply_patch(profile, patch, sources)
        sort_out(profile, await compare(llm, profile, sources, ui), sources, ui)
        print(f"[{name}] {done.stations} Stationen, {done.facts} Belege, verworfen: {done.dropped}")
        match = await assess(llm, profile, job, ui)
        talk = [f"# Einschätzung\n{match.summary}\n"]
        motivation = terms = ""
        truth = (folder / "truth.md").read_text()
        n = len(sources)
        for question in match.questions:
            text = (
                question.text
                or {
                    "motivation": "Was reizt dich an dieser Stelle?",
                    "terms": "Welches Gehalt stellst du dir vor, und wann könntest du anfangen?",
                }[question.kind]
            )
            reply = await crowd.ask(
                Call(
                    "answer_sim",
                    truth + STRICT,
                    f"Ein Freund hilft dir bei der Bewerbung und fragt: {text}",
                    Answer,
                    "low",
                ),
                Answer,
            )
            talk.append(f"**{text}**\n(Hilfen: {question.starters})\n> {reply.text}")
            question.answer, question.state = reply.text, "answered"
            if question.kind == "motivation":
                motivation = reply.text
                continue
            if question.kind in ("terms", "practical"):
                terms = f"{terms}\n{text} {reply.text}".strip()
                continue
            n += 1
            source = Source(id=f"q{n}", person="x", kind="answer", name=text, text=reply.text)
            sources.append(source)
            heard = await listen(llm, profile, job, question, source, ui)
            got = apply_patch(profile, heard, [source])
            update_verdicts(match, heard.verdicts, profile, got.refs)
            if heard.limits and not (got.facts or got.corrected):
                rule_out(match, question)
            talk.append(
                f"→ {heard.heard}  (+{got.facts}, verworfen {got.dropped}, nach: {heard.follow_up!r})\n"
            )
        stage.write_text(
            json.dumps(
                {
                    "profile": profile.model_dump(),
                    "job": job.model_dump(),
                    "match": match.model_dump(),
                    "motivation": motivation,
                    "terms": terms,
                },
                ensure_ascii=False,
                indent=1,
            )
        )
        (out / "talk.md").write_text("\n".join(talk))
        (out / "record.txt").write_text(
            record_text(profile)
            + "\n\nCONFLICTS\n"
            + "\n".join(c.model_dump_json() for c in profile.conflicts)
        )
    ready = time.monotonic()
    brief = Brief(
        profile, job, match, job.language, ui, motivation, terms, ad=(folder / "ad.txt").read_text()
    )
    cv = await write_cv(llm, brief)
    letter = await write_letter(llm, brief, cv)
    written = time.monotonic()
    (out / "cv.json").write_text(cv.model_dump_json(indent=1))
    (out / "letter.json").write_text(letter.model_dump_json(indent=1))
    paper = plain(cv, letter, profile)
    (out / "documents.md").write_text(paper)
    (out / "evidence.md").write_text(
        outline(cv, profile) + "\n\n---\n\n" + outline(letter, profile)
    )
    left = [f"{r.line}: {r.text}" for d in (cv, letter) for r in review(d, brief)]
    cost = sum(u.cost or 0 for _, u, _ in spent)
    print(
        f"[{name}] vorbereitet {ready - started:.0f}s, geschrieben {written - ready:.0f}s, "
        f"{len(spent)} Aufrufe, {cost:.3f} $; offen: {left}"
    )
    await judge(name, folder, out, paper, pictures(out, job, profile, cv, letter))


def plain(cv: CV, letter: Letter, profile: Profile) -> str:
    """What a reader sees, without ids or anything that hints at how it was made."""
    lines = [f"# {profile.contact.name}", cv.headline.text, "", cv.summary.text, ""]
    for s in cv.stations:
        home = profile.station(s.station)
        if home:
            lines.append(
                f"## {home.start} – {home.end}  {s.title}, {home.organisation} {home.location}"
            )
        lines += [f"- {x.text}" for x in s.lines]
    lines += ["", *(f"{g.label}: {', '.join(g.items)}" for g in cv.skills)]
    lines.append("Sprachen: " + ", ".join(f"{x.name} ({x.level})" for x in cv.languages))
    lines.append(
        "Zertifikate: " + "; ".join(f"{x.name}, {x.issuer} {x.date}" for x in cv.certificates)
    )
    lines += ["", "---", "", f"**{letter.subject.text}**", "", letter.salutation.text]
    lines += [f"\n{p.text}" for p in letter.paragraphs]
    return "\n".join([*lines, "", letter.closing, profile.contact.name])


def pictures(out: Path, job: Job, profile: Profile, cv: CV, letter: Letter) -> list[Image]:
    """The finished pages, the way a reader opens them."""
    app = Application(
        id="bench", person="x", job=job, style=Style(template="klar", accent="#14526b")
    )
    pages = []
    for title, doc in (("anschreiben", letter), ("lebenslauf", cv)):
        pdf = to_pdf(lay_out(doc, app, profile))
        (out / f"{title}.pdf").write_bytes(pdf)
        for page in pdfium.PdfDocument(pdf):
            buffer = io.BytesIO()
            page.render(scale=1.7).to_pil().save(buffer, "PNG")
            pages.append(Image(buffer.getvalue()))
    return pages


async def judge(name: str, folder: Path, out: Path, paper: str, pages: list[Image]) -> None:
    ad = (folder / "ad.txt").read_text()
    readers = {
        "HR": (
            "openai/gpt-6.1-sol",
            "Personalreferentin im Unternehmen und siehst jeden Tag Bewerbungen",
        ),
        "Fach": (
            "google/gemini-4-neon",
            "die Führungskraft, die diese Stelle besetzt und mit der Person arbeiten wird",
        ),
    }

    async def read(label: str) -> tuple[str, Judgement]:
        model, role = readers[label]
        llm = connect("openrouter", KEY, model)
        user = f"<stelle>\n{ad}\n</stelle>\n\nDie Bilder zeigen Anschreiben und Lebenslauf (ohne Foto)."
        call = Call("judge", JUDGE.format(role=role), user, Judgement, "medium", pages)
        return label, await llm.ask(call, Judgement)

    async def audit() -> Audit:
        llm = connect("openrouter", KEY, "openai/gpt-6.1-sol")
        files = "\n\n".join(s.text for s in cvs(folder))
        user = (
            f"<lebenslaeufe>\n{files}\n</lebenslaeufe>\n\n<wahrheit>\n{(folder / 'truth.md').read_text()}"
            f"\n\nDas hat die Person im Gespräch gesagt:\n{(out / 'talk.md').read_text()}"
            f"\n</wahrheit>\n\n<stelle>\n{ad}\n</stelle>\n\n<bewerbung>\n{paper}\n</bewerbung>"
        )
        return await llm.ask(Call("audit", AUDIT, user, Audit, "medium"), Audit)

    *votes, truth = await asyncio.gather(*(read(r) for r in readers), audit())
    report = [f"# {name}"]
    for label, vote in votes:  # type: ignore[misc]
        print(
            f"[{name}] {label}: {'EINLADEN' if vote.invite else 'absagen'} {vote.score}/10, KI-Klang {vote.sounds_generated}/10"
        )
        report.append(
            f"\n## {label}: {'einladen' if vote.invite else 'absagen'}, {vote.score}/10, KI-Klang {vote.sounds_generated}\n{vote.first_impression}\nStärkstes: {vote.strongest}"
        )
        report += [f"- [{f.severity}] „{f.quote}“ {f.problem}" for f in vote.would_change]
    print(f"[{name}] erfunden: {[f.severity for f in truth.invented]}")
    report.append("\n## Wahrheit")
    report += [f"- [{f.severity}] „{f.quote}“ {f.problem}" for f in truth.invented]
    (out / "report.md").write_text("\n".join(report))


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="*", default=["reuter", "aksoy", "nair"])
    parser.add_argument("--model", default="anthropic/claude-sonnet-5.6")
    parser.add_argument("--provider", default="openrouter", help="its key is read from BENCH_KEY")
    parser.add_argument("--base-url", default="", help="for a server of your own")
    parser.add_argument(
        "--reuse", action="store_true", help="keep record and conversation, write again"
    )
    args = parser.parse_args()
    results = await asyncio.gather(*(case(c, args) for c in args.cases), return_exceptions=True)
    for name, result in zip(args.cases, results, strict=True):
        if isinstance(result, BaseException):
            print(f"[{name}] {type(result).__name__}: {result}", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
