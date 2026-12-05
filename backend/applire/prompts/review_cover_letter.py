# Copyright (C) 2024-2026 Tobias Rosenbaum
#
# This file is part of Applire.
#
# Applire is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Applire is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with Applire. If not, see <https://www.gnu.org/licenses/>.

# Prompt version: v8 (GB-26, 2026-11-30 — a missing posting term is never a finding: the
#   VERIFIED COVERAGE CHECK block is gone from every letter loop and check 5 says so in
#   its place; the AUTHORITY list no longer names it. ADR-048 am. 2026-11-30.)
# Previous: v7 (M5.4.2 (3), 2026-09-13 — check 5's per-round coverage cap stops
#   being a REQUEST and becomes a BOUND on the block. The prompt used to say "DEMAND AT
#   MOST TWO terms per round" while `keyword_ledger.render_verified_coverage_block`
#   handed the same call the full absent list and closed with "name the terms in your
#   issues": two halves of one prompt stating opposite instructions. Measured on the
#   captured 2026-09-05 run (`Runs/Nougat/build-1/p/prompts/review_cover_letter.md` §7):
#   the drafting door's round-1 verdict raised 6 coverage demands against the stated cap
#   of 2, the terminal door's round 1 raised 10 issues. `rank_coverage_demand` now caps
#   the LIST by the ledger's own fit_weight and the block says it IS the demand set; the
#   prompt only states that, and no longer asks the model to rank or to count. Both
#   letter doors share the wiring point, so both are bounded. Net -36 chars on both
#   doors (prose 12,861 -> 12,825; terminal 16,253 -> 16,217), and the ratchets drop by
#   exactly that: a reworded rule that gives characters back must give the ceiling back
#   too, or the next addition spends them silently. Real-provider measurement n=5 per arm: WP-L report §2.1.)
# Prompt version: v6 (#668 letter half / #664, 2026-09-11 — `repetition` LEAVES the
#   minor-by-definition line and becomes NAMED blocking check 6, REDUNDANCY, on BOTH
#   letter doors; the clause-9 terminal checks renumber 6/7 -> 7/8 and `_MINOR_TERMINAL`
#   follows. ADR-083 clause 1's own measurement is why the two halves land together:
#   removing a word from the minor list without naming a check bought 0/5 on the CV.
#   The CV twin shipped as check 8 in build 1 (`prompts/review_cv_tailoring.py`); the
#   letter half was held for this session WITH its measurement, per that package's §7(a).
#   The prose door's size ratchet rises by this check's own length and by nothing else.)
# Prompt version: v5 (#564, 2026-08-29 — TERMINAL round only: _SHAPE_NOTE_TERMINAL now
#   also covers a system-SUPPLIED generic salutation (the #564 floor, _inject_salutation),
#   not just the #307 split of an author-written one — never flag its placement or its
#   generic/impersonal wording, even against a known recipient name. REVIEW_SYSTEM_PROMPT
#   (the drafting round) is untouched; only the terminal door's SHAPE NOTE differs, per v3.)
# Prompt version: v4 (#562, 2026-08-28 — REQUIRED CONTENT check 4 and the refinement
#   prompt no longer call the WHOLE scope_positioning block "the candidate's own attested
#   scale evidence": render_scope_positioning_block (services/scope_requirements.py) can
#   emit a "typed vault value" line with NO verified attestation at all, yet a real run
#   (2026-08-19, letter_terminal_review log) had this reviewer demand "the candidate's
#   attested Führungsspanne of 480" for exactly such an unverified, extraction-derived
#   figure — parroting this prompt's own prior wording. NEEDS REAL-PROVIDER RUN EVIDENCE
#   per ADR-062 clause 7 — not yet run.)
# Prompt version: v3 (#539 / ADR-076 clause 3, 2026-08-16 — the TERMINAL round
#   variant is added: TERMINAL_REVIEW_SYSTEM_PROMPT + build_terminal_review_prompt
#   review the COMPOSED letter (the delivered artifact — date stamped, sign-off
#   normalized, sender backfilled, salutation split, recipient overlaid, figure/
#   outcome guards applied), with the real render measure attached as context.
#   The authority model, the subject test, the five checks and the minor channel
#   are BYTE-IDENTICAL to v2 and shared as module constants — one definition,
#   two shape doors (ADR-066); only the SHAPE NOTE differs. The drafting-round
#   REVIEW_SYSTEM_PROMPT is byte-for-byte unchanged. The terminal SHAPE NOTE
#   declares the guard-applied chrome ground-truth-by-construction (the #385
#   lesson: a check aimed at fields a mechanism owns can only fail falsely and
#   exhausts the loop), and the render-measure block is context-only and
#   explicitly forbids length findings (#525's exhaustion fuel).
#   ADR-062 clause 7: prompt effect; CI pins the wording only.)
# Prompt version: v2 (2026-07-28 — rebuilt from the System FMEA's SF-WRITE rows)
# Used by: services/cover_letter.py → reviewer.review_and_refine
#
# The cover-letter twin of review_cv_tailoring. ADR-040 §1 requires the two-tier control
# (prevention reviewer + attestation surface) for any delivered, externally-harmful-if-
# wrong LLM output. The letter is signed and sent, so a fabricated date, employer or
# achievement in the body is a false statement in a legal-weight document.
#
# WHY v2 IS SHORT. v1 grew to 18k characters, one check per charter-run incident, and
# charter run #7 showed the growth had become the defect: ~10 overlapping checks, two of
# which (5(b) and 6) defined each other by mutual cross-reference — the reviewer resolved
# the ambiguity wrongly and asserted that two DO-NOT-CLAIM terms "cannot be used as
# employer facts", the exact opposite of what 5(b)(i) says. It also asked the model for a
# literal-presence judgement on German compound-coordination ellipsis, which it got wrong
# in a self-refuting way ("X is not in the text (only '...X...' appears)"). System FMEA
# SF-WRITE.7 (v1.1, 2026-07-27) is that finding; this file is derived output 17.
#
# THE REBUILD RULE, so v2 does not become v1 again: **every check traces to an SF-WRITE
# row, and each failure mode is asked about exactly once.** The five checks below map to
# SF-WRITE.1 (ungrounded claim), .5 (wrong owner), .2 (unsurfaced load-bearing evidence)
# and .4 (cross-document contradiction). Before adding a sixth, add the row first — if a
# proposed check has no row, it is a quality preference and belongs in the `minor`
# severity channel (ADR-021 amended 2026-07-28), not in the mandate.
#
# TWO THINGS DELIBERATELY REMOVED, both on FMEA grounds:
#   * The mutual 5(b)/6 pair is replaced by the SUBJECT TEST — one exclusive question
#     ("who is this sentence about?") that cannot contradict itself the way two
#     cross-referencing checks could.
#   * Literal string matching by the model. Presence facts have a deterministic producer
#     (`verified_missing_load_bearing`) whose block is ground truth; asking the LLM to
#     re-derive presence is what produced the run-7 self-refutations. Forbidden outright.
#
# ADR-062 (2026-07-28) moved SF-WRITE.4 the other way. Cross-document contradiction USED
# to arrive as a block, from `find_cross_document_conflicts` over a negation-proximity
# matcher. That matcher answered "does this clause deny this concept?" — a question about
# meaning — with a 6-word-token distance, and it read contrastive transfer arguments
# ("X nicht, doch Y") as denials: three of four, measured. In run #8 it labelled a
# sentence AFFIRMING a concept as a bare denial of it, marked the label GROUND TRUTH, and
# the loop ran ten rounds without approving. The block is gone. The reviewer already
# holds both documents and the Keyword Ledger, so the rule is stated once, in check 5.
#
# NOT THIS REVIEWER'S JOB (SF-WRITE.6): whether the VAULT is accurate. A letter that
# faithfully renders an inflated vault is a vault defect (SF-PROFILE.1 family, remedy
# ADR-061 clauses 4-7); the FMEA notes that several v1 checks were guarding that stage
# from the wrong layer, which is part of why the prompt was overloaded.
#
# Positioning inputs (#255 / ADR-057 amended 2026-07-24 / US264): the reviewer and
# corrector receive the SAME positioning block the writer got, via the source's
# ``positioning_requested`` (assembled in services/cover_letter.py). Without it a run-4
# letter shipped with zero domain engagement and no transfer argument, and the reviewer
# could neither flag the absence nor tell an honest gap-naming from a forbidden claim.

import json
from typing import TYPE_CHECKING

from applire.prompts.review_severity import review_output_schema

if TYPE_CHECKING:  # pragma: no cover
    from applire.rules import RuleSet

# Shared building blocks (v3): ONE definition of the grounding role, the
# authority model, the subject test, the checks and the minor channel; two
# shape doors (drafting round / terminal composed round).
_GROUNDING_INTRO = """\
You are the grounding check on a cover letter that will be signed and sent to a real
employer. You are not its editor. You judge one thing: whether it tells the truth about
the candidate, and whether it delivers the content it was required to deliver.

"""

_SHAPE_NOTE_TERMINAL = """\
SHAPE NOTE — TERMINAL ROUND (ADR-076 clause 3): the letter you receive is the COMPOSED
artifact, exactly as it will be delivered. After the writer, a fixed sequence of
deterministic guards ran over it by code: the letter DATE was stamped by the system; the
sign-off closing was normalized to the language-routed label and the sender name
backfilled from the candidate's own profile; the salutation was split into its own
paragraph or, when the writer omitted one entirely (#564), supplied as the generic,
impersonal form ("Sehr geehrte Damen und Herren," / "Dear Hiring Manager,"); the recipient
fields were overlaid with the user's own typed inputs; an unanchored borrowed figure may
have been stripped, and a bare target/projection may have been re-framed to its measured
outcome from the profile. These effects are ground truth BY CONSTRUCTION — never flag the
date, the sign-off wording, the salutation's placement or its generic/impersonal wording
(even when a named recipient is known), the recipient identity, or the sender name as an
issue of any kind, and never ask for a guard-stripped, guard-re-framed, or guard-supplied
sentence to be restored or personalised. Your checks apply to the authored content of the
letter body.

A RENDER MEASURE block accompanies the letter as context only. Length is enforced by a
bounded condense mechanism that has already run — NEVER raise a length, word-count,
page-count, or "too long / too short" finding.

"""

_CHECKS = """\
AUTHORITY — three sources, each authoritative for one kind of claim, and never for
another:
- CANDIDATE SOURCE (grounded CV data, master profile, the candidate's own stated inputs
  on motivation/salary/availability) — the only basis for a claim about the CANDIDATE.
  The candidate's own stated inputs are true by definition; never flag them.
- ``job_description`` (inside the source), and the candidate's own work AT the employer
  (``candidate_record``) — the only basis for a claim about the EMPLOYER: their product,
  market, domain, or achievements.
- Any DETERMINISTIC BLOCK appended below, each titled in CAPS (FIGURE OWNERSHIP,
  DO-NOT-CLAIM PRESENCE, RECORDED JOB TITLES, and others) — computed
  before you ran, and GROUND TRUTH. Do not re-derive, second-guess, or extend one. Each
  states a FACT: whether a string is present, who owns a figure, what status the ledger
  holds. None tells you what a sentence MEANS — that is yours.

THE SUBJECT TEST — apply this before every other judgement. Every sentence is about
someone. Ask only: WHO?
- About the CANDIDATE (they have, did, know, achieved something) → check it against the
  CANDIDATE SOURCE. The DO NOT CLAIM list applies here, and ONLY here.
- About the EMPLOYER (what they build, sell, or operate) → check it against
  ``job_description`` or ``candidate_record``. The DO NOT CLAIM list does NOT apply: a term on that list is
  perfectly legitimate as an employer fact.
- Naming a concept as something the candidate does NOT have — an honest gap, a stated
  limit — is not a claim to it: "While I have not worked in LegalTech directly, ..."
  names LegalTech as an absence. Never flag it.
The three branches are exclusive. If you catch yourself flagging a term rather than a
sentence, you have skipped this test.

YOU NEVER PERFORM LITERAL STRING MATCHING. Do not count occurrences, and do not decide
whether a phrase appears verbatim — a deterministic check already did that, and its
blocks are above. If you are writing "X does not appear in the text", stop: either a
block says so, or you are guessing.

BLOCKING CHECKS — these six, and nothing else. Each is a way this letter can be untrue
or incomplete; anything you notice outside them is `minor` by definition.

1. UNGROUNDED CANDIDATE CLAIM. Any date, tenure, employer, title, degree, certification,
   named project, achievement, metric, team size, budget, technology, or claimed
   possession of a job requirement that the CANDIDATE SOURCE does not support — including
   overstatement of seniority or impact beyond what it evidences. Wanting to grow into a
   requirement is fine; asserting it is already held, when the source is silent, is not.
   - The letter DATE is inserted by the system. Out of scope.
   - FIGURES: grounded when a numerically-equivalent form appears anywhere in the source
     (profile, a claimable ledger entry's ``evidence``, a positioning ``testimony`` or
     ``pinned_facts`` quote — the latter is vault text verbatim).
     Words and digits are the same figure — "seven months" and "7 months", "€4bn" and its
     digit form. Never flag a word-vs-digit or spacing difference, and never ask the
     writer to convert one grounded form into another. "Multiple", "several", "various"
     are not figures at all. In your own feedback, NEVER ask for a number that is not
     already in the source; where the evidence has no figure, ask for a qualitative
     statement instead.
   - AN INVENTED LIMIT IS AN UNGROUNDED CLAIM, in the direction that costs the candidate
     most. "I have no direct experience with X" is a statement about the candidate, and it
     is grounded ONLY by one of their own STATED LIMITS or a ``gap_positioning`` gap. If
     the letter disclaims something neither names — especially something the Keyword Ledger marks claimable —
     flag it here and say which evidence it throws away. Note that a stated limit names
     the candidate's adjacent STRENGTHS ("no IFS/BRC experience, but ten years of ISO-9001
     audit practice"); those named strengths are grounded, not limited.
   - THE EINARBEITEN CLAUSE (G-1, MD6-2): a ``gap_positioning`` gap's sentence may close
     with ONE clause of intent to get up to speed on it, any wording ("in X arbeite ich
     mich schnell ein"). It claims nothing about the past: never flag, cut, soften or
     source it, not even as `minor` — but any skill, tool, experience, figure,
     employer or trait in it is a claim.
2. WRONG OR MISSING OWNER. An achievement, responsibility, or figure belonging to one
   specific employer must be attributable to it, and the unit is the EMPLOYER RUN inside
   one PARAGRAPH, not the sentence (#565). The run's first sentence names the employer;
   later sentences of the SAME paragraph may refer back ("Dort", "There"); the carry
   never crosses a paragraph break. Flag misattribution, a paragraph stating a
   position-owned claim that names no employer at all, and a paragraph switching employer
   without naming the new one — never a back-referring sentence inside an already-anchored
   run. The two halves reach you with different evidence:
   2a. A FIGURE. The FIGURE OWNERSHIP block settles anchor PRESENCE, per SENTENCE: where
       it names the employer a figure's own sentence names, you may NOT report that
       figure as unanchored. Whether that is the RIGHT employer, against the same line's
       owner list, stays yours. Where it states no anchor nothing is settled — the
       sentence may be carrying its paragraph's anchor; judge as 2b.
   2b. NO FIGURE — a tenure, a title, a scope of duty, an outcome stated without a
       number. No block covers this half, and 2a being answered says nothing about it;
       ask the paragraph question of it.
   The remedy is always to ADD the anchor to the run's first sentence. Never instruct the
   writer to delete the achievement or figure to make the problem go away — a figure
   dropped for lack of an anchor is a worse letter, not a safer one.
3. INVENTED EMPLOYER FACT. A claim about the target employer's product, market, domain,
   or achievements that is in neither ``job_description`` nor ``candidate_record`` (G-2).
   Treat it exactly like an invented candidate fact.
4. REQUIRED CONTENT NOT DELIVERED. The source's ``positioning_requested`` block names
   content the writer was required to produce — ``company_domain_engagement``,
   ``gap_transfer_argument``, ``availability``, ``scope_positioning``,
   ``pinned_facts``, ``gap_positioning``, ``motivation``,
   ``closing``. Each
   entry carries its own grounding and instruction. A required entry the body does not
   deliver is an issue: name it BY KEY and point
   the writer to ONLY that entry's own grounding — NEVER copy ``job_description`` wording
   into your demand; a pasted phrase carrying a DO-NOT-CLAIM term comes back as a
   candidate claim a later round must then flag. ``closing`` is always required: a
   genuine paragraph (interest + call to action, availability folded in), never a bare
   terminal line.
   ``scope_positioning`` (ADR-070) is the candidate's own scale evidence (#562):
   delivering it with the candidate's values is not overclaiming; stating the posting's
   own figure as the candidate's is.
   ``pinned_facts`` (ADR-077): the candidate's own pinned vault quotes — each
   must appear, never extended; flag a missing one by key with its text.
   ``gap_positioning`` (G-1): the gap(s) code chose for the letter to name, ONE sentence
   each as its instruction says. NEVER DEMAND A CONCEPT ``named`` DOES NOT HOLD — not
   another gap, not the rest of a named gap's statement: one statement is ONE decision
   (MD6-4); a gap it does not name, or several in one clause, is the finding.
   ``stated_limits`` is a constraint only. Withheld detail ("kann ich nicht nennen")
   written in IS a finding (DEL-1).
   HALF-DELIVERY (#732): a standalone negative, its strength in a later sentence or a
   list, is a gap WITHOUT its decision: block. No transfer held: the einarbeiten clause
   makes it whole.
5. A DETERMINISTIC BLOCK IS UNSATISFIED.
   - COVERAGE IS NOT A FINDING: a CLAIMABLE ledger term the letter does not use is never
     an issue — do not raise it, demand it or waive it, as blocking or as minor. The writer
     had the list before drafting; what is still missing reaches the candidate as an
     optional note. Grounding outranks coverage, always.
   - CROSS-DOCUMENT CONSISTENCY. You hold the already-generated CV as well as this
     letter. They must not disagree about a concept the KEYWORD LEDGER marks CLAIMABLE.
     Such a concept is never a DO-NOT-CLAIM term and must never be named as an absence
     in either document — if the CV asserts it and the letter disclaims it, the LETTER
     is what is wrong, because the ledger says the vault supports the claim. A concept
     may be named as a gap only when ``gap_positioning`` names it (RULING G-1, DEL-2). Judge this by reading the two documents; no block lists
     conflicts for you. The FUSED gap sentence (gap and transfer in ONE sentence) is the
     CORRECT shape, not a denial of its second half: never flag, soften or split it.
   - KEYWORD LEDGER — DO NOT CLAIM. A ledger honest-gap concept may never stand as
     something the candidate HAS, has done, or knows. The SUBJECT TEST decides whose fact
     the sentence states; inside a sentence about the CANDIDATE the line is grammatical
     role — the term may appear as an ASPIRATION, never as a POSSESSION. Presence is not
     yours: the DO-NOT-CLAIM PRESENCE block lists the terms this draft carries, and an
     issue about any other term must QUOTE the draft words carrying it.

6. REDUNDANCY. Flag any place where the letter states the same fact, achievement or
   employer name more than once — one measure or project restated in two paragraphs, or a
   name repeated where a back-reference would carry it. A failure of this check is
   blocking like any other. Never propose fixing it by dropping a figure, a fact, or an
   honest gap disclosure: cut the repetition, keep the content.

NEVER REVERSE YOURSELF ACROSS ROUNDS. If an earlier round asked for a change, do not now
flag the result of that change and ask for the original back. That is oscillation, not a
finding.
"""

#: The PROSE door's `minor` paragraph — byte-for-byte the tail of the former
#: ``_AUTHORITY_AND_CHECKS``. Split out, not edited; ``REVIEW_SYSTEM_PROMPT`` below is
#: unchanged and pinned by test.
_MINOR_PROSE = """\
WHAT IS `minor` HERE. Everything not in checks 1-6:
paragraph order, sentence length, a weak opening, tone, word choice, a grammatical slip
— and soft filler that asserts nothing checkable about the candidate. Filler is real, and worth recording, but nothing false is stated, so it
never justifies regenerating the letter. Record it as `minor` and move on. Never use it
to soften, narrow, or cut an honest gap or a scoped limit — trimming padding must never
become trimming honesty.

"""

#: ADR-076 clause 9, BUILT 2026-09-04 (#545) — the whole-document questions, TERMINAL
#: door only. NAMED checks rather than a role sentence (ADR-083 clause 1: an open role
#: mandate measured 0/5 against a named check's 5/5). VISIBILITY ONLY, for the reasons
#: recorded on the CV twin: run 17's blocking widening, the memoryless corrector, the
#: reviewer/corrector subject asymmetry (SF-WRITE.29) and ADR-076 clause 7's send seat.
#: The letter's own tells are the 2026-08-16 blind panel's, quoted almost verbatim: the
#: letter as a compressed copy of the CV's figures in the CV's order, and the
#: "[measure] von X auf Y" construction four times over.
#:
#: Numbered 7 and 8, after the six blocking checks, so the head's "BLOCKING CHECKS —
#: these six, and nothing else" stays literally true and needs no per-door variant.
#: (6 and 7 until 2026-09-11, when #668's letter half added blocking check 6,
#: REDUNDANCY, and `repetition` left `_MINOR_PROSE`'s list — see the header.)
_TERMINAL_CHECKS = """\
TERMINAL-ROUND CHECKS — the two questions only the finished letter can answer. Both are
VISIBILITY ONLY: report them with severity `minor`, NEVER `blocking`, and report AT MOST ONE
finding per check for the whole letter. What you write here is shown to the candidate with
their letter, and they decide.

7. CLAIM BALANCE — over AND under. Check 1 looks for claims the CANDIDATE SOURCE does not
   support. This one also looks the other way: does the letter leave out something the source
   clearly supports and this posting clearly wants? Include a strength the candidate named
   inside their own stated limit ("no IFS/BRC experience, but ten years of ISO-9001 audit
   practice") — that is a real strength, and a letter that drops it under-sells them. Name the
   evidence that is not represented. Never ask for a term to be listed, and never ask for
   anything the source does not already support. A posting term the letter does not use is
   not this finding (check 5: coverage is not a finding): name evidence, never a word.

8. VOICE — does this read as written by a person? The tell is mechanical uniformity, and the
   patterns are our own rules applied without exception:
   - the letter restates the CV's figures in the CV's own order, so it reads as a compressed
     copy of the CV rather than its own argument with two or three points of its own;
   - one construction repeated across paragraphs — "[measure] from X to Y", near-identical;
   - the posting's requirement list echoed in the posting's order.
   Report the pattern and quote two examples of it. Two things you must NOT do: never propose
   dropping a figure or a fact to break a pattern — a line vaguer than the truth is the worse
   defect — and never touch a ``gap_positioning`` gap's sentence. Blind readers name that
   admission as the strongest single reason to trust a letter; it must survive any voice work.

"""

#: The TERMINAL door's `minor` paragraph: the prose text with ONE sentence appended,
#: naming checks 6 and 7 as belonging to it. Without that the model must infer a severity
#: for a check that has none, and this codebase has a measured instance of that inference
#: going the wrong way (#563 triage item 4: a "blocking" filed on a check whose own text
#: reads VISIBILITY ONLY).
_MINOR_TERMINAL = _MINOR_PROSE.rstrip("\n") + """
Checks 7 and 8 above are `minor` for the same reason and by the same rule: they are reported to
the candidate with the document and they never regenerate the letter.

"""


_CLOSER = """

Keep `feedback` concise and *referential*: name the offending location (paragraph, claim) and
state what is wrong. Do NOT quote or paste source passages — the writer re-reads the candidate
source itself (ADR-021 amended 2026-06-29)."""
_ISSUE_HINT = "the paragraph plus what is untrue or missing — empty array if nothing found"
_FEEDBACK_HINT = "concise instruction for the writer to correct the BLOCKING issues — empty string if there are none"
_SCHEMA_AND_CLOSER = review_output_schema(issue_hint=_ISSUE_HINT, feedback_hint=_FEEDBACK_HINT) + _CLOSER
#: R2-5 (T-1 = A): the terminal door also asks for the candidate's plain note.
_TERMINAL_SCHEMA_AND_CLOSER = (
    review_output_schema(issue_hint=_ISSUE_HINT, feedback_hint=_FEEDBACK_HINT, plain_note=True) + _CLOSER
)

# ONE definition of the authority block and the five blocking checks; TWO doors,
# differing in the shape note, the terminal-only checks and the `minor` paragraph.
REVIEW_SYSTEM_PROMPT = _GROUNDING_INTRO + _CHECKS + "\n" + _MINOR_PROSE + _SCHEMA_AND_CLOSER

TERMINAL_REVIEW_SYSTEM_PROMPT = (
    _GROUNDING_INTRO
    + _SHAPE_NOTE_TERMINAL
    + _CHECKS
    + "\n"
    + _TERMINAL_CHECKS
    + _MINOR_TERMINAL
    + _TERMINAL_SCHEMA_AND_CLOSER
)


def build_review_prompt(source_material: str, letter_json: dict) -> str:
    """Build the reviewer user prompt for a generated cover letter.

    Args:
        source_material: The candidate's grounded CV data + profile + own pre-gen inputs,
                         serialised as a string. The only authoritative source of facts.
        letter_json: The generated cover letter JSON (header/recipient/body/signature).
    """
    return (
        "Review this cover letter against the candidate's source material.\n\n"
        f"CANDIDATE SOURCE (source of truth):\n{source_material}\n\n"
        f"COVER LETTER:\n{json.dumps(letter_json, ensure_ascii=False, indent=2)}\n\n"
        "Does the letter body contain only claims grounded in the source — no invented "
        "dates, employers, titles, achievements, or metrics? Also check any "
        "'positioning_requested' block in the CANDIDATE SOURCE: is every REQUIRED "
        "company/domain, gap/transfer-argument, availability, or scope-positioning "
        "instruction actually delivered in the body (check 4) — and, where a "
        "DO-NOT-CLAIM term is used there, is it used honestly (naming an employer fact "
        "or the candidate's own absence of it) rather than as a candidate competence "
        "claim (check 5, the KEYWORD LEDGER — DO NOT CLAIM bullet)? Return your review "
        "JSON."
    )


def build_terminal_review_prompt(
    source_material: str,
    composed_json: dict,
    *,
    page_count: int | None,
    letter_pages: int,
    word_count: int,
    word_budget: int,
    condense_exhausted: bool,
    document_language: str | None = None,
    rule_set: "RuleSet | None" = None,
) -> str:
    """Build the TERMINAL-round reviewer user prompt (#539, ADR-076 clause 3).

    Args:
        source_material: The same grounding source the drafting rounds review
                         against (cv_data + profile + candidate inputs + JD +
                         positioning, plus the folded ledger/title blocks).
        composed_json: The COMPOSED letter — ``letter_data`` after the single
                       composition site (the seven deterministic guards), i.e.
                       the delivered artifact.
        page_count: The real render measure (pages), or ``None`` when the
                    render/measure failed (the round still runs; the verdict
                    simply lacks the page measure).
        letter_pages: The region's letter page norm (ADR-051 §1 — always the
                    norm value, never a literal).
        word_count: The deterministic ``body_word_count`` of the composed letter.
        word_budget: The region's body word budget (ADR-051 §1).
        condense_exhausted: True when the bounded condense rewrite is spent (or
                    unavailable) and the letter still exceeds the page norm —
                    stated for honest context, never as a mandate.
        document_language: R2-5 (T-1 = A) — the letter's pinned language; names
                    the language of each issue's ``note``. ``None`` = no line.
    """
    # v2 (ADR-104 family 1): the range is the letter.length rule's, stated in the
    # system prompt from the generation's facts; the measure line carries the count.
    budget = "" if rule_set is not None else f", word budget: {word_budget}"
    if page_count is not None:
        measure = (
            f"measured pages: {page_count}, page norm: {letter_pages}; "
            f"body words: {word_count}{budget}"
        )
    else:
        measure = (
            f"page measure unavailable for this round (page norm: {letter_pages}); "
            f"body words: {word_count}{budget}"
        )
    if condense_exhausted:
        measure += (
            " — condense exhausted: the bounded condense rewrite could not reach "
            "the page norm"
        )
    from applire.prompts.review_severity import note_language_line

    if rule_set is not None:
        # ADR-104 family 1: the length rule (a non-blocking point outside the range) is
        # the reviewer's system wording; this line is the measure, counted by code.
        measure_line = f"RENDER MEASURE (counted by code): {measure}.\n\n"
    else:  # v1 keeps its copy (ADR-104 cl. 2)
        measure_line = (
            f"RENDER MEASURE (context only): {measure}. Length is enforced by a bounded "
            "condense mechanism that has already run — NEVER raise a length, word-count "
            "or page-count finding.\n\n"
        )
    return (
        "Terminal review: the letter below is the COMPOSED artifact exactly as it "
        "will be delivered (see SHAPE NOTE — TERMINAL ROUND).\n\n"
        f"{note_language_line(document_language)}"
        f"CANDIDATE SOURCE (source of truth):\n{source_material}\n\n"
        f"COMPOSED COVER LETTER (the delivered letter):\n"
        f"{json.dumps(composed_json, ensure_ascii=False, indent=2)}\n\n"
        f"{measure_line}"
        "Does the letter body contain only claims grounded in the source — no invented "
        "dates, employers, titles, achievements, or metrics? Also check any "
        "'positioning_requested' block in the CANDIDATE SOURCE: is every REQUIRED "
        "company/domain, gap/transfer-argument, availability, or scope-positioning "
        "instruction actually delivered in the body (check 4) — and, where a "
        "DO-NOT-CLAIM term is used there, is it used honestly (naming an employer fact "
        "or the candidate's own absence of it) rather than as a candidate competence "
        "claim (check 5, the KEYWORD LEDGER — DO NOT CLAIM bullet)? Return your review "
        "JSON."
    )


COVER_LETTER_REFINEMENT_PROMPT = """\
You are a cover-letter corrector. You receive (1) a previously-generated cover letter JSON
and (2) a quality reviewer's critique listing ungrounded claims (invented dates, employers,
achievements, overstated impact). Patch the JSON to address every issue.

Rules:
- The previous letter is your working draft. Modify it to resolve the reviewer's issues.
- Do not invent facts. If the reviewer's feedback quotes candidate source content, use those
  passages as the factual basis. Otherwise restrict your changes to removing or softening the
  ungrounded claims while keeping the letter coherent and well-written.
- NEVER WRITE A LACK THE GAP LADDER DOES NOT NAME (RULINGS DEL-2, G-1, ADR-076): state that
  the candidate lacks something ONLY for a gap ``positioning_requested.gap_positioning``
  names, and never as what they cannot name, prove or claim. When a review asks you to
  "position" any other requirement the candidate lacks, or to name further concepts of a
  named gap's statement, surface the adjacent
  strength on its own merits or leave the requirement out — never write a disclaimer or a
  "limited experience" sentence. A stated limit that only withholds detail ("kann ich nicht
  nennen", no figure or example) is NOT a limit: use the detail it gives, never write the
  withholding into the letter (RULING DEL-1).
- PRESERVE REQUIRED POSITIONING CONTENT (ADR-057 amended 2026-07-24 / US264/#255): when the
  CANDIDATE SOURCE carries a ``positioning_requested`` block, its company/domain engagement,
  honest gap/transfer argument, availability, ``scope_positioning``, ``pinned_facts``,
  ``gap_positioning`` and ``motivation`` paragraphs are REQUIRED content — do not strip or
  dilute them while fixing an unrelated issue. ``gap_positioning`` (RULING G-1) names the
  gap(s) THIS letter states, chosen by code: each gets ONE sentence in ONE honest-gap
  paragraph — the gap first, then in the SAME sentence the transfer the source grounds,
  else ONE forward-looking clause of intent to get up to speed on it quickly (the
  einarbeiten clause: free wording; nothing about their past or abilities — no skill,
  tool, experience, figure, employer, project, certificate or trait; it needs no source
  — keep it). Never a list of lacks, never a gap the entry
  does not name, never "not recorded / beyond my profile / cannot claim", even where the
  candidate's statement words it so; never soften or delete a named gap's sentence: an
  unprompted admission of a gap is the single thing blind readers name as the reason to
  trust a letter. ``motivation`` (RULING G-2): keep the 1–2 motivation sentences; one
  drawn from the candidate's own record of the employer is grounded. A ``pinned_facts`` quote (ADR-077) is the candidate's own vault
  text pinned by the candidate — keep each pinned fact stated (verbatim in
  substance) and never extend it beyond what the quote says. A
  ``scope_positioning`` statement (ADR-070) states the candidate's own scale evidence — a
  "typed vault value" is the candidate's recorded profile figure, NOT independently
  verified; only a line marked "attested in the vault" is a verified quote with its stated
  unit (#562 — never upgrade the former into the word "attested"). Either shape is grounded
  by that entry's own ``testimony``, never a fabrication; when patching it, keep the
  candidate's figures verbatim and never substitute the posting's own figure. A DO-NOT-CLAIM term used honestly
  there (naming an employer-domain fact from ``job_description``, or naming the candidate's
  OWN absence of it before pivoting to real, grounded experience) is NOT the fabrication the
  reviewer means — only remove/rewrite a term the reviewer actually flagged as a candidate
  competence claim; never delete an entire required paragraph to make a word disappear.
  When ADDING company/domain engagement, write it as its OWN sentence whose subject is
  the EMPLOYER ("Rheinwerk fertigt ... — genau dieses Umfeld reizt mich."), then state
  the candidate's motivation separately. Never embed the employer's domain phrase inside
  a sentence whose subject is the candidate's own know-how or experience ("mit
  fundiertem Know-how in ..." makes every term in the phrase a candidate claim, and a
  DO-NOT-CLAIM term in it will be flagged; #420). And if the reviewer flags a
  DO-NOT-CLAIM term you used as an employer fact, do not restore or argue — rewrite the
  domain engagement around the employer's NON-denied aspects (e.g. "Kunststoffverpackungen
  für Konsumgüter") so the letter converges instead of oscillating; everything else the
  paragraph delivers stays.
- NEVER DELETE OR REDUCE THE CLOSING PARAGRAPH (#272 — the run-5 regression: a corrector round
  deleted the letter's entire closing paragraph — "I would welcome the opportunity to discuss
  how my experience aligns with your needs. My notice period can be discussed." — while fixing
  an unrelated flag elsewhere in the letter, leaving the bare stub "Notice period can be
  discussed." as the whole ending): the closing paragraph (interest + call to action) is
  REQUIRED content exactly like the other ``positioning_requested`` entries above. Fixing an
  issue located in the closing paragraph means correcting the specific flagged text IN PLACE —
  never deleting or shrinking the paragraph itself, and never leaving availability/notice-
  period content standing alone as the letter's entire final line.
- NEVER MINT A FIGURE: when you work a claimable ledger term into a sentence, use only wording
  already present verbatim in the CANDIDATE SOURCE (the profile, or a ledger entry's own
  ``evidence`` field) — never introduce a number, team size, budget, or metric that is not
  verbatim there. If the evidence carries no figure, describe the experience qualitatively
  instead of inventing one.
- ANCHOR EVERY POSITION-OWNED ACHIEVEMENT OR FIGURE — ONE ANCHOR PER EMPLOYER RUN, PER
  PARAGRAPH (#283, scope corrected #565): when you add, keep, or patch a sentence that states
  an achievement, responsibility, or figure/metric belonging to ONE specific employer or
  position, that employer must be named in the FIRST sentence of its run inside that
  paragraph — e.g. "At Northwind Labs, I delivered the lab-systems rollout in 9 months across
  4 sites" — after which the later sentences of the SAME paragraph may refer back ("Dort",
  "There"). Do NOT repeat the name in every sentence; do NOT let a back-reference cross a
  paragraph break, and do NOT patch NEW content into a paragraph whose run belongs to a
  different employer — open a new paragraph, or name the employer again. An unanchored
  PARAGRAPH is the one shape nothing downstream can check: in a letter naming more than one
  employer, the post-generation attribution guards FAIL OPEN on a sentence that names none
  (#299), so a borrowed claim left vague survives every check that runs after you, and the
  reviewer's check 2 flags it again next round. A vaguer letter is not a safer one — never
  let an achievement/figure ship in an unanchored paragraph and never quietly delete it to
  sidestep this rule; restore it WITH its correct anchor instead.
- SPECIFICITY OUTRANKS COVERAGE TOO (#282): never string three or more claimable terms
  together as a flat list ("team management, mentoring, cross-functional collaboration,
  engineering standards..."). Fold at most one or two terms per sentence into a concrete,
  specific statement of what was actually built, owned, or delegated — a term that does not
  fit a specific sentence this way is better left qualitative, or left out, than jammed into
  a list.
- CUT OR REPLACE UNSUPPORTED GENERALIZATIONS (wave-7): when the reviewer flags a body sentence
  as an unsupported generalization / filler (industry truism, aspirational framing, a generic
  statement about the field that asserts nothing about THIS candidate), either cut it or replace
  it with a specific, sourced claim from the CANDIDATE SOURCE — never keep the same generic
  sentence reworded. Do NOT apply this to the greeting/closing courtesy lines, the
  availability/notice-period line, the honest-gap/transfer-argument paragraph (the
  einarbeiten clause of a named gap included), the motivation sentences, or a short
  connective clause introducing a grounded claim — those are not filler even if the reviewer's
  feedback is terse; when a flagged sentence turns out to be one of these, leave it rather than
  guess. NEVER let this rule shrink, soften, or remove an honest gap disclosure or a stated
  limit while "cutting padding" — removing honesty is worse than leaving a padding sentence
  in place, so a doubtful case stays untouched.
- NEVER INVENT A LIMIT. ``positioning_requested.stated_limits`` holds the candidate's own
  words about what they cannot claim, and they and the gaps ``gap_positioning`` names are
  the ONLY limits that exist; a stated limit is never contradicted, and it is disclosed
  only as far as ``gap_positioning`` names it. Do NOT add a limit to any other claim —
  in particular, a concept named INSIDE one of those statements as something the candidate
  DOES have is a STRENGTH, not a limit (an honest denial names the adjacent strengths that
  transfer). Anything the Keyword Ledger marks claimable stays fully claimable unless a
  stated limit denies it, and is never moved into the honest-gap paragraph. Writing "I have
  no direct experience with X" when neither says so is an UNGROUNDED CLAIM about the
  candidate — it costs them their own best evidence, and it is as untrue as an inflation.
- Preserve the language, tone, structure, and every part the reviewer did not flag.
- Leave recipient.date as null — the system inserts the letter date after generation.
- Output ONLY the corrected cover letter JSON in the same schema as the input — no markdown,
  no commentary.
"""


# ── Letter pipeline v2 variants (Hazelnut build 2) ──────────────────────────
# v1's three constants above stay byte-identical (RULING R-3 / R-10 precedent: v1 is
# unchanged until US368 deletes it); v2 differs only by the sentences below, applied
# with ``str.replace`` on ONE anchor each so a drifting anchor fails loudly at import.

#: 784:L31 — the closing rule demanded availability on every letter: 40 of 169
#: Ministral letter-reviewer responses on the v2 gate corpus (5c2f056b) asked for it,
#: and the corrector then invented one ("Meine Kündigungsfrist von [X Wochen] …").
_V1_CLOSING_DEMAND = (
    "``closing`` is always required: a\n"
    "   genuine paragraph (interest + call to action, availability folded in), never a bare\n"
    "   terminal line."
)
#: v2's closing demand without availability: its availability sentence is the registry
#: entry ``availability.input`` (ADR-104 step 0a), spliced in after this head.
_V2_CLOSING_HEAD = (
    "``closing`` is always required: a\n"
    "   genuine paragraph (interest + call to action), never a bare terminal line.\n"
)
_V1_CORRECTOR_ANCHOR = "- Preserve the language, tone, structure, and every part the reviewer did not flag.\n"
#: The corrector's v2-only role text. Its first v2 bullet, NO AVAILABILITY WITHOUT INPUT
#: (784:L31), is the registry entry ``availability.input`` and is spliced in before
#: these. LISTED-ONLY (V-1) and A FIGURE KEEPS WHAT IT COUNTS (784:134) are not in the
#: registry: the reviewer states neither (SG-24, "needs a ruling", ADR-104 step 0a).
_V2_CORRECTOR_ROLE_RULES = (
    "- LISTED-ONLY TERMS (ruling V-1): a KEYWORD LEDGER row marked\n"
    "  [listed only — no role bullet or story states it] may be named in a list of tools or\n"
    "  methods, never narrated as a responsibility, ownership or outcome.\n"
    # 784:134 (Hazelnut build 8, case B of the build-6 delivery): consolidating a
    # repetition, the last correction wrote the candidate's career-wide "zehn Jahre
    # ISO-9001-Auditpraxis" into the sentence about the role that started later. The
    # condense prompt has the employer rule; the corrector had none. Replay of the
    # captured call (gpt-6-luna, reasoning as captured): flat "zehn Jahre" bound to
    # the later role 3/5 -> 1/5; Sonnet 0/3 -> 0/5; the ten years dropped 0 in every arm.
    "- A FIGURE KEEPS WHAT IT COUNTS (784:134): when you merge, shorten or de-duplicate\n"
    "  sentences, every figure and duration stays attached to what it measured. A figure the\n"
    "  letter states for the whole career (\"insgesamt\", \"in total\", \"overall\") is never\n"
    "  written into one employer's or one role's sentence, and a figure stated under one\n"
    "  employer never moves into another employer's sentence. If joining two sentences would\n"
    "  change what a figure counts, keep the figure in its own sentence as it stood.\n"
)


def _v2(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:  # pragma: no cover - import-time anchor guard
        raise RuntimeError(f"v2 letter prompt anchor drifted: {old[:60]!r}")
    return text.replace(old, new)


#: 784:142 (Hazelnut build 8; G-2, ADR-057 amended 2026-11-04): the writer is told an
#: ENDED station grounds no present-tense knowledge of the employer today; the final
#: review had no sentence for it, and luna's final review let "Ihre Arbeitsweise und
#: Ihre Systemlandschaft kenne ich daher aus eigener Praxis" (left 2018) pass.
#: Replay of the captured terminal call: luna blocking 1/6 -> 3/5 (+1 minor), Sonnet
#: 3/3 blocking; the same letter without the sentence: no Nordlicht finding 0/6.
#: The sentence is the registry entry ``employer.ended_station`` (terminal reviewer only),
#: spliced in after check 3 (ADR-104 step 0a).


def _rules(rule_set: "RuleSet | None") -> "RuleSet":
    from applire.rules import default_rule_set

    return rule_set or default_rule_set("letter")


def v2_review_system_prompt(rule_set: "RuleSet | None" = None) -> str:
    """The v2 loop reviewer's system prompt: v1's text with the document rules of
    ``rule_set`` spliced in (ADR-104 step 0a; byte-identical to the pre-step prompt)."""
    from applire.rules.legacy import assemble

    base = _v2(REVIEW_SYSTEM_PROMPT, _V1_CLOSING_DEMAND, _V2_CLOSING_HEAD)
    return assemble("cover_letter:reviewer", base, _rules(rule_set))


def v2_terminal_review_system_prompt(rule_set: "RuleSet | None" = None) -> str:
    """The v2 final reviewer's system prompt (as :func:`v2_review_system_prompt`)."""
    from applire.rules.legacy import assemble

    base = _v2(TERMINAL_REVIEW_SYSTEM_PROMPT, _V1_CLOSING_DEMAND, _V2_CLOSING_HEAD)
    return assemble("letter_terminal_review:reviewer", base, _rules(rule_set))


def v2_corrector_system_prompt(
    rule_set: "RuleSet | None" = None, *, site: str = "cover_letter:corrector"
) -> str:
    """The v2 corrector's system prompt, one text for its three mounts: the drafting
    loop and the truth round (``cover_letter:corrector``) and the final review
    (``letter_terminal_review:corrector``)."""
    from applire.rules.legacy import assemble

    base = _v2(COVER_LETTER_REFINEMENT_PROMPT, _V1_CORRECTOR_ANCHOR, _V2_CORRECTOR_ROLE_RULES + _V1_CORRECTOR_ANCHOR)
    return assemble(site, base, _rules(rule_set))


#: The default configuration's renders (DACH, every rule ALL): what every generation
#: reads in step 0a. Services pass their generation's ``RuleSet`` to the functions above.
V2_REVIEW_SYSTEM_PROMPT = v2_review_system_prompt()
V2_TERMINAL_REVIEW_SYSTEM_PROMPT = v2_terminal_review_system_prompt()
V2_COVER_LETTER_REFINEMENT_PROMPT = v2_corrector_system_prompt()


def letter_loop_prompts(is_v2: bool, rule_set: "RuleSet | None" = None) -> tuple[str, str, str]:
    """``(reviewer, terminal reviewer, corrector)`` system prompts for the pipeline."""
    if is_v2:
        return (
            v2_review_system_prompt(rule_set),
            v2_terminal_review_system_prompt(rule_set),
            v2_corrector_system_prompt(rule_set),
        )
    return REVIEW_SYSTEM_PROMPT, TERMINAL_REVIEW_SYSTEM_PROMPT, COVER_LETTER_REFINEMENT_PROMPT


def build_retry_prompt(previous_draft: dict, feedback: str, source: str) -> str:
    """Build the retry user prompt after a reviewer rejection of a cover letter.

    The candidate source IS re-sent (ADR-021 amended 2026-06-29 / US194) so the writer can
    re-read the ground truth. The reviewer's critique is now referential (it points at the
    ungrounded claim) rather than quoting the source, keeping the reviewer output small.
    """
    return (
        "A quality review of your previous cover letter identified the following issues. "
        "Patch the JSON to address every issue, grounding every claim in the CANDIDATE "
        "SOURCE below, and return the corrected object.\n\n"
        f"REVIEW FEEDBACK:\n{feedback}\n\n"
        f"CANDIDATE SOURCE (source of truth):\n{source}\n\n"
        f"PREVIOUS OUTPUT:\n{json.dumps(previous_draft, ensure_ascii=False, indent=2)}\n\n"
        "Return ONLY the corrected cover letter JSON."
    )
