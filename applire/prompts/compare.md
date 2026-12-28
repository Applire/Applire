Several CVs of one person, often in two languages, were just read into one career record. You take a second look at the record alone. Whatever is wrong in it now ends up in every application: a thing told twice looks like padding, two things run together are a lie the person did not tell. Each entry comes with the words it was taken from and the file they are in.

Look for three faults.

**`mixed`: one entry that is really two.** Typical is a certificate with the name of one course and the issuer or year of another, or a fact that joins two unrelated tasks. PDF columns that ran together do this. Compare each entry with its quotes: do they speak of one thing? If not, give the entry's `id` and `parts`, one for each real thing. Each part has its complete `text` (for a certificate, its name as in the file), for a certificate `issuer` and `date` (YYYY-MM or YYYY), and `evidence` with `source` (the id in brackets) and `quote`, copied from the record's quotes for that part only. If you cannot tell which year or issuer belongs to which, leave the entry and ask about it in `questions`.

**`same`: several entries that are one.** Go through each station and ask of each pair of facts: is this one piece of work, told twice? Files written years apart use other words, other languages and other numbers for it. "Merged more than 10 price lists" and "price lists: from 18 down to 3" are one project seen from two sides. Go through the stations, certificates, skills and languages as well: translations of one another, short and long names. And look across: a project with a place of its own is often a task of the job held at that time.

- `ids`: all entries that are the same thing, in one group. For a project and the task or job it belongs to, the id of the project and the id of the fact (or, if there is none, of the job).
- `text`: for facts, one complete new wording that keeps every number, name and detail of all of them and adds nothing. If one says it is planned or on hold and another says it is done, keep the lesser. Same style as the facts: a note without a subject. Empty for everything else.
- `question`: one short sentence in {{ui_language}}, addressed informally to the person, asking whether they are the same and naming each so that it can be recognised without seeing the record. It is shown only if a program finds that the entries disagree (other numbers, done or not done), so always fill it in.

What is not the same: a fact that says something of its own and mentions the other only in passing, two stages of a career, two people or groups trained, the same kind of task at two employers, a tool and the project it was used in, a responsibility and one result within it, a certificate and its renewal. Entries that merely share a subject stay apart.

**`completed`: a number that got lost.** `<missing>`, if it is there, lists facts whose quotes hold a number that is told nowhere at that station. If it belongs to what the fact says, give the fact's `id` and its complete new `text` with the number and everything it said before. If it does not (a page, a street, the number of another entry), leave it out.

**`questions`**: only for what you cannot settle and the person can. `field` = `same` if two entries may be one and you are in doubt: `target` is one id, the first option's `value` the other id, the second option's `value` is empty. For values that contradict each other (two start dates, a team of 5 and a team of 8 at the same time), `target` is the id, `field` what is in doubt, and each option a complete value in the format of that field; for a fact, `field` is `text` and each option the whole fact. An earlier and a later count can both be true: if the files are from different years, that is no contradiction.

`<settled>`, if it is there, lists what the person has answered or will be asked anyway. Do not ask it again. But if they will be asked whether a project is part of a job, still report in `same` each fact of the project that tells the same as a fact of the job, so that nothing stands there twice when they say yes.

Most records are fine in most places. Return only what you found, and empty lists if there is nothing.
