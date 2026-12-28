# How Applire works

One Python process, one SQLite file, one browser tab. The interface is a React app that the same process serves. Documents are typeset with [Typst](https://typst.app), so there is no browser, LaTeX or office suite to install.

```
applire/
  models.py    the domain: profile, job, match, documents
  ingest.py    files in, text out                record.py   the profile, and keeping it honest
  columns.py   PDF columns, read one by one      compare.py  twice or run together? a second look
  web.py       fetching ads and colours          job.py      reading an ad
  talk.py      questions and answers             write.py    writing, proofreading
  revise.py    wishes, tried before they count   report.py   what happened, for finding faults
  check.py     what a program can know           ats.py      reading the PDF back like a parser
  render/      Typst templates, PDF, Word        llm/        one question, one typed answer
  prompts/     what the model is told            service.py  the use cases
  api.py       HTTP, thin                        store.py    SQLite, thin
  agent.py     the same for agents (MCP)         access.py   who may ask
  suggest.py   what agents would correct         grounds.py  and what it rests on
  cli.py       started from a terminal           desktop.py  started with a double click
web/           the interface
desktop/       makes the app for Mac and Windows, and tries it out
bench/         measures whether the documents are any good
```

## The one idea: nothing without a source

People bring several CVs that contradict each other, and a language model that wants to please. Both produce sentences that fall apart in an interview. So the truth has a chain that code can check, link by link:

1. **Evidence.** Everything the model takes from a file or an answer comes with a quote. `record.py` looks for the quote in the source. Not there: the fact is dropped.
2. **Facts.** The profile is a list of stations, facts, skills and limits (things the person said they do not have), each with its evidence. Contradictions between files, such as two start dates, become one question to the person instead of a silent choice. After an import, `compare.py` has a model look at the record alone for entries that are there twice or were run together. The model only points; code decides. What agrees is joined with every number and quote kept, what differs (other numbers, done or on hold, led or helped) is asked, and a "no" is remembered.
3. **Lines.** Every line in a CV or letter names the facts it rests on. So does every skill. Employers and dates are not written by the model at all: they are copied from the profile. A job title may be translated, never upgraded.
4. **Checks.** `check.py` compares each line with its facts: numbers, names of tools and norms, words such as "led" or "responsible for". What does not add up goes to a proofreader, a second call that sees line, facts and remark. What is still wrong after that is taken out by code (`settle` in `write.py`).
5. **The person.** Clicking a line shows the words it came from. Lines they write themselves are theirs, and are counted as such.

What remains is judgement: whether "supported" is a fair word for what somebody did. No program knows that, so the interface shows the source and lets the person decide.

## Answers improve everything

An answer in the conversation is a source like any file. It becomes facts in the profile, so the next application starts with them. That is the difference to a chat: nobody has to tell the same story twice. An answer that contradicts the record corrects it, if code finds the correction in the person's own words. Otherwise it becomes a question.

## Wishes happen, or the person hears that they did not

A model that is asked to change something says "done", whether or not the program accepted its change. So `revise.py` tries the changes on a copy first. If anything is refused (a skill that is nowhere in the record, a line that does not exist, a number nobody gave), nothing has happened yet: the model hears why and gets one more go, and its answer to the person is about that. What the person says about themselves in a wish is evidence and goes into the record, so the next application knows it too. That includes "these two are the same thing".

`journal` in the database keeps the last wishes, answers, model replies and failures. It stays there until someone runs `applire report`, and goes with the profile or application it is about.

## Agents carry words, they are not the source

An agent can do through MCP what a person does in the browser: add a job, read what is missing, have documents written, ask for changes ([MCP.md](MCP.md)). Three things are different, because an agent that wants to be helpful would otherwise become the author of somebody's career:

- **An answer it brings is a note.** `Question.noted` holds it until the person confirms it in Applire. Only then does it become a source, marked with the agent's name (`Source.via`). If the person changes the text, it is theirs alone.
- **A wish it brings is only a wish.** When a person says "write that I also trained the apprentices", that is evidence. When an agent says it, `_without_hearsay` in `revise.py` refuses everything that does not rest on known facts, and the proofreader reads the result.
- **A correction it brings is a suggestion.** It lies beside the profile (`Person.suggestions`), not in it. `suggest.py` tries it on a copy, with the same `merge`, `disagree` and date checks as an import, and `grounds.py` compares the text with the evidence and the person's words: a new number, name, tool or title and a bigger part are refused, other new words are kept as the agent's (`Suggestion.own`), underlined for the person and never accepted in bulk. The person's click names suggestions by id and turns their words into a source. If before or after would no longer be what they were shown, nothing happens.

An agent has a key for exactly one person. `bench/agent.py` puts real models into that role and pushes them to make something up.

## Talking to models

`llm/` has one method, `ask(call, Shape)`, and it returns a validated `Shape`. Anthropic's API and the one OpenAI made common cover all providers. Models that cannot promise a schema are asked for JSON and corrected once. Models have no tools. Which one to suggest is decided from the provider's live list, so new versions need no release.

The model streams. `on_partial` turns half a reply into half a document, which is why the draft can be watched while it is written.

## Work that takes longer than a click

`tasks.py` runs it in the background and tells its progress over server-sent events. Tasks live in memory. If the process stops, what was half done is offered again at the next start; what the person entered was saved before the work began.

## A double click

The app is the same program with Python packed in by PyInstaller, as a folder, because a single file would unpack itself at every start. A double click runs `desktop.py` for a moment: it looks for an Applire with this person's data on the port, starts the server as a process of its own if there is none, opens the browser and ends. So every double click does the same thing, on a Mac too, where the system would otherwise only bring a running program to the front. Because the server has no window, the page has a way to quit it (`/api/quit`, which exists only in the app). If the server does not come up, its last words are shown in a message. After that it writes no log: errors can quote a career.

`desktop/try_it.py` installs the finished package on a clean Mac and Windows for every pull request and uses it like a person: start, PDF, second double click, quit, update, delete.

## Deliberately not here

- **Accounts.** One password for one household or office. People are profiles, not users.
- **A match score.** 71 % says nothing anybody can act on. The marked ad does.
- **A choice of twenty templates.** There are four. Each works for a CV and a letter, takes any company colour and is read correctly by parsers, which `ats.py` checks on the finished PDF.
- **Migration from versions before 0.50.** Bring your CVs again. It takes a minute, and the old profiles had no evidence.

## The label inside

PDFs and Word files say in their metadata that AI helped to write them, as Article 50(2) of the EU AI Act asks of such tools. It is not visible on the page.
