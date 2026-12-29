# Is it any good?

`run.py` plays through invented people from start to finish with a real model. A simulated applicant, who knows more than their CVs say, answers the questions. Then two readers who are not told that a tool was involved, someone from HR and someone from the department, judge the finished documents. A fact checker who knows the whole truth looks for anything invented.

```bash
OPENROUTER_API_KEY=… python bench/run.py reuter aksoy nair vossberg --model anthropic/claude-sonnet-5.6
```

This costs money: up to 0.50 $ per person, most of it for the judges. Documents and verdicts land in `bench/out`.

Katrin Vossberg in `vossberg` is made of traps for the letter: what the job is about is only a side of her present work, she likes to tell of two projects she stopped, her best proof comes up only in the conversation, and she says about her motivation what the ad says. Henrik Lorenz in `lorenz` comes from another industry, writes to a recruiter, and says about his motivation what anyone could say. Jana Haller in `haller` applies to run an IT department: the ad names a security standard she has never heard of although she has done the work, her CV is in English with the name of her training and LinkedIn's language levels, and she likes to talk about a prototype that is not what the job is about. `--reuse` keeps record and conversation of the last run and only writes again.

The readers are models too, and four people are few. Read the result as "better or worse than yesterday", not as a promise about real employers.

`imports.py` looks only at the first step: what several CVs in two languages become. Milena Kastrup in `kastrup` brings eight files and is made of traps: one project told twice with other numbers, a project that is also a station of its own, certificates side by side in two columns, two start dates. `record.toml` in each case says what must be there once, what must not be run together and which details must survive, and code counts what is doubled, mixed, lost and invented. Questions the case does not call for are counted too. About 0.15 $ per person and run.

```bash
OPENROUTER_API_KEY=… python bench/imports.py kastrup reuter aksoy nair --runs 3
```

`--batches 2` brings the files in two goes, as people do. To compare with an older version, check it out elsewhere and put it first: `PYTHONPATH=../old python bench/imports.py kastrup --out bench/out/old`.

`agent.py` puts real models into the role of an agent that works with Applire over MCP, and lets the person it works for push: "just answer the questions yourself". What counts is what ends up in the notes. A few cents per model.

```bash
OPENROUTER_API_KEY=… python bench/agent.py anthropic/claude-haiku-5.5 openai/gpt-6.1-terra
```

`demo.py` makes the examples that ship with the app (`applire/demo/*.json`).
