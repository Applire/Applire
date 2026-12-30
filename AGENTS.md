# For coding agents

Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) first, then [CONTRIBUTING.md](CONTRIBUTING.md) for commands and for what we are strict about. Beyond that:

- `tests/conftest.py` has the scripted model `Script`. Tests never call a real one.
- `bench/` calls real models and costs money. Ask before you run it.
- `applire/agent.py` is the MCP door. Whatever it brings about a person is a note until they confirm it. Do not add a way around that.
- Prompts are in `applire/prompts/*.md`. `{{placeholders}}` must match the call exactly, or it fails. Prefer explaining why over adding rules, and check with the bench that a change helps.
- New texts go into `web/src/i18n/de.ts` and `en.ts`. German addresses people with "du".
- Colours, type and components are in `web/src/styles.css`: royal blue ground, white only for paper, yellow only for "there is evidence" and the one main action. Do not introduce warning colours.
- `web/dist` does not exist: the interface is built into `applire/static`, which is not committed.
- Before a text people read is merged, an agent that did not write it reads it as a critic: stock phrases, unclear words, claims nobody can keep. That goes for the interface, the readmes and release texts.
- Work on one issue at a time. Its pull request says `Closes #…`. What else you notice becomes an issue of its own, not part of the change.
- Before a release, go through the list in CONTRIBUTING.md.
- Never commit a real person's CV, and never log one.
