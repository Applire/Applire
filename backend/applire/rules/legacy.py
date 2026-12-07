# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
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


"""Step 0a's anchor table (ADR-104 cl. 7): where each rule's legacy part stands in
today's prompts, so the assembled prompts stay byte-identical while the sentences come
from the registry.

A :class:`Span` names a rule's part at a location (``registry.py`` holds the text) and
how to find its place in the BASE text the v2 prompt is assembled from: the v1
constant (v1 keeps its copies, cl. 2 ``pipelines``) or a role-text template. ``start``
/ ``end`` are the part's first and last words in the assembled prompt; ``base_start``
/ ``base_end`` where they differ in the base (a v2 wording that replaced a v1 one).
``mode`` ``after`` / ``before`` inserts a v2-only part next to a base anchor.

This table is the ONE module allowed to carry fragments of rule sentences besides the
registry and the v1 constants (the manifest of the drift lint, cl. 5(b)). Step 0b
retires a family's rows when its parts move into the ``system_block``.
"""

from __future__ import annotations

from dataclasses import dataclass

from applire.rules.compile import RuleSet, default_rule_set
from applire.rules.model import is_system_slot, parse_location
from applire.rules.render import Splice, render_for_site, splice

# Locations (sites before '#' share one text; see model.parse_location).
W = "cover_letter:writer|letter_condense:writer"
R = "cover_letter:reviewer|letter_terminal_review:reviewer"
T = "letter_terminal_review:reviewer"
C = "cover_letter:corrector|letter_terminal_review:corrector"
E = "review_delivery:edit"
#: The passage editors (``prompts/review_rewrite``): one text for the CV and the letter
#: (ADR-066), assembled from the letter's default configuration like the delivery edit.
EDITORS = "review_rewrite:editor|review_rewrite:letter_editor"
J = "statement_check:letter|statement_check:cv"
#: The class call (family P): ``#s.profile`` is the sentence the with-profile prompt adds.
P = "terminal_point_class:classifier"
CW = "cv:writer"
CR = "cv_tailoring:reviewer|cv_terminal_review:reviewer"
#: Both CV correctors (drafting and terminal) share one system text (bundle C-A).
CC = "cv_tailoring:corrector|cv_terminal_review:corrector"
#: The segmented CV writer (``prompts/cv_segmented``, ADR-047 §1): outline, one call per
#: work entry, summary, skills, projects — taken on a small output cap and as the
#: single call's fallback. Its shared truth/language rules (``_CORE_RULES``) stand in all
#: five system prompts (MD-RR31: moved byte-identical; unifying them with the single-call
#: writer's wording is a separate, measured step).
SEG = ("cv_segmented:outline|cv_segmented:work|cv_segmented:summary|cv_segmented:skills"
       "|cv_segmented:projects")
#: The CV corrector's output bullet: the registry's corrector bullets go ahead of it.
_CV_OUTPUT = "- Output ONLY the corrected prose JSON"

#: The corrector's v2 role text keeps A FIGURE KEEPS WHAT IT COUNTS (figure family, L-D);
#: the registry's corrector bullets are inserted ahead of it.
_FIGURE_COUNTS = "- A FIGURE KEEPS WHAT IT COUNTS (784:134)"


@dataclass(frozen=True)
class Span:
    rule: str
    audience: str
    location: str
    start: str
    end: str
    base_start: str | None = None
    base_end: str | None = None
    mode: str = "replace"

    @property
    def key(self) -> str:
        _sites, slot = parse_location(self.location)
        return f"{self.rule}#{slot}" if slot else self.rule

    def splice_op(self) -> Splice:
        return Splice(self.key, self.base_start or self.start, self.base_end or self.end, self.mode)


#: In assembly order per site. A row whose ``mode`` inserts next to an anchor that a
#: later row replaces comes first, so a reworded part (step 0b) never hides it.
_SK_ANCHOR = "A skill with no basis in the profile is omitted, however loudly the JD asks for it."
_SCOPE_END = "A term the KEYWORD LEDGER lists as CLAIMABLE is\nnever a forbidden claim.\n"

SPANS: tuple[Span, ...] = (
    # ── letter writer (base: v1 SYSTEM_PROMPT rules + v2's role-text inserts) ──
    Span("ledger.do_not_claim", "author", W + "#s.ledger",
         "The DO-NOT-CLAIM entries are honest", "has or knows.\n"),
    Span("ledger.do_not_claim", "author", W,
         "- CLAIM FRAMING (the why-me", "is honesty, not a claim.\n"),
    Span("anchor.run", "author", W,
         "- POSITION ANCHORING — ONE ANCHOR PER EMPLOYER RUN", "mechanical, not careful.\n"),
    Span("titles.names", "author", W,
         "- THE CANDIDATE'S OWN JOB TITLES ARE NAMES", "TARGET ROLE line in PRE-GENERATION INPUTS.)\n"),
    Span("availability.input", "author", W,
         "- AVAILABILITY ONLY FROM INPUT", "nothing\n  more.\n",
         base_start="- Include Eintrittstermin in body", base_end="if availability is provided.\n"),
    # family 1: the writer's pointer to the WORD BUDGET line goes (no W part): the
    # author's one length wording is the user prompt's WORD RANGE line.
    Span("letter.length", "author", W,
         "- Keep the letter body within the WORD BUDGET", "is ever hard-coded here).\n"),
    Span("employer.facts_source", "author", W,
         "  * COMPANY & DOMAIN ENGAGEMENT:", "achievement neither states.\n"),
    Span("availability.input", "author", W + "#s.testimony",
         "  * AVAILABILITY / CONCURRENT COMMITMENTS:", "beyond what PRE-GENERATION INPUTS states.\n"),
    Span("redundancy", "author", W,
         "And never\n    state the same fact", "a later mention of it.\n",
         base_start="And never\n    re-state content", base_end="one fact, one paragraph.\n"),
    Span("limits.stated", "author", W,
         "- STATED LIMITS — BOTH DIRECTIONS", "never belongs in the honest-gap paragraph."),
    Span("withheld.detail", "author", W,
         "A statement that only withholds detail (\"kann", "into the letter (DEL-1).\n"),
    Span("gap.ladder", "author", W,
         "  (b) OBLIGATION — THE GAP LADDER (G-1)", "the concept the block names.\n"),
    Span("gap.ladder", "author", W + "#s.unmet",
         "- EVERY OTHER UNMET JD HARD REQUIREMENT", "name or prove (DEL-2).\n"),
    # bundle L-B (family 9): the v2 writer's listed-only rule (was V2_LISTED_ONLY_RULE).
    Span("ledger.listed_only", "author", W,
         "LISTED-ONLY TERMS: a KEYWORD LEDGER row marked", "\"X reduced …\").",
         base_start="<<ledger.listed_only>>", base_end="<<ledger.listed_only>>"),
    # bundle L-D (family 3): the writer's cause rule takes GB-31's bar.
    Span("figure.cause", "author", W,
         "- A FIGURE KEEPS ITS OWN ACHIEVEMENT (#856", "keep them together.\n",
         base_start="- A FIGURE KEEPS ITS OWN ACHIEVEMENT (#856)", base_end="keep them together.\n"),
    # ── letter reviewers, loop and terminal (base: v1 REVIEW / TERMINAL prompts) ──
    # family 1: the final reviewer's ban on length findings is replaced by the reviewer
    # wording; the drafting reviewer gets the same wording ahead of its checks.
    Span("letter.length", "reviewer", T,
         "A RENDER MEASURE block accompanies the letter", "\"too long / too short\" finding.\n\n"),
    Span("letter.length", "reviewer", "cover_letter:reviewer",
         "AUTHORITY — three sources, each authoritative", "AUTHORITY — three sources, each authoritative",
         mode="before"),
    # bundle L-D (family 3, SG-24): cause and whole-career wordings after the FIGURES bullet.
    Span("figure.whole_career", "reviewer", R,
         "   - A FIGURE KEEPS WHAT IT COUNTS (784:134): a figure the source", "as the source states it.\n",
         base_start="ask for a qualitative\n     statement instead.\n",
         base_end="ask for a qualitative\n     statement instead.\n", mode="after"),
    Span("figure.cause", "reviewer", R,
         "   - A FIGURE WITH A FOREIGN CAUSE (GB-31)", "never to drop the\n     figure.\n",
         base_start="ask for a qualitative\n     statement instead.\n",
         base_end="ask for a qualitative\n     statement instead.\n", mode="after"),
    Span("figure.equality", "reviewer", R,
         "     Words and digits are the same figure", "grounded form into another."),
    Span("limits.stated", "reviewer", R,
         "   - AN INVENTED LIMIT IS AN UNGROUNDED CLAIM", "grounded, not limited.\n"),
    Span("gap.ladder", "reviewer", R,
         "   - THE EINARBEITEN CLAUSE (G-1, MD6-2)", "or trait in it is a claim.\n"),
    Span("anchor.run", "reviewer", R,
         "2. WRONG OR MISSING OWNER.", "ask the paragraph question of it.\n"),
    Span("fix.keeps_claim", "reviewer", R,
         "   The remedy is always to ADD the anchor", "not a safer one.\n"),
    # bundle L-A (family 11): both reviewers, inserted after check 3 (was T only).
    Span("employer.ended_station", "reviewer", R,
         "   ``candidate_record`` grounds the PAST", "with its dates.\n",
         base_start="3. INVENTED EMPLOYER FACT.", base_end="like an invented candidate fact.\n", mode="after"),
    Span("employer.facts_source", "reviewer", R,
         "3. INVENTED EMPLOYER FACT.", "like an invented candidate fact.\n"),
    Span("scope.positioning", "reviewer", R,
         "   ``scope_positioning`` (ADR-070) is the candidate's own scale evidence", "as the candidate's is.\n"),
    Span("availability.input", "reviewer", R,
         "   Availability, a notice period or a start date (\"flexible\"", "never ask for one.",
         base_start="(interest + call to action), never a bare terminal line.\n",
         base_end="(interest + call to action), never a bare terminal line.\n", mode="after"),
    Span("pinned.verbatim", "reviewer", R,
         "   ``pinned_facts`` (ADR-077): the candidate's own pinned vault quotes", "by key with its text.\n"),
    Span("gap.ladder", "reviewer", R + "#s.check4",
         "   ``gap_positioning`` (G-1): the gap(s) code chose", "is the finding.\n"),
    Span("withheld.detail", "reviewer", R,
         "   ``stated_limits`` is a constraint only.", "IS a finding (DEL-1).\n"),
    Span("gap.ladder", "reviewer", R + "#s.half",
         "   HALF-DELIVERY (#732)", "makes it whole.\n"),
    Span("ledger.missing_term", "reviewer", R,
         "   - COVERAGE IS NOT A FINDING:", "Grounding outranks coverage, always.\n"),
    # bundle L-B (family 9, SG-24): the reviewer's listed-only wording, after DO NOT CLAIM.
    # bundle L-E (L18, SG-24): the document language, the last bullet of check 5.
    Span("language.document", "reviewer", R,
         "   - THE DOCUMENT LANGUAGE (L18).", "(a translated employer or product name) is one.\n",
         base_start="QUOTE the draft words carrying it.\n",
         base_end="QUOTE the draft words carrying it.\n", mode="after"),
    Span("ledger.listed_only", "reviewer", R,
         "   - LISTED-ONLY TERMS (ruling V-1). A CLAIMABLE", "a term to be\n     added.\n",
         base_start="QUOTE the draft words carrying it.\n",
         base_end="QUOTE the draft words carrying it.\n", mode="after"),
    Span("ledger.do_not_claim", "reviewer", R,
         "   - KEYWORD LEDGER — DO NOT CLAIM.", "QUOTE the draft words carrying it.\n"),
    Span("redundancy", "reviewer", R,
         "6. REDUNDANCY.", "blocking like any other."),
    Span("fix.keeps_claim", "reviewer", R + "#s.redundancy",
         "Never propose fixing it by dropping a figure", "keep the content.\n"),
    # ── letter corrector, all three mounts (base: v1 COVER_LETTER_REFINEMENT_PROMPT) ──
    Span("gap.ladder", "rewriter", C,
         "- NEVER WRITE A LACK THE GAP LADDER DOES NOT NAME", "\"limited experience\" sentence."),
    Span("withheld.detail", "rewriter", C,
         "A stated limit that only withholds detail (\"kann ich nicht", "(RULING DEL-1).\n"),
    Span("gap.ladder", "rewriter", C + "#s.preserve",
         "``gap_positioning`` (RULING G-1) names the", "the reason to\n  trust a letter."),
    Span("pinned.verbatim", "rewriter", C,
         "A ``pinned_facts`` quote (ADR-077)", "beyond what the quote says."),
    Span("scope.positioning", "rewriter", C,
         "``scope_positioning`` statement (ADR-070)", "never substitute the posting's own figure."),
    Span("fix.keeps_claim", "rewriter", C,
         "only remove/rewrite a term the reviewer actually flagged", "to make a word disappear.\n"),
    # bundle L-A (family 11): the ended-station sentence closes the engagement bullet.
    Span("employer.ended_station", "rewriter", C,
         "  A position at the target employer marked", "past work with its dates.\n",
         base_start="- NEVER DELETE OR REDUCE THE CLOSING PARAGRAPH",
         base_end="- NEVER DELETE OR REDUCE THE CLOSING PARAGRAPH", mode="before"),
    # bundle L-A (family 13): the source bar ahead of the "own sentence" form.
    Span("employer.facts_source", "rewriter", C,
         "  An employer fact you add or keep", "will be flagged; #420).",
         base_start="  When ADDING company/domain engagement", base_end="will be flagged; #420)."),
    Span("anchor.run", "rewriter", C,
         "- ANCHOR EVERY POSITION-OWNED ACHIEVEMENT", "WITH its correct anchor instead.\n"),
    Span("limits.stated", "rewriter", C,
         "- NEVER INVENT A LIMIT.", "as untrue as an inflation.\n"),
    Span("availability.input", "rewriter", C,
         "- NO AVAILABILITY WITHOUT INPUT", "closing without it.\n",
         base_start=_FIGURE_COUNTS, base_end=_FIGURE_COUNTS, mode="before"),
    # bundle L-A (family 6): the corrector writes and keeps titles (R-2, #321).
    Span("titles.names", "rewriter", C,
         "- THE CANDIDATE'S OWN JOB TITLES ARE NAMES (#321, R-2)", "with the recorded form it names.\n",
         base_start=_FIGURE_COUNTS, base_end=_FIGURE_COUNTS, mode="before"),
    # bundle L-B (families 9 and 10): the listed-only bullet (was in the v2 role text) and
    # the corrector's DO NOT CLAIM wording, both ahead of A FIGURE KEEPS WHAT IT COUNTS.
    Span("ledger.listed_only", "rewriter", C,
         "- LISTED-ONLY TERMS (ruling V-1): a KEYWORD LEDGER row marked", "responsibility, ownership or outcome.\n",
         base_start=_FIGURE_COUNTS, base_end=_FIGURE_COUNTS, mode="before"),
    Span("ledger.do_not_claim", "rewriter", C,
         "- DO NOT CLAIM (ADR-048 §8):", "into another\n  possession.\n",
         base_start=_FIGURE_COUNTS, base_end=_FIGURE_COUNTS, mode="before"),
    # bundle L-D (family 14): the corrector's fix bar, ahead of A FIGURE KEEPS WHAT IT COUNTS.
    Span("fix.keeps_claim", "rewriter", C + "#s.fix",
         "- A FINDING IS MET BY FIXING THE CLAIM (ADR-021, #565)", "still goes, as above.\n",
         base_start=_FIGURE_COUNTS, base_end=_FIGURE_COUNTS, mode="before"),
    # bundle L-E (redundancy, #668): the fix shape of a redundancy finding.
    Span("redundancy", "rewriter", C + "#s.redundancy",
         "- A REDUNDANCY FINDING (#668)", "to remove a repeat.\n",
         base_start=_FIGURE_COUNTS, base_end=_FIGURE_COUNTS, mode="before"),
    # bundle L-D (family 3): A FIGURE KEEPS WHAT IT COUNTS, byte-identical (the rows above
    # insert before it, so it comes last).
    Span("figure.whole_career", "rewriter", C,
         _FIGURE_COUNTS, "in its own sentence as it stood.\n"),
    # ── the delivery edits (base: the role-text template in prompts/review_rewrite) ──
    Span("language.document", "rewriter", E, "Write in the OUTPUT LANGUAGE.", "Write in the OUTPUT LANGUAGE."),
    Span("language.document", "rewriter", EDITORS,
         "Write in the OUTPUT LANGUAGE, the language the passage is already in;", "never translate."),
    Span("figure.equality", "rewriter", E,
         "2. Add nothing:", "PROFILE EXCERPT states it.\n",
         base_start="<<figure.equality>>", base_end="<<figure.equality>>"),
    Span("fix.keeps_claim", "rewriter", E,
         "3. Keep every fact the task does not remove", "does not force a change.\n",
         base_start="<<fix.keeps_claim>>", base_end="<<fix.keeps_claim>>"),
    # ── CV writer (base: v1 cv_tailoring.SYSTEM_PROMPT + v2's role-text inserts) ──
    Span("cv.limits", "author", CW,
         "   - EXPLICITLY DENIED, or a plain UNKNOWN gap:", "\"exposure to\".\n"),
    # bundle C-A: the achievement sentence takes GB-31's bar (the base text keeps v1's).
    Span("cv.figure_subject", "author", CW,
         "   A FIGURE KEEPS ITS OWN SUBJECT.", "another role's or project's work.\n",
         base_start="   A FIGURE KEEPS ITS OWN SUBJECT.", base_end="as that bullet's outcome.\n"),
    Span("cv.agency", "author", CW,
         "   AGENCY, NOT PROXIMITY.", "than the figure earns.\n"),
    # ── CV reviewers, loop and terminal (base: v1 review_cv_tailoring._CHECKS) ──
    Span("cv.figure_subject", "reviewer", CR,
         "   - A REATTACHED FIGURE (#375)", "vocabulary.\n"),
    Span("cv.agency", "reviewer", CR,
         "   - AGENCY vs PROXIMITY (#289)", "with its own statement only.\n"),
    Span("ledger.missing_term", "reviewer", CR + "#s.cv",
         "   (a) COVERAGE IS NOT A FINDING:", "force a term.\n"),
    Span("ledger.do_not_claim", "reviewer", CR + "#s.cv",
         "   (b) FORBIDDEN CLAIM:", "this is a fabrication.\n"),
    # bundle C-A: after check 5's framing remedy, the invented-limit paragraph and then
    # (inserted at the same anchor, so it lands first) the foreign-cause paragraph.
    Span("cv.limits", "reviewer", CR + "#s.invented",
         "   AN INVENTED LIMIT IS AN UNGROUNDED CLAIM (ADR-075)", "never a truth finding.\n",
         base_start='the opposite defect and is equally damaging.\n', base_end='the opposite defect and is equally damaging.\n', mode="after"),
    Span("cv.figure_subject", "reviewer", CR + "#s.cause",
         "   A FIGURE WITH A FOREIGN CAUSE (GB-31)", "never to drop the figure.\n",
         base_start='the opposite defect and is equally damaging.\n', base_end='the opposite defect and is equally damaging.\n', mode="after"),
    # bundle C-B (MD-RR28): check 5's framing remedy takes GB-31's bar (was "a figure joined only
    # to the work its own statement names", #856).
    Span("cv.figure_subject", "reviewer", CR + "#s.remedy",
         "the relationship the profile states, a figure kept", "a cause the profile does not record.",
         base_start="the relationship the profile states, a figure joined",
         base_end="own statement\n   names."),
    # ── CV correctors, drafting and terminal (base: v2 cv_tailoring refinement prompt) ──
    Span("fix.keeps_claim", "rewriter", CC + "#s.fix",
         "- A FINDING IS MET BY FIXING THE CLAIM (ADR-021, #565)", "profile does not record still goes.\n",
         base_start=_CV_OUTPUT, base_end=_CV_OUTPUT, mode="before"),
    Span("cv.figure_subject", "rewriter", CC,
         "- A FIGURE KEEPS ITS SUBJECT AND ITS CAUSE (#375, GB-31)", "away or make it vaguer.\n",
         base_start=_CV_OUTPUT, base_end=_CV_OUTPUT, mode="before"),
    Span("cv.agency", "rewriter", CC,
         "- AGENCY, NOT PROXIMITY (#289): a finding", "Keep the work and the\n  figure.\n",
         base_start=_CV_OUTPUT, base_end=_CV_OUTPUT, mode="before"),
    Span("cv.limits", "reviewer", CR,
         "a denial never grounds the concept it\n", "like any profile statement —",
         base_start="text inside STATED LIMITS or any denial record\n",
         base_end="affirmed by its own denial —"),
    # ── bundle C-B (CV lists): writer ──
    Span("cv.skills_list", "author", CW,
         "   - Every skill you name in a bullet", "appear in the skills list.\n"),
    Span("cv.skills_list", "author", CW + "#s.backing",
         " A skill or tool may be backed by the profile's", "not only by its skills list.",
         base_start=_SK_ANCHOR, base_end=_SK_ANCHOR, mode="after"),
    Span("cv.role_budget", "author", CW,
         "9. BULLET BUDGETS. Each entry's", "rather than padding it out."),
    Span("cv.redundancy", "author", CW,
         "A project's evidence lives in its nested bullets ONCE", "the entry keeps its other facts."),
    Span("ledger.listed_only", "author", CW + "#s.cv",
         "A ledger row marked [listed only", "in a bullet or in the summary."),
    Span("cv.language", "author", CW,
         "8. LANGUAGE. Write all prose", "leave the name untouched."),
    # ── bundle C-B: reviewers (the budget rule is a block: review_cv_tailoring._budget_rule) ──
    Span("cv.skills_list", "reviewer", CR + "#s.skills",
         "SKILLS LIST CAP AND BULLET SKILLS", "4 and 6(b).\n",
         base_start=_SCOPE_END, base_end=_SCOPE_END, mode="after"),
    Span("cv.redundancy", "reviewer", CR,
         "8. REDUNDANCY: Flag any place", "blocking like any\n   other.\n"),
    Span("ledger.listed_only", "reviewer", CR + "#s.cv",
         "   LISTED-ONLY TERMS (ruling V-1). A CLAIMABLE row", "such a term to be added.\n",
         base_start="this is a fabrication.\n", base_end="this is a fabrication.\n", mode="after"),
    Span("cv.language", "reviewer", "cv_language:reviewer",
         "Crucial boundary (this is where models slip):\n", "language-pass defect, not a translation.\n"),
    # ── bundle C-B: correctors ──
    Span("cv.role_budget", "rewriter", CC,
         "a bullet over\n  a role's budget", "is yours to cut or merge."),
    Span("cv.redundancy", "rewriter", CC,
         "- ONE HOME PER FACT:", "at least one bullet of its own.\n"),
    Span("ledger.listed_only", "rewriter", CC,
         "- LISTED-ONLY TERMS (ruling V-1): a KEYWORD LEDGER row marked", "or outcome.\n"),
    Span("cv.language", "rewriter", "cv_language:corrector",
         "VERBATIM LABELS: within a skill name", "is a defect, not a fix.\n"),
    # ── MD-RR31 (delivery tier): the segmented CV writer (base: its module constants, which
    # stay v1's copy and the no-rule-set path; the v2 chain assembles from its rule set) ──
    Span("cv.figure_subject", "author", SEG + "#s.seg_subject",
         "A figure keeps its own subject (#375)", "stops any other check catching it."),
    Span("cv.agency", "author", SEG,
         "Claim only as much agency as the source statement", "with the causation left to the reader."),
    Span("cv.figure_subject", "author", SEG + "#s.seg_cause",
         "A figure keeps\n  its own achievement (#856)", "a line vaguer than the truth is the opposite defect."),
    Span("cv.language", "author", SEG + "#s.seg",
         "- Output language: write ALL prose", "leave the name untouched."),
    Span("cv.role_budget", "author", "cv_segmented:work",
         "When a MAX BULLETS FOR THIS ENTRY constraint", "rather than padding it out."),
    Span("cv.role_budget", "author", "cv_segmented:outline",
         "When a ROLE BULLET BUDGETS block is present", "not a multi-point outline."),
    Span("cv.skills_list", "author", "cv_segmented:skills",
         "A requirement phrase — a duration", "never in the skills list."),
)


def ops_for(site: str) -> list[Splice]:
    """The splice operations of ``site``'s system prompt, in table order."""
    out: list[Splice] = []
    for span in SPANS:
        sites, slot = parse_location(span.location)
        if site in sites and is_system_slot(slot):
            out.append(span.splice_op())
    return out


def assemble(site: str, base: str, rule_set: RuleSet | None = None, *, kind: str | None = None) -> str:
    """``site``'s system prompt: ``base`` with the registry's parts for the site spliced in.
    ``rule_set`` is the generation's; without one, the default configuration of ``kind``."""
    if rule_set is None:
        if kind is None:
            raise ValueError("assemble needs a rule_set or a document kind")
        rule_set = default_rule_set(kind)
    return splice(base, render_for_site(rule_set, site), ops_for(site))
