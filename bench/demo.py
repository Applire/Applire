# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Makes the example people can look at before they connect a model.

    python bench/demo.py de en --model anthropic/claude-sonnet-5.6

It takes the same road as a person: files, ad, conversation, documents. So the example always
shows what Applire really does. Everything in it is invented.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from pathlib import Path

from run import HERE, KEY, STRICT, Answer

from applire.config import Config
from applire.llm import Call, connect
from applire.service import Applire
from applire.store import Store
from applire.tasks import Task

STYLES = {
    "de": [("#1f7a4d", "klar"), ("#a4262c", "klar")],
    "en": [("#6b2c8f", "kante"), ("#8a4b14", "klar")],
}


ASKED = {
    "de": {
        "motivation": "Was reizt dich an dieser Stelle? Zwei Sätze.",
        "terms": "Welches Gehalt stellst du dir vor, und wann könntest du anfangen?",
    },
    "en": {
        "motivation": "What draws you to this job? Two sentences.",
        "terms": "What salary do you want, and when could you start?",
    },
}


async def finish(applire: Applire, task_id: str) -> Task:
    task = applire.tasks.get(task_id)
    assert task
    async for _ in task.follow():
        pass
    assert task.state == "done", task.error
    return task


async def make(ui: str, model: str) -> None:
    folder = HERE / "demo" / ui
    data_dir = Path(tempfile.mkdtemp())
    store = Store(data_dir / "demo.db")
    store.set_setting("ui", ui)
    applire = Applire(store, Config(data_dir, provider="openrouter", api_key=KEY, model=model))
    crowd = connect("openrouter", KEY, "openai/gpt-6.1-terra")
    person = store.add_person()
    files = [
        (p.name, p.read_bytes())
        for p in sorted(folder.glob("*.txt"))
        if not p.name.startswith("ad")
    ]
    await finish(applire, applire.import_files(person.id, files).id)
    truth = (folder / "truth.md").read_text()
    if ui == "en":
        truth += "\n\nAnswer in English."
    made: list[str] = []
    for number, (accent, template) in enumerate(STYLES[ui]):
        app = applire.add_application(person.id, (folder / f"ad{number + 1}.txt").read_text())
        await finish(applire, app.task)
        applire.set_style(app.id, {"accent": accent, "palette": [accent], "template": template})
        made.append(app.id)
        if number:
            continue  # the second one is left where the conversation starts
        while question := next(
            (q for q in applire.application(app.id).match.questions if q.state == "open"), None
        ):
            text = question.text or ASKED[ui][question.kind]
            reply = await crowd.ask(Call("answer_sim", truth + STRICT, text, Answer, "low"), Answer)
            print(f"[{ui}] {text}\n  > {reply.text}")
            if task := applire.answer(app.id, question.id, reply.text):
                await finish(applire, task.id)
        await finish(applire, applire.write(app.id).id)
        print(f"[{ui}] {applire.report(app.id)}")
    data = {
        "person": applire.person(person.id).model_dump(exclude={"id", "task"}),
        "sources": [s.model_dump(exclude={"person"}) for s in store.sources(person.id)],
        "applications": [
            applire.application(i).model_dump(exclude={"id", "person", "task"})
            for i in reversed(made)
        ],
    }
    target = HERE.parent / "applire" / "demo" / f"{ui}.json"
    target.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"[{ui}] {target} {target.stat().st_size // 1024} KB")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("languages", nargs="+", choices=["de", "en"])
    parser.add_argument("--model", default="anthropic/claude-sonnet-5.6")
    args = parser.parse_args()
    await asyncio.gather(*(make(ui, args.model) for ui in args.languages))


if __name__ == "__main__":
    asyncio.run(main())
