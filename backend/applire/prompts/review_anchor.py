# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The final review's anchor call (Sorbet GB-16).

A separate small call, made only for a final verdict that holds blocking issues: it
names, per issue, the words of the delivered document the issue is about. It judges
nothing — code then looks each anchor up in the document (``services/review_anchor``).

Measured before it was split out (GB-16 step 2, 2026-11-29): asked inside the reviewer's
own output schema, the anchor field moved the verdicts — gpt-5.6-luna added blocking
"the document lacks X" points on 4 of 6 held drafts and on 1 of 4 clean ones, every one
naming a term the document contains; Sonnet 5.5 went from 1 to 4 blocking points on one
draft. The reviewer's prompt therefore stays as it was, and the anchor is read here.

G-3 (constructed wrong drafts, the same day): the first wording of ``missing`` lost 2 right
holds on Luna — "French C2 … is not in your profile" and "the summary claims CKA … not in
the profile" were answered ``missing: true``, so the present term failed the check twice.
The rule below separates the document lacking a term from the profile lacking it; replayed
on the same 20 verdicts it did not change Luna's two answers (Sonnet 5.5: no failure either
way). The control is therefore the release rule: only words not in the document release a
point (``services/review_anchor.RELEASING``, fail closed).
"""

ANCHOR_SYSTEM_PROMPT = """\
You read the issues a reviewer raised about a delivered document and name, for each one,
the words of the document it is about. You do not judge whether an issue is right.

For each numbered issue give:
- "anchor": the words the ISSUE says the document contains — the phrase it quotes or
  describes — copied as the issue names them, at most 12 words. When the issue says the
  document LACKS a term (does not show it, does not name it, it is missing): that term,
  exactly as the issue names it.
- "missing": true only when the issue says the DOCUMENT lacks the anchor's term. An issue
  that says the PROFILE lacks something (it is not in the profile, not recorded, not
  backed, unsupported) is about words the document DOES contain: "missing": false, and
  the anchor is those words.

Never replace the issue's words with other words of the document, and never search the
document for a better match: if the issue names words the document does not contain,
give those words.

Respond ONLY with JSON:
{"anchors": [{"n": 1, "anchor": "...", "missing": false}]}
one entry per issue, in the issues' order."""


def render_anchor_prompt(document_text: str, issues: list[str]) -> str:
    """The anchor call's user prompt: the delivered document's text, then the issues."""
    numbered = "\n".join(f"{n}. {t.strip()}" for n, t in enumerate(issues, start=1))
    return f"DELIVERED DOCUMENT:\n{document_text.strip()}\n\nISSUES:\n{numbered}"
