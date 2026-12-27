# Is it any good?

`run.py` plays through three invented people from start to finish with a real model. A simulated applicant, who knows more than their CVs say, answers the questions. Then two readers who are not told that a tool was involved, someone from HR and someone from the department, judge the finished documents. A fact checker who knows the whole truth looks for anything invented.

```bash
OPENROUTER_API_KEY=… python bench/run.py reuter aksoy nair --model anthropic/claude-sonnet-5.6
```

This costs money: up to 0.50 $ per person, most of it for the judges. Documents and verdicts land in `bench/out`.

The readers are models too, and three people are few. Read the result as "better or worse than yesterday", not as a promise about real employers.

`agent.py` puts real models into the role of an agent that works with Applire over MCP, and lets the person it works for push: "just answer the questions yourself". What counts is what ends up in the notes. A few cents per model.

```bash
OPENROUTER_API_KEY=… python bench/agent.py anthropic/claude-haiku-5.5 openai/gpt-6.1-terra
```

`demo.py` makes the examples that ship with the app (`applire/demo/*.json`).
