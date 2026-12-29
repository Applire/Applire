# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Several CVs in, one record out: is anything in it twice, run together, lost or invented?

    python bench/imports.py kastrup reuter aksoy nair --runs 3
    python bench/imports.py kastrup --score        # count again what is there, costs nothing

A real model reads the files. What came out is compared with `record.toml` by code, entry by
entry, so two runs can be compared. No second model judges.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
import tomllib
from collections import Counter
from pathlib import Path
from typing import Any

import typst

from applire.check import numbers
from applire.ingest import read
from applire.llm import Usage, connect
from applire.models import Job, Profile, Question, Source
from applire.record import absorb, apply_patch, record_text, resolve
from applire.talk import listen

try:
    from applire import compare
except ImportError:  # an older version, to compare with
    compare = None

HERE = Path(__file__).parent
FONTS = Path(__file__).parent.parent / "applire" / "render" / "fonts"
KEY = os.environ.get("OPENROUTER_API_KEY", "proxy-injected")


def sources(folder: Path) -> list[Source]:
    """The CVs of a case, read the way the app reads them. `.typ` stands for a designed PDF."""
    found = []
    for path in sorted(folder.iterdir()):
        if path.suffix == ".typ":
            pdf = typst.compile(str(path), font_paths=[str(FONTS)])
            found.append((path.with_suffix(".pdf").name, read("cv.pdf", pdf).text))
        elif path.suffix == ".txt" and path.name != "ad.txt":
            found.append((path.name, path.read_text("utf-8")))
    return [Source(id=f"q{n}", person="x", name=a, text=b) for n, (a, b) in enumerate(found, 1)]


# --- Counting ---------------------------------------------------------------------------------------


def entries(profile: Profile) -> dict[str, tuple[str, str]]:
    """Everything in the record as (kind, text), by id."""
    out = {}
    for s in profile.stations:
        head = ", ".join(x for x in (s.title, s.organisation, s.location, s.context) if x)
        out[s.id] = (s.kind, f"{head} | {s.start} | {s.end}")
        out |= {f.id: ("fact", f.text) for f in s.facts}
    out |= {f.id: ("fact", f.text) for f in profile.general}
    out |= {
        c.id: ("certificate", f"{c.name} | {c.issuer} | {c.date}") for c in profile.certificates
    }
    return out


def hits(
    expected: dict[str, Any], known: dict[str, tuple[str, str]], pattern: str = ""
) -> list[str]:
    kind = expected.get("kind", "fact")
    return [
        i
        for i, (k, text) in known.items()
        if (kind == "any" or k == kind) and re.search(pattern or expected["find"], text, re.I)
    ]


def asked(profile: Profile) -> list[set[str]]:
    return [
        {c.target, *(o.value for o in c.options if o.value)}
        | {i for t in getattr(c, "twins", []) for i in (t.gone, t.kept)}
        for c in profile.conflicts
        if c.field == "same"
    ]


def home(profile: Profile, thing: str) -> set[str]:
    """An entry and the place it is in: a question about a project is one about its facts."""
    found = profile.facts().get(thing)
    return {thing, found[1].id} if found and found[1] else {thing}


def within(profile: Profile, thing: str) -> set[str]:
    """An entry, and for a project what is told in it."""
    station = profile.station(thing)
    return (
        {thing, *(f.id for f in station.facts if station.kind == "project")} if station else {thing}
    )


def count(profile: Profile, spec: dict[str, Any], files: list[Source]) -> dict[str, list[str]]:
    known, pairs = entries(profile), asked(profile)
    everything = "\n".join(text for _, text in known.values())
    out: dict[str, list[str]] = {k: [] for k in ("doubled", "mixed", "lost", "invented", "asked")}
    for one in spec.get("one", []):
        found = hits(one, known)
        groups: list[set[str]] = []
        for i in found:  # those joined by an open question count as noticed
            about = home(profile, i)
            linked = [
                g
                for g in groups
                if any(p & g and p & about for p in pairs) or (one.get("place") and g & about)
            ]
            groups = [g for g in groups if g not in linked] + [about.union(*linked)]
        if len(groups) > one.get("upto", 1):
            out["doubled"].append(f"{one['what']}: {[known[i][1] for i in found]}")
        text = "\n".join(known[i][1] for i in found) if found else ""
        if one.get("also"):  # a name that may stand beside the entry, not in it
            text += "\n".join(t for _, t in known.values() if re.search(one["also"], t))
        missing = [k for k in one["keep"] if not re.search(k, text, re.I)]
        # A detail that went to a neighbour is not lost.
        out["lost"] += [
            f"{one['what']}: {k}" for k in missing if not re.search(k, everything, re.I)
        ]
        if missing and not found:
            out["lost"].append(f"{one['what']}: no entry")
    for pair in spec.get("apart", []):
        a, b = pair["both"]
        out["mixed"] += [
            f"{pair['what']}: {text}"
            for _, text in known.values()
            if re.search(a, text, re.I) and re.search(b, text, re.I)
        ]
    given = numbers("\n".join(s.text for s in files))
    years = {float(y) for s in files for y in re.findall(r"(?:19|20)\d\d", s.text)}
    out["invented"] = [
        text
        for kind, text in known.values()
        if kind == "fact" and not numbers(text) <= given | years
    ]
    may = [set(hits(o, known)) for o in spec.get("one", []) if o.get("ask")]
    for c in profile.conflicts:  # only what the case does not call for is a question too many
        sides = [within(profile, c.target)]
        if c.field == "same":
            sides.append(within(profile, c.options[0].value))
        if not any(all(side & m for side in sides) for m in may):
            out["asked"].append(f"{c.field}: {c.question}")
    return out


def answer_all(profile: Profile, spec: dict[str, Any]) -> None:
    """The person says yes where the case says it is one thing, and no elsewhere."""
    while profile.conflicts:
        c = profile.conflicts[0]
        value = c.options[0].value
        if c.field == "same":
            known = entries(profile)
            sides = [within(profile, i) for i in (c.target, value)]
            one = any(all(x & set(hits(o, known)) for x in sides) for o in spec.get("one", []))
            value = value if one else ""
        if not resolve(profile, c.id, value):
            print("  could not settle:", c.question)
            profile.conflicts.remove(c)


# --- Running --------------------------------------------------------------------------------------------


async def run(name: str, number: int, args: argparse.Namespace) -> None:
    folder, out = HERE / "cases" / name, args.out / name
    out.mkdir(parents=True, exist_ok=True)
    files = sources(folder)
    spec = tomllib.loads((folder / "record.toml").read_text("utf-8"))
    spent: list[tuple[str, Usage]] = []
    llm = connect("openrouter", KEY, args.model, on_usage=lambda t, _m, u: spent.append((t, u)))
    began = time.monotonic()
    profile = Profile()
    size = -(-len(files) // args.batches)
    dropped: list[str] = []
    first, sorted_out = {}, []
    for at in range(0, len(files), size):
        new = files[at : at + size]
        dropped += apply_patch(profile, await absorb(llm, profile, new, args.ui), new).dropped
        first = profile.model_dump()
        if compare:
            known = files[: at + size]
            found = await compare.compare(llm, profile, known, args.ui)
            (out / f"{number}.compare.json").write_text(found.model_dump_json(indent=1))
            sorted_out.append(str(compare.sort_out(profile, found, known, args.ui)))
    seconds = time.monotonic() - began
    cost = sum(u.cost or 0 for _, u in spent)
    said = [] if args.no_answers else await answers(llm, profile, spec, args.ui)
    (out / f"{number}.json").write_text(
        json.dumps(
            {
                "first": first,
                "profile": profile.model_dump(),
                "dropped": dropped,
                "sorted": sorted_out,
                "cost": cost,
                "seconds": seconds,
                "tokens": [(t, u.tokens_in, u.tokens_out, u.cost) for t, u in spent],
                "said": said,
            },
            ensure_ascii=False,
            indent=1,
        )
    )


async def answers(llm: Any, profile: Profile, spec: dict[str, Any], ui: str) -> list[list[Any]]:
    """Each is said to the same record, not one after the other."""
    results = []
    for n, item in enumerate(spec.get("said", [])):
        copy = profile.model_copy(deep=True)
        source = Source(
            id=f"a{n}", person="x", kind="answer", name=item["question"], text=item["answer"]
        )
        question = Question(id="a1", text=item["question"])
        heard = await listen(llm, copy, Job(title="Leitung"), question, source, ui)
        apply_patch(copy, heard, [source])
        about = [text for _, text in entries(copy).values() if re.search(item["about"], text, re.I)]
        wrong = [t for t in about if not re.search(item["must"], t, re.I)]
        noticed = len(copy.conflicts) > len(profile.conflicts) or bool(heard.follow_up)
        results.append([item["answer"], wrong, noticed, about])
    return results


def score(name: str, args: argparse.Namespace) -> None:
    folder = HERE / "cases" / name
    files = sources(folder)
    spec = tomllib.loads((folder / "record.toml").read_text("utf-8"))
    for path in sorted((args.out / name).glob("[0-9].json")):
        saved = json.loads(path.read_text())
        profile = Profile.model_validate(saved["profile"])
        path.with_suffix(".txt").write_text(
            record_text(profile)
            + "\n\nQUESTIONS\n"
            + "\n".join(
                f"{c.field} {c.target} {[o.value for o in c.options]}: {c.question}"
                for c in profile.conflicts
            )
        )
        stages = [("read", Profile.model_validate(saved["first"])), ("import", profile)]
        settled = profile.model_copy(deep=True)
        answer_all(settled, spec)
        stages.append(("answered", settled))
        print(
            f"\n[{name} {path.stem}] {saved['cost']:.3f} $, {saved['seconds']:.0f} s, {len(profile.facts())} facts, {len(profile.conflicts)} questions, dropped {saved['dropped']}"
        )
        for stage, record in stages:
            result = count(record, spec, files)
            print(f"  {stage:9}", ", ".join(f"{k} {len(v)}" for k, v in result.items()))
            if stage != "read":
                for k, v in result.items():
                    for line in v:
                        print(f"            {k}: {line}")
        for text, wrong, noticed, _ in saved["said"]:
            state = "put right" if not wrong else "noticed, asked" if noticed else "NOT NOTICED"
            print(f"  said “{text[:50]}…”: {state} {wrong or ''}")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="*", default=["kastrup", "reuter", "aksoy", "nair"])
    parser.add_argument("--model", default="anthropic/claude-sonnet-5.6")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--batches", type=int, default=1, help="bring the files in several goes")
    parser.add_argument("--ui", default="de")
    parser.add_argument("--out", type=Path, default=HERE / "out" / "imports")
    parser.add_argument("--no-answers", action="store_true")
    parser.add_argument("--score", action="store_true", help="only count what is there")
    args = parser.parse_args()
    if not args.score:
        jobs = [(c, n) for c in args.cases for n in range(1, args.runs + 1)]
        results = await asyncio.gather(*(run(c, n, args) for c, n in jobs), return_exceptions=True)
        failed = Counter(
            f"{c}: {type(r).__name__} {r}"
            for (c, _), r in zip(jobs, results, strict=True)
            if isinstance(r, BaseException)
        )
        for problem, times in failed.items():
            print(f"{times} × {problem}", file=sys.stderr)
    for name in args.cases:
        score(name, args)


if __name__ == "__main__":
    asyncio.run(main())
