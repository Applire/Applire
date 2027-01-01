# Contributing

Bug reports, ideas and pull requests are welcome, in German or English. By opening a pull request you agree to the [Contributor License Agreement](CLA.md). Security problems go to the address in [SECURITY.md](SECURITY.md), not into an issue.

One bug or idea per issue. What the next version is about is in the [milestones](https://github.com/Applire/Applire/milestones).

**Something went wrong?** `applire report` in a terminal puts what happened into a zip file: wishes, answers, documents and their earlier versions, without your name, contact details and keys. It still holds your career, so look into it and give it only to people you trust. Never attach it to an issue. Describe there what you did and what you expected.

**Never put a real CV into an issue, a test or a pull request.** Invent a person instead. `bench/cases` has a few.

## Setting up

You need [uv](https://docs.astral.sh/uv/) and Node.js 22.

```bash
uv sync --group dev
```

```bash
cd web && npm ci && npm run build
```

```bash
uv run applire
```

While you work on the interface, `npm run dev` in `web/` serves it with live reload and passes API calls on to a running `applire`.

The app for Mac and Windows, built on the system it is for (the workflow `desktop` does the same and wraps it up):

```bash
uv sync --group desktop && uv run python desktop/licences.py build/licences && uv run pyinstaller --noconfirm desktop/applire.spec
```

## Before you open a pull request

```bash
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest -q
```

```bash
cd web && npm test && npm run build && PYTHON=.venv/bin/python npm run e2e
```

None of these talk to a real model: `tests/conftest.py` has a scripted one. If you change a prompt or the way documents are written, measure it too (see [bench/README.md](bench/README.md)); that costs a little money.

## Before a release

- **An agent that knows only the readme installs Applire**, once for each way it describes. Where it gets stuck, the readme is wrong.
- **An agent that did not build the change uses the app like a stranger** and tries to break it.
- **Data from the last release survives the update.**

## What we are strict about

- **Nothing invented.** A claim on paper cites facts, and a fact cites the words it came from. A change that lets a claim through without both is a bug, however nice the sentence reads. `tests/test_truth.py` has a model that tries.
- **Say less.** Testers told us the old Applire buried them in text and warnings. `web/test/words.test.ts` holds a word budget for the whole interface. If you hit it, cut something.
- **One question at a time.** No scores, no traffic lights, no checklists for people who are already nervous.
- **Two languages, always.** Every text exists in German and English.
- **Versions.** Everything before 1.0.0 is a beta, whatever its number says. 1.0.0 comes when the documents hold up with outside testers, not on a date.
- **Conventional commits** (`feat:`, `fix:`, `docs:` …), and an SPDX header in every source file.
