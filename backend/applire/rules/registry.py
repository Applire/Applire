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



"""The registry of document rules (ADR-104 cl. 1, cl. 2, cl. 7 step 0a).

Step 0a: every entry holds TODAY's sentences verbatim, keyed by the location where they
stand, and is marked ``legacy``; every entry applies in ``ALL`` markets (amendment
2026-12-05, cl. 5). ``rules/legacy.py`` says where each part is spliced into today's
prompts; the prompts assembled that way are byte-identical to the pre-step prompts
(``tests/unit/test_rules_golden_prompts.py``).

Locations: ``W`` the letter writer and the condense (one system prompt), ``R`` the
letter's loop and terminal reviewers (one ``_CHECKS``), ``T`` the terminal reviewer
only, ``C`` the letter corrector in all three mounts, ``E`` the delivery edits, ``J``
the statement check (ADR-103; its constants are pinned, the wording here is checked
against them and never rendered into them), ``CW`` the CV writer, ``CR`` the CV's loop
and terminal reviewers, ``P`` the class call (family P); ``#s.<slot>`` a second span of the same system prompt,
``#user`` / ``#facts`` the user prompt, ``block:<name>`` a code-written block (cl. 4).

Entries LEFT OUT (``RULES_LEFT_OUT``) are listed with the reason; each needs a ruling
or the CV step before it enters.
"""

from __future__ import annotations

from applire.rules.legacy import C, CC, CR, CW, E, EDITORS, J, P, R, SEG, T, W
from applire.rules.model import ALL, Rule, Wording, validate_registry

_LETTER_LENGTH = Rule(
    id='letter.length',
    documents=frozenset({'letter'}),
    owner='SG-24, SG-25 (ADR-104 cl. 7 item 1); the numbers: ADR-051 region norm or the operator setting',
    needs=('word_budget', 'word_floor', 'letter_pages', 'letter_pages_word'),
    author=Wording({
        'cover_letter:writer#facts': (
            'WORD RANGE: the letter body has {{fact:word_floor}} to {{fact:word_budget}} words, '
            "and the letter must fit the region's {{fact:letter_pages}}-{{fact:letter_pages_word}} "
            'norm. Reach the lower bound only with grounded content from the profile; a shorter, '
            'honest letter is better than one padded to a number.'
        ),
    }),
    reviewer=Wording({
        R: (
            'LENGTH IS A POINT, NEVER A BLOCKING ISSUE: the letter body is meant to have '
            '{{fact:word_floor}} to {{fact:word_budget}} words. Code counts the body and gives you '
            'the count (BODY WORDS or RENDER MEASURE). When the count is outside that range, raise '
            'ONE issue with severity "minor" whose text begins with "[letter.length]" and states '
            'the count and the range. Length is never "blocking", never a reason to reject the '
            'letter, and never a request to add content: a thin, honest letter is better than a '
            'padded one.\n\n'
        ),
    }),
    rewriter=Wording({
        'block:render_measure': (
            'Your patch must not lengthen the body — replace, never append, never add a '
            'paragraph; keep the body at or under {{fact:word_budget}} words.'
        ),
    }),
    judge=None,
    blocks='advice',
    key_terms=('WORD RANGE', 'WORD BUDGET', 'word floor', 'word-count', 'page norm', '[letter.length]'),
    markets=ALL,
    legacy=False,
    note=(
        "Family 1 (length): one wording per audience. The author is told the range (user "
        "prompt), both reviewers the same range from the same facts with the class advice, "
        "the corrector's RENDER MEASURE the upper bound; the condense's word target reads "
        "the upper bound in code (build_condense_prompt). Removed: the WORD FLOOR wrapper "
        "and the final reviewer's ban on length findings (system and user prompt)."
    ),
)

_ANCHOR_RUN = Rule(
    id='anchor.run',
    documents=frozenset({'letter'}),
    owner='#565, ADR-062 cl. 2',
    needs=(),
    author=Wording({
        W: (
            '- POSITION ANCHORING — ONE ANCHOR PER EMPLOYER RUN, PER PARAGRAPH (#283, scope '
            'corrected #565):\n'
            '  a sentence that states an achievement, responsibility, or figure/metric belonging to '
            'ONE\n'
            '  specific employer or position — not something true of the candidate everywhere — must '
            'be\n'
            '  attributable to that employer, and the unit carrying the attribution is the EMPLOYER '
            'RUN\n'
            '  INSIDE ONE PARAGRAPH, never the individual sentence. Name the employer in the FIRST '
            'sentence\n'
            '  of the run — "At Northwind Labs, I delivered the lab-systems rollout in 9 months '
            'across 4\n'
            '  sites" — and let the later sentences of the SAME paragraph refer back instead ("Dort '
            '...",\n'
            '  "There, ..."). A paragraph changes employer only by naming the new one, and a '
            'back-reference\n'
            '  never crosses a paragraph break. A claim from another employer\'s entry never stands '
            'inside a\n'
            '  run, even when it carries no figure: it opens its own run, which names that employer.\n'
            '  Prefer ONE PARAGRAPH, ONE EMPLOYER. Still wrong: a\n'
            '  position-owned achievement folded into a general summary sentence in a paragraph that '
            'named\n'
            "  no employer, and two employers' achievements mixed in one paragraph. Do NOT repeat "
            'the\n'
            '  company name in every sentence — that reads as mechanical, not careful.\n'
        ),
    }),
    reviewer=Wording({
        R: (
            '2. WRONG OR MISSING OWNER. An achievement, responsibility, or figure belonging to one\n'
            '   specific employer must be attributable to it, and the unit is the EMPLOYER RUN '
            'inside\n'
            '   one PARAGRAPH, not the sentence (#565). The run names its employer once, in its first\n'
            '   sentence, at or before the first claim it owns; later sentences of the SAME paragraph\n'
            '   may refer back ("Dort", "There"); the carry never crosses a paragraph break, so a new\n'
            '   paragraph names the employer again. Raise a finding only where the RUN names no owner\n'
            '   for a position-owned claim, where a back-reference crosses a paragraph break (a\n'
            '   paragraph switching employer without naming the new one), or where the run names the\n'
            '   WRONG owner. A later sentence of a run that already names its employer is anchored:\n'
            '   never flag it, and never ask for the name in that sentence. The two halves reach you\n'
            '   with different evidence:\n'
            '   2a. A FIGURE. The FIGURE OWNERSHIP block settles anchor PRESENCE, per SENTENCE: '
            'where\n'
            "       it names the employer a figure's own sentence names, you may NOT report that\n"
            '       figure as unanchored. Whether that is the RIGHT employer, against the same '
            "line's\n"
            '       owner list, stays yours. Where it states no anchor nothing is settled — the\n'
            "       sentence may be carrying its paragraph's anchor; judge the run, as 2b.\n"
            '   2b. NO FIGURE — a tenure, a title, a scope of duty, an outcome stated without a\n'
            '       number. A claim from another employer\'s entry inside a run is a wrong-owner\n'
            '       finding, even when it carries no figure. No block covers this half, and 2a being\n'
            '       answered says nothing about it; ask the paragraph question of it.\n'
        ),
        'block:figure_closer': (
            'A claim the writer re-anchors stands in a paragraph run whose first sentence names the '
            'employer it belongs to; a later sentence of that run refers back and needs no name of '
            'its own. Never ask for a figure to be invented, moved to a position this list does not '
            'name, or added to reach a number.'
        ),
    }),
    rewriter=Wording({
        C: (
            '- ANCHOR EVERY POSITION-OWNED ACHIEVEMENT OR FIGURE — ONE ANCHOR PER EMPLOYER RUN, PER\n'
            '  PARAGRAPH (#283, scope corrected #565): when you add, keep, or patch a sentence that '
            'states\n'
            '  an achievement, responsibility, or figure/metric belonging to ONE specific employer '
            'or\n'
            '  position, that employer must be named in the FIRST sentence of its run inside that\n'
            '  paragraph — e.g. "At Northwind Labs, I delivered the lab-systems rollout in 9 months '
            'across\n'
            '  4 sites" — after which the later sentences of the SAME paragraph may refer back '
            '("Dort",\n'
            '  "There"). Do NOT repeat the name in every sentence; do NOT let a back-reference cross '
            'a\n'
            '  paragraph break, and do NOT patch NEW content into a paragraph whose run belongs to a\n'
            '  different employer — open a new paragraph, or name the employer again. Meet a finding\n'
            "  about a missing employer at the first sentence of the claim's run — also when the\n"
            '  finding quotes a later sentence — and a finding about a wrong employer by moving the\n'
            '  claim into a run that names its owner, or opening one; never by adding the name to a\n'
            '  later sentence of a run that already names it. A claim from another employer\'s entry\n'
            '  inside a run is wrong-owned even when it carries no figure: move it into its owner\'s\n'
            '  run, or open one. An unanchored\n'
            '  PARAGRAPH is the one shape nothing downstream can check: in a letter naming more than '
            'one\n'
            '  employer, the post-generation attribution guards FAIL OPEN on a sentence that names '
            'none\n'
            '  (#299), so a borrowed claim left vague survives every check that runs after you, and '
            'the\n'
            "  reviewer's check 2 flags it again next round. A vaguer letter is not a safer one — "
            'never\n'
            '  let an achievement/figure ship in an unanchored paragraph and never quietly delete it '
            'to\n'
            '  sidestep this rule; restore it WITH its correct anchor instead.\n'
        ),
        'block:letter_figure_finding': (
            'Put the claim in a paragraph run whose first sentence names the employer it belongs to '
            '(move it there, or open that run with the name), or drop the borrowed figure and keep '
            'the rest.'
        ),
    }),
    judge=Wording({
        J: (
            'Where the statement stands is part of what it says: a bullet under a role claims the '
            'work for that role and employer, even when the bullet gives its own dates; work the '
            'profile records for another role, printed under this one, is not backed; a sentence in '
            'a letter paragraph is read together with that paragraph.'
        ),
    }),
    blocks='blocking',
    key_terms=('employer run', 'paragraph run', 'anchor', 'back-reference', 'Dort'),
    markets=ALL,
    legacy=False,
    note=(
        "L2. The judge wording is the placement fragment of ADR-103's pinned constants. "
        "Family 2 (employer run): every audience says the judge's bar — the run names its "
        "employer once, in its first sentence; later sentences refer back; a new paragraph "
        "names it again. The author wording already said it and is unchanged. Removed: the "
        "figure closer's 'in its own sentence' and the code finding's 'this sentence does not "
        "name that employer' (per-sentence demands, C-L3/C-R2). Re-measure (MD-RR17): "
        "author, reviewer (check 2b) and rewriter also say that a claim from another "
        "employer's entry inside a run is wrong-owned even without a figure (g108)."
    ),
)

_TITLES_NAMES = Rule(
    id='titles.names',
    documents=frozenset({'letter'}),
    owner='R-2, #321, W1-2',
    needs=(),
    author=Wording({
        W: (
            "- THE CANDIDATE'S OWN JOB TITLES ARE NAMES, NOT DESCRIPTIONS (#321 — a delivered letter\n"
            '  called the candidate "Bereichsverantwortlicher" at a position the profile records as\n'
            '  "Produktionsleiter", having lifted the noun out of that same position\'s own '
            'achievement\n'
            '  line): when a sentence names the role the candidate holds or held at one of THEIR OWN\n'
            "  employers, use that position's title from the Recent experience list VERBATIM, and "
            'only\n'
            "  for the position it is listed under — or one of that position's recorded alternate\n"
            '  forms (the RECORDED NAME FORMS block, when present), choosing the form written in the\n'
            '  document language where one exists. A title is a name — copy the chosen form exactly;\n'
            '  never translate, shorten, generalise, upgrade or downgrade it yourself (where the '
            'profile\n'
            '  records two, "Fertigungsmeister / Schichtleiter", the whole string or one of its '
            'named\n'
            '  halves is correct). The same holds for employer, institution and degree names.\n'
            '  CROSS-LANGUAGE (the candidate data is in another language than the letter): a '
            'position\n'
            '  with ONE recorded title and no form in the letter language gets its title translated\n'
            '  into the letter language, at the same level ("Produktionsleiter" -> "Production\n'
            '  Manager", never "Head of"); employer, institution, degree, certification and\n'
            '  vocational-qualification names stay exactly as recorded. Every other word of a '
            'recorded\n'
            '  fact is written in the letter language — a recorded term or abbreviation of the other\n'
            '  language ("KVP", "Vertretung") is said in the letter language\'s own words. A '
            'responsibility, achievement, certification or ledger term is a DESCRIPTION:\n'
            '  say what the candidate did or is responsible for, but never turn it into a title they\n'
            '  held. Where no recorded title fits the sentence, describe the work and assert no '
            'title\n'
            '  at all. A title that understates the recorded one is as false as one that inflates it '
            '—\n'
            "  the employer's own record is what a reference call returns, and the CV states that "
            'same\n'
            "  recorded title. (This governs the candidate's OWN positions only; the job being "
            'applied\n'
            '  for is governed by the TARGET ROLE line in PRE-GENERATION INPUTS.)\n'
        ),
    }),
    reviewer=Wording({
        'block:role_titles': (
            'Whether a sentence states a TITLE for the candidate is YOUR judgement, from the '
            "letter's own prose — describing what the candidate is responsible for is not a title "
            'claim, and must never be flagged as one. But where the letter does name the role the '
            'candidate holds or held at one of their own positions, that name must be one of the '
            "titles above (or the CV's form listed with it), for that same position, character for "
            'character — or, where the letter is written in another language than the profile and '
            'that position has ONE recorded title and no form in the letter language, that title '
            'translated into the letter language at the same level ("Produktionsleiter" -> '
            '"Production Manager", never "Head of"; R-2). A title assembled out of a '
            'responsibility, an achievement, a certification or a ledger term is ungrounded even '
            'though every word of it appears somewhere in the vault: set approved=false and name '
            'the recorded title the writer must use instead.'
        ),
        'block:role_titles#both': (
            'This holds in BOTH directions. A title that understates the recorded one is as false as '
            "one that inflates it — the employer's own record is what a reference call or an "
            'Arbeitszeugnis returns, and the CV, built from this same vault, states the recorded '
            "title. Titles are names: never ask for a title this list does not carry, and ask for "
            'a translation only where the rule above makes one (one recorded title, no form in the '
            'letter language), at the same level. Employer, institution and degree names stay as '
            'recorded.'
        ),
    }),
    rewriter=Wording({
        C: (
            "- THE CANDIDATE'S OWN JOB TITLES ARE NAMES (#321, R-2): a title you write or keep for\n"
            "  the role the candidate holds or held at one of their own positions is that position's\n"
            '  recorded title or one of its recorded alternate forms — or, where the letter is in\n'
            '  another language than the profile and the position has ONE recorded title and no form\n'
            '  in the letter language, that title translated into the letter language at the same\n'
            '  level. Never a title built from a responsibility, an achievement, a certification or a\n'
            '  ledger term, and never one that understates or inflates the recorded title; where no\n'
            '  recorded title fits, describe the work. Employer, institution and degree names stay as\n'
            '  recorded. Meet a title or name finding with the recorded form it names.\n'
        ),
        'block:name_finding': (
            'An employer or institution name is a name: write the recorded name or one of its '
            'recorded alternate forms, never a translation, a shortening or a description of it.'
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('RECORDED JOB TITLES', 'title is a name', 'never translate'),
    markets=ALL,
    legacy=False,
    note=(
        'L11. The reviewer reads it only through the RECORDED JOB TITLES block '
        '(cover_letter_positioning.render_role_titles_block). Bundle L-A (family 6): the '
        'reviewer block states the author\'s cross-language rule (R-2, ADR-094 am. 2026-11-23) '
        'instead of "character for character" alone and no longer forbids the translation R-2 '
        'makes; the corrector gets a wording (it writes and keeps titles); the W2-3 name '
        'finding (letter_v2.NameMembership) takes its rule sentence from block:name_finding.'
    ),
)

_AVAILABILITY_INPUT = Rule(
    id='availability.input',
    documents=frozenset({'letter'}),
    owner='784:L31 (Hazelnut build 2)',
    needs=(),
    author=Wording({
        W: (
            '- AVAILABILITY ONLY FROM INPUT: state when the candidate could start — availability, a\n'
            '  notice period (Kündigungsfrist), a start date (Eintrittstermin), "flexible" or\n'
            '  "immediate" — ONLY when the user message gives a Kündigungsfrist / frühester Eintritt\n'
            '  line or an AVAILABILITY TESTIMONY block, and then only as given. Without either, the\n'
            '  letter says nothing about it: the closing needs interest and a call to action, '
            'nothing\n'
            '  more.\n'
        ),
        W + "#s.testimony": (
            '  * AVAILABILITY / CONCURRENT COMMITMENTS: when an AVAILABILITY TESTIMONY block '
            'appears,\n'
            '    address availability/commitment using ONLY the facts stated in that testimony. When '
            'it is\n'
            '    absent, make NO availability or commitment claim beyond what PRE-GENERATION INPUTS '
            'states.\n'
        ),
    }),
    reviewer=Wording({
        R: (
            '   Availability, a notice period or a start date ("flexible" and "immediate" included)\n'
            "   belongs in it ONLY when ``positioning_requested`` carries an ``availability`` entry or\n"
            "   the candidate's stated inputs give one, and then only as given; without either, such a\n"
            '   sentence is an INVENTED candidate fact — flag it, and never ask for one.'
        ),
    }),
    rewriter=Wording({
        C: (
            '- NO AVAILABILITY WITHOUT INPUT (784:L31): never add or keep a sentence about when the\n'
            '  candidate could start — availability, a notice period (Kündigungsfrist), a start date\n'
            '  (Eintrittstermin), "flexible" timing — unless the CANDIDATE SOURCE gives one (a\n'
            "  ``positioning_requested.availability`` entry or the candidate's stated availability),\n"
            '  and then only as given. When a review asks for one without such input, write the\n'
            '  closing without it.\n'
        ),
        'block:availability_finding': (
            'A sentence about when the candidate could start stands only where the input gives one. '
            'Remove that statement; the closing needs only interest and a call to action.'
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('Kündigungsfrist', 'Eintrittstermin', 'notice period', 'availability'),
    markets=ALL,
    legacy=False,
    note=(
        'L7. The availability entry of letter_v2 (code) is not a cl. 4 block and keeps its text. '
        'Bundle L-A (family 8): reviewer and corrector say "and then only as given" like the '
        'author; the reviewer names "flexible" and "immediate"; the code finding\'s rule sentence '
        '(letter_v2.availability_finding_text) comes from block:availability_finding.'
    ),
)

_REDUNDANCY = Rule(
    id='redundancy',
    documents=frozenset({'letter'}),
    owner='#668',
    needs=(),
    author=Wording({
        W: (
            'And never\n'
            '    state the same fact, achievement or figure twice, in two paragraphs or twice in one —\n'
            '    one fact, one place. Within a paragraph that has named an employer or a project, a\n'
            '    back-reference ("there", "dort", "in that role") carries a later mention of it.\n'
        ),
    }),
    reviewer=Wording({
        R: (
            '6. REDUNDANCY. Flag any place where the letter states the same fact, achievement or\n'
            '   figure more than once — in two paragraphs or twice in one — or repeats a name where a\n'
            '   back-reference ("there", "dort", "in that role") would carry it. A back-reference to\n'
            '   something already stated is the remedy, never a finding. A failure of this check is\n'
            '   blocking like any other.'
        ),
    }),
    rewriter=Wording({
        C + "#s.redundancy": (
            '- A REDUNDANCY FINDING (#668) is met by keeping the fact ONCE, in the sentence that\n'
            '  states it with its employer and figures, and cutting the other mention or turning it\n'
            '  into a back-reference ("there", "dort", "in that role"). Never drop the fact itself or\n'
            '  one of its figures to remove a repeat.\n'
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('one fact, one place', 'REDUNDANCY', 'same fact', 'back-reference'),
    markets=ALL,
    legacy=False,
    note=(
        'L16. Bundle L-E: the writer states the reviewer\'s bar (the same fact, in two '
        'paragraphs or twice in one; a back-reference carries a later mention), the reviewer '
        'names the back-reference as the remedy and never a finding, and the corrector gets the '
        'fix shape (keep the fact once with its figures). The CV redundancy entry (Q-R5) waits '
        'for C-B.'
    ),
)

_EMPLOYER_FACTS_SOURCE = Rule(
    id='employer.facts_source',
    documents=frozenset({'letter'}),
    owner='G-2 (ADR-057 amended 2026-11-04)',
    needs=(),
    author=Wording({
        W: (
            '  * COMPANY & DOMAIN ENGAGEMENT: when a TARGET COMPANY line appears, engage that '
            'employer\n'
            '    concretely in the opening or motivation paragraph — reference what they build, '
            'sell, or\n'
            "    operate in, using ONLY the JOB DESCRIPTION text above it or THE CANDIDATE'S OWN "
            'RECORD OF\n'
            '    THIS EMPLOYER (G-2). Never invent a company product, market, or achievement neither '
            'states.\n'
        ),
    }),
    reviewer=Wording({
        R: (
            "3. INVENTED EMPLOYER FACT. A claim about the target employer's product, market, domain,\n"
            '   or achievements that is in neither ``job_description`` nor ``candidate_record`` '
            '(G-2).\n'
            '   Treat it exactly like an invented candidate fact.\n'
        ),
    }),
    rewriter=Wording({
        C: (
            '  An employer fact you add or keep comes only from ``job_description`` or the\n'
            "  candidate's own record of this employer (``candidate_record``, G-2): never a product,\n"
            '  market, history or achievement neither states, also when a finding asks for more\n'
            '  engagement.\n'
            '  When ADDING company/domain engagement, write it as its OWN sentence whose subject is\n'
            '  the EMPLOYER ("Rheinwerk fertigt ... — genau dieses Umfeld reizt mich."), then state\n'
            "  the candidate's motivation separately. Never embed the employer's domain phrase "
            'inside\n'
            '  a sentence whose subject is the candidate\'s own know-how or experience ("mit\n'
            '  fundiertem Know-how in ..." makes every term in the phrase a candidate claim, and a\n'
            '  DO-NOT-CLAIM term in it will be flagged; #420).'
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('COMPANY & DOMAIN ENGAGEMENT', 'INVENTED EMPLOYER FACT', 'candidate_record'),
    markets=ALL,
    legacy=False,
    note=(
        'L20. Bundle L-A (family 13): the corrector states the source bar (it only had the '
        '"own sentence" form, #420), so it never adds an employer fact neither source states.'
    ),
)

_EMPLOYER_ENDED_STATION = Rule(
    id='employer.ended_station',
    documents=frozenset({'letter'}),
    owner='G-2, ADR-057 amended 2026-11-04 (784:142)',
    needs=(),
    author=Wording({
        'block:employer_record': (
            'An ENDED position is the past: write it in the past tense and within its dates ("as … '
            'there from YYYY to YYYY, I …") — it grounds no present-tense knowledge of the employer '
            'today (its current teams, systems or ways of working).'
        ),
    }),
    reviewer=Wording({
        R: (
            '   ``candidate_record`` grounds the PAST: a position marked ``"ended": true`` supports\n'
            '   what the candidate did there, within its dates, never a claim in the present tense\n'
            '   that they know the employer as it is today — its way of working, its systems, its\n'
            '   team ("Ihre Arbeitsweise kenne ich aus eigener Praxis", "I know your platform").\n'
            '   Flag such a sentence here; the remedy is to state the past work with its dates.\n'
        ),
    }),
    rewriter=Wording({
        C: (
            '  A position at the target employer marked ``"ended": true`` in ``candidate_record``\n'
            '  grounds what the candidate did there, in the past tense and within its dates — never a\n'
            '  sentence that they know the employer as it is today (its way of working, its systems,\n'
            '  its team). Meet such a finding by stating the past work with its dates.\n'
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('ENDED', 'present tense', 'present-tense'),
    markets=ALL,
    legacy=False,
    note=(
        "L12. The author wording stands in the writer's THE CANDIDATE'S OWN RECORD OF THIS "
        "EMPLOYER line (cover_letter_positioning.render_employer_record). Bundle L-A (family "
        "11): the reviewer wording reaches both reviewers (was the terminal round only), and "
        'the corrector gets one (it writes the engagement and motivation sentences).'
    ),
)

_LIMITS_STATED = Rule(
    id='limits.stated',
    documents=frozenset({'letter'}),
    owner='ADR-075 amended 2026-09-20 (#532)',
    needs=(),
    author=Wording({
        W: (
            '- STATED LIMITS — BOTH DIRECTIONS (#532, ADR-075 amended 2026-09-20): a STATED LIMITS '
            'block\n'
            "  holds the candidate's own words about what they cannot claim; no other limits exist.\n"
            '  (a) CONSTRAINT: never write a claim one of them contradicts, and never invent a limit '
            'they\n'
            '  do not state. A claim contradicts a statement when it asserts the CAPABILITY denied, '
            'not\n'
            '  only its words — also where the Ledger marks it claimable under another label, and '
            'inside\n'
            '  a system the candidate merely owns or manages, because a reader credits the owner '
            'with the\n'
            '  technology named (#731). Reform such a sentence into a SCOPED CLAIM: the scope they '
            'DO own,\n'
            '  the limited part attributed to whoever did it, neither claimed nor flatly denied. A '
            'concept\n'
            '  a statement names as something the candidate DOES have is a STRENGTH: claim it '
            'plainly.\n'
            '  Everything the Ledger marks claimable stays claimable unless a stated limit denies '
            'it, and\n'
            '  never belongs in the honest-gap paragraph.'
        ),
        # bundle L-C (family 5): the stated-limits entry of ``positioning_requested`` when no
        # limit is a gap this posting asks about (cover_letter._constraining_stated_limits_entry).
        'block:not_owed': (
            "CONSTRAINT ONLY — owed nothing. These are the candidate's own words about what "
            'they cannot claim, and the ONLY limits the vault holds. The letter discloses '
            'none of them beyond the gap(s) ``gap_positioning`` names (RULING G-1): no '
            'further disclosure, no gap, no "no (further) experience" sentence drawn from '
            'one, and a review never demands one — a letter that writes one has a finding. A draft must '
            'not contradict one — and must not invent one either. A concept named inside a '
            'statement as something the candidate DOES have is a strength, not a limit: claim '
            'it plainly. Everything the Keyword Ledger marks claimable stays fully claimable '
            'unless a statement here denies it.'
        ),
    }),
    reviewer=Wording({
        R: (
            '   - AN INVENTED LIMIT IS AN UNGROUNDED CLAIM, in the direction that costs the '
            'candidate\n'
            '     most. "I have no direct experience with X" is a statement about the candidate, and '
            'it\n'
            '     is grounded ONLY by one of their own STATED LIMITS or a ``gap_positioning`` gap. '
            'If\n'
            '     the letter disclaims something neither names — especially something the Keyword '
            'Ledger marks claimable —\n'
            '     flag it here and say which evidence it throws away. Note that a stated limit names\n'
            '     the candidate\'s adjacent STRENGTHS ("no IFS/BRC experience, but ten years of '
            'ISO-9001\n'
            '     audit practice"); those named strengths are grounded, not limited.\n'
        ),
        # bundle L-C (family 5): the code finding's instruction (limit_grounding.UngroundedLimit).
        'block:invented_limit_finding': 'Remove that denial and keep the grounded evidence it throws away.',
    }),
    rewriter=Wording({
        C: (
            "- NEVER INVENT A LIMIT. ``positioning_requested.stated_limits`` holds the candidate's "
            'own\n'
            '  words about what they cannot claim, and they and the gaps ``gap_positioning`` names '
            'are\n'
            '  the ONLY limits that exist; a stated limit is never contradicted, and it is disclosed\n'
            '  only as far as ``gap_positioning`` names it. Do NOT add a limit to any other claim —\n'
            '  in particular, a concept named INSIDE one of those statements as something the '
            'candidate\n'
            '  DOES have is a STRENGTH, not a limit (an honest denial names the adjacent strengths '
            'that\n'
            '  transfer). Anything the Keyword Ledger marks claimable stays fully claimable unless a\n'
            '  stated limit denies it, and is never moved into the honest-gap paragraph. Writing "I '
            'have\n'
            '  no direct experience with X" when neither says so is an UNGROUNDED CLAIM about the\n'
            '  candidate — it costs them their own best evidence, and it is as untrue as an '
            'inflation.\n'
        ),
    }),
    judge=Wording({
        J: 'claims something the person said they do not have.',
    }),
    blocks='blocking',
    key_terms=('STATED LIMITS', 'INVENTED LIMIT', 'SCOPED CLAIM'),
    markets=ALL,
    legacy=False,
    note=(
        "L5. The judge wording is the said-not-have clause of ADR-103's pinned constants "
        '(pinned, unchanged). Bundle L-C (family 5): the stated-limits entry for limits no '
        'gap names (was cover_letter._STATED_LIMITS_NOT_OWED) and the invented-limit code '
        'finding (limit_grounding) read their sentences from this entry; predicates unchanged.'
    ),
)

_WITHHELD_DETAIL = Rule(
    id='withheld.detail',
    documents=frozenset({'letter'}),
    owner='DEL-1',
    needs=(),
    author=Wording({
        W: (
            'A statement that only withholds detail ("kann\n'
            '  ich nicht nennen", no figure or example) is NOT a limit: use the detail it gives, '
            'never\n'
            '  write the withholding into the letter (DEL-1).\n'
        ),
        # bundle L-C (family 12): the same bar in the stated-limits entry.
        'block:not_owed': (
            'A statement that only withholds detail ("kann ich nicht nennen", no figure or '
            'example given) is NOT a limit: use the detail it gives, and never write the '
            'withholding into the letter (RULING DEL-1).'
        ),
    }),
    reviewer=Wording({
        R: (
            '   ``stated_limits`` is a constraint only. Withheld detail ("kann ich nicht nennen")\n'
            '   written in IS a finding (DEL-1).\n'
        ),
    }),
    rewriter=Wording({
        C: (
            'A stated limit that only withholds detail ("kann ich nicht\n'
            '  nennen", no figure or example) is NOT a limit: use the detail it gives, never write '
            'the\n'
            '  withholding into the letter (RULING DEL-1).\n'
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('withholds detail', 'kann ich nicht nennen', 'Withheld detail'),
    markets=ALL,
    legacy=False,
    note='L13. Bundle L-C (family 12): the stated-limits entry reads its DEL-1 sentence from here.',
)

_GAP_LADDER = Rule(
    id='gap.ladder',
    documents=frozenset({'letter'}),
    owner='G-1, DEL-2, MD6-2, MD6-4, L-1',
    needs=(),
    author=Wording({
        W: (
            '  (b) OBLIGATION — THE GAP LADDER (G-1): a KEY-REQUIREMENT GAPS block names the gap(s) '
            'this\n'
            '  letter states, chosen by code. Each gets ONE sentence in ONE honest-gap paragraph: '
            'the gap\n'
            '  first, then in the SAME SENTENCE a grounded transfer ("no IFS/BRC experience, but ten\n'
            '  years of ISO-9001 audit practice"), else that block\'s einarbeiten clause — never a\n'
            '  standalone negative, least of all right after a strength (#732), never a litany. A\n'
            '  statement naming several concepts is ONE gap: name only the concept the block names.\n'
        ),
        # bundle L-C (family 7): the G-1 sentence rule of the KEY-REQUIREMENT GAPS block and of
        # the gap_positioning instruction (cross_document.gap_ladder_rule). In the 240 measured
        # chains the statement check held the transfer stated as an inference ("my mentoring
        # provides a foundation for …"), the einarbeiten clause joined to a transfer or standing
        # alone, and a "next step" the person's statement did not hold. MD6-2 keeps "a transfer
        # goes BEFORE the clause": a sentence may hold both; the clause never rests on it.
        'block:gap_sentence': (
            'the gap first, as a plain fact about the work ("Mit X habe ich noch nicht '
            'gearbeitet", "X is new to me"), then — in the SAME sentence — the transfer: a '
            'capability the profile records, stated as the recorded fact ("…, but I mentor two '
            'engineers"), never as a claim that it prepares them, gives them a foundation or '
            'carries over ("my mentoring gives me a foundation for X" is a claim no record holds).'
        ),
        'block:clause_free': (
            'The einarbeiten clause never rests on the transfer ("a foundation from which I will '
            'get up to speed", "so that experience carries over as I get up to speed" make it a '
            'claim about their abilities), and it never stands as a sentence of its own.'
        ),
        'block:scope_own_frame': (
            'Where their statement holds no step frame of its own ("150 habe ich nicht geführt"), '
            'the sentence keeps their words as they stand and adds no "next step", "nächster '
            'Schritt", "wäre" or "would be" of yours.'
        ),
        W + "#s.unmet": (
            '- EVERY OTHER UNMET JD HARD REQUIREMENT (#270, #732): take the HIGHEST rung TRUE of the\n'
            '  candidate — (1) a scoped claim at exactly the rung their material reaches; (2) a '
            'transfer\n'
            '  argument, with no negation beside it; (3) else the letter LEAVES IT OUT — never '
            'stated as\n'
            '  a lack, never what they cannot claim, name or prove (DEL-2).\n'
        ),
    }),
    reviewer=Wording({
        R: (
            "   - THE EINARBEITEN CLAUSE (G-1, MD6-2): a ``gap_positioning`` gap's sentence may "
            'close\n'
            '     with ONE clause of intent to get up to speed on it, any wording ("in X arbeite ich\n'
            '     mich schnell ein"). It claims nothing about the past: never flag, cut, soften or\n'
            '     source it, not even as `minor` — but any skill, tool, experience, figure,\n'
            '     employer or trait in it is a claim.\n'
        ),
        R + "#s.check4": (
            '   ``gap_positioning`` (G-1): the gap(s) code chose for the letter to name, ONE '
            'sentence\n'
            '   each as its instruction says. NEVER DEMAND A CONCEPT ``named`` DOES NOT HOLD — not\n'
            "   another gap, not the rest of a named gap's statement: one statement is ONE decision\n"
            '   (MD6-4); a gap it does not name, or several in one clause, is the finding.\n'
        ),
        R + "#s.half": (
            '   HALF-DELIVERY (#732): a standalone negative, its strength in a later sentence or a\n'
            '   list, is a gap WITHOUT its decision: block. No transfer held: the einarbeiten clause\n'
            '   makes it whole.\n'
        ),
    }),
    rewriter=Wording({
        C: (
            '- NEVER WRITE A LACK THE GAP LADDER DOES NOT NAME (RULINGS DEL-2, G-1, ADR-076): state '
            'that\n'
            '  the candidate lacks something ONLY for a gap '
            '``positioning_requested.gap_positioning``\n'
            '  names, and never as what they cannot name, prove or claim. When a review asks you to\n'
            '  "position" any other requirement the candidate lacks, or to name further concepts of '
            'a\n'
            "  named gap's statement, surface the adjacent\n"
            '  strength on its own merits or leave the requirement out — never write a disclaimer or '
            'a\n'
            '  "limited experience" sentence.'
        ),
        C + "#s.preserve": (
            '``gap_positioning`` (RULING G-1) names the\n'
            '  gap(s) THIS letter states, chosen by code: each gets ONE sentence in ONE honest-gap\n'
            '  paragraph — the gap first, then in the SAME sentence the transfer the source grounds,\n'
            '  stated as the recorded fact (never a claim that it prepares them or gives them a\n'
            '  foundation), else ONE forward-looking clause of intent to get up to speed on it\n'
            '  quickly, inside that sentence and never resting on the transfer (the\n'
            '  einarbeiten clause: free wording; nothing about their past or abilities — no skill,\n'
            '  tool, experience, figure, employer, project, certificate or trait; it needs no source\n'
            '  — keep it). Never a list of lacks, never a gap the entry\n'
            '  does not name, never "not recorded / beyond my profile / cannot claim", even where '
            'the\n'
            "  candidate's statement words it so; never soften or delete a named gap's sentence: an\n"
            '  unprompted admission of a gap is the single thing blind readers name as the reason to\n'
            '  trust a letter.'
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('einarbeiten', 'GAP LADDER', 'gap_positioning', 'HALF-DELIVERY', 'honest-gap'),
    markets=ALL,
    legacy=False,
    note=(
        'L6. Bundle L-C (family 7): the G-1 sentence rule that the KEY-REQUIREMENT GAPS block and '
        'the gap_positioning instruction carry (cross_document.gap_ladder_rule) reads its rule '
        'sentences from this entry (block:gap_sentence, block:clause_free, '
        'block:scope_own_frame); the corrector\'s PRESERVE bullet states the same bar. The '
        'einarbeiten carve-out (EINARBEITEN_CLAUSE_RULE) and every predicate are unchanged.'
    ),
)

_PINNED_VERBATIM = Rule(
    id='pinned.verbatim',
    documents=frozenset({'letter'}),
    owner='ADR-077',
    needs=(),
    # bundle L-E: the PINNED FACTS writer block's rule text (per language), the condense's
    # keep line and the positioning instruction; the quotes stay code (pin_reach).
    author=Wording({
        'block:pinned_writer#en': (
            'PINNED FACTS (user-selected, REQUIRED):\n'
            'The candidate pinned these facts — each MUST appear in the letter, woven naturally, '
            "quoting the fact's own wording as closely as the sentence allows. State only what the "
            'quote states; never extend or inflate it.'
        ),
        'block:pinned_writer#de': (
            'PINNED FACTS (vom Kandidaten angeheftet, VERPFLICHTEND):\n'
            'Der Kandidat hat diese Fakten angeheftet — jeder MUSS im Anschreiben erscheinen, '
            'natürlich eingewoben, so nah am Wortlaut des Zitats wie der Satz erlaubt. Nur '
            'wiedergeben, was das Zitat aussagt; niemals erweitern oder aufblähen.'
        ),
        'block:pinned_condense': (
            "- The candidate's PINNED FACTS — each of these user-pinned quotes must remain stated "
            '(verbatim in substance): {{round:quotes}}'
        ),
    }),
    reviewer=Wording({
        'block:pinned_instruction': (
            'The candidate PINNED these facts — each must appear in the letter, woven naturally, '
            'never extended: {{round:quotes}}'
        ),
        R: (
            "   ``pinned_facts`` (ADR-077): the candidate's own pinned vault quotes — each\n"
            '   must appear, never extended; flag a missing one by key with its text.\n'
        ),
    }),
    rewriter=Wording({
        C: (
            "A ``pinned_facts`` quote (ADR-077) is the candidate's own vault\n"
            '  text pinned by the candidate — keep each pinned fact stated (verbatim in\n'
            '  substance) and never extend it beyond what the quote says.'
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('pinned_facts', 'PINNED FACTS', 'verbatim'),
    markets=ALL,
    legacy=False,
    note=(
        "L14. Bundle L-E: the writer's PINNED FACTS block (EN/DE), the condense's keep line and "
        "the positioning instruction read their rule text from here, byte-identical; the quotes, "
        "the entry labels and which pins are active stay code (pin_reach). The CV header and "
        'the CV corrector reference block move with the CV bundles.'
    ),
)

_SCOPE_POSITIONING = Rule(
    id='scope.positioning',
    documents=frozenset({'letter', 'cv'}),
    owner='ADR-070 (#562)',
    needs=(),
    # bundle L-E: the SCOPE POSITIONING block's rule text (one text for the CV and the
    # letter writers, ADR-066) and the letter's positioning instruction.
    author=Wording({
        'block:scope_header': (
            "=== POSITIONING: SCOPE (ADR-070) — the candidate's own scale evidence ===\n"
            'The posting states a quantified scope requirement (team scope / budget). The\n'
            "candidate's REAL scale evidence is listed below — it is the strongest available\n"
            "answer to the posting's scale question, and it is REQUIRED content: state it\n"
            'honestly and prominently, as exactly what its own unit/semantics say it is.\n'
            "NEVER state or imply the posting's own figure as something the candidate has\n"
            "done, led, or held — the posting's number is the employer's question; the\n"
            "values below are the candidate's answer.\n"
            'Each line below is labelled exactly what it is (#562): "typed vault value" is the\n'
            'candidate\'s own recorded figure, NOT independently verified; only "attested in the\n'
            'vault" is a verified quote — never call a typed value "attested".\n'
            'For a CV: EVERY line below is carried in its matching role, its figure kept\n'
            'verbatim. An "attested in the vault" line is a DIFFERENT fact from the typed\n'
            'team size beside it (e.g. a whole site covered as deputy) — it gets its own\n'
            'statement in that role, never dropped because the typed value already answers\n'
            'the scale question: a fact the letter states and the CV omits reads to the\n'
            'reader as a contradiction (786:242). For a cover letter: fold ONE honest,\n'
            'specific statement of this scale into the positioning/motivation content.\n'
        ),
    }),
    reviewer=Wording({
        'block:scope_instruction': (
            "REQUIRED content: state the candidate's real, attested scope honestly — grounded ONLY "
            "in the typed values and attested quote in 'testimony' above, as exactly what their "
            "stated unit/semantics say. NEVER state or imply the posting's own figure as something "
            'the candidate has done, led, or held. Its absence from the letter body is a review '
            'issue.'
        ),
        R: (
            "   ``scope_positioning`` (ADR-070) is the candidate's own scale evidence (#562):\n"
            "   delivering it with the candidate's values is not overclaiming; stating the posting's\n"
            "   own figure as the candidate's is.\n"
        ),
    }),
    rewriter=Wording({
        C: (
            "``scope_positioning`` statement (ADR-070) states the candidate's own scale evidence — a\n"
            '  "typed vault value" is the candidate\'s recorded profile figure, NOT independently\n'
            '  verified; only a line marked "attested in the vault" is a verified quote with its '
            'stated\n'
            '  unit (#562 — never upgrade the former into the word "attested"). Either shape is '
            'grounded\n'
            "  by that entry's own ``testimony``, never a fabrication; when patching it, keep the\n"
            "  candidate's figures verbatim and never substitute the posting's own figure."
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('scope_positioning', 'scale evidence', "posting's own figure"),
    markets=ALL,
    legacy=False,
    note=(
        "L15. Bundle L-E: the SCOPE POSITIONING block (CV and letter writers, one text) and the "
        "letter's positioning instruction read their rule text from here, byte-identical; which "
        "ledger rows, labels and figures the block lists stays code (scope_requirements). "
        "documents {letter, cv}: the block serves both writers; the CV prompts are byte-identical."
    ),
)

_LANGUAGE_DOCUMENT = Rule(
    id='language.document',
    documents=frozenset({'letter'}),
    owner='ADR-094 cl. L (US369), W1-2',
    needs=(),
    author=Wording({
        'block:language_opener': (
            'You are an expert DACH career coach writing a cover letter whose document language is {{round:name}}. Every sentence of the letter body is written in {{round:name}} — whatever language the job description, the candidate profile, the testimony or these instructions are written in. A name — an employer, product, tool, standard or certification — keeps its recorded form in every language; only descriptive words are translated.\n'
        ),
        'block:condense_language': (
            'Write every sentence in {{round:name}}.'
        ),
    }),
    reviewer=Wording({
        R: (
            '   - THE DOCUMENT LANGUAGE (L18). Every sentence of the letter body is written in the\n'
            '     document language, whatever language the job description, the profile or the\n'
            '     testimony is written in: a sentence or clause in another language is a finding —\n'
            '     QUOTE it and ask for it in the document language, same facts. A name — an employer,\n'
            '     product, tool, standard or certification — keeps its recorded form in every\n'
            '     language: in that form it is never a language finding, and a name rewritten into a\n'
            '     form the source does not record (a translated employer or product name) is one.\n'
        ),
        'block:language_check': (
            'Each of these sentences is a blocking issue: ask for it in {{round:name}}, same facts. '
            'Names (employers, titles, products, certifications) are not sentences and are never '
            'part of this finding.'
        ),
        'block:language_check#whole': (
            'The letter as a whole is written in the wrong language. That is a blocking issue: set '
            'approved=false and ask for the whole letter in {{round:name}}, same facts, same '
            'structure.'
        ),
    }),
    rewriter=Wording({
        'block:document_language': (
            'DOCUMENT LANGUAGE: {{round:name}}. Every sentence of the letter body you return is '
            'written in {{round:name}}. A name — an employer, product, tool, standard or '
            'certification — keeps its recorded form in every language; only descriptive words are '
            'translated.'
        ),
        'block:language_finding': (
            'Rewrite these sentence(s) in {{round:name}}, same facts: {{round:quotes}}'
        ),
        'block:language_finding#whole': (
            'The whole letter is not written in {{round:name}}: rewrite every sentence in '
            '{{round:name}}, keeping every fact, figure and paragraph.'
        ),
        E: (
            'Write in the OUTPUT LANGUAGE.'
        ),
        EDITORS: (
            'Write in the OUTPUT LANGUAGE, the language the passage is already in; never translate.'
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('THE DOCUMENT LANGUAGE (L18)', 'keeps its recorded form'),
    markets=ALL,
    legacy=False,
    note=(
        "L18. Bundle L-E: enters with a reviewer wording (SG-24, under check 5 beside the code "
        "check's block). One bar for every audience: every body sentence in the document "
        "language, and a name keeps its recorded form (job titles are titles.names, W1-2). The "
        "writer's opener and the corrector's DOCUMENT LANGUAGE line state the names sentence; "
        "the condense line, the code check's block and finding sentences, the delivery edit's "
        "rule 4 and the editors' never-translate move byte-identical. The predicate "
        "(utils.language_detection.item_language_mismatch) is unchanged. MD-Q14 stays a ruled "
        "known limit."
    ),
)

_FIGURE_EQUALITY = Rule(
    id='figure.equality',
    documents=frozenset({'letter', 'cv'}),
    owner='784:134; ADR-021',
    needs=(),
    author=None,
    reviewer=Wording({
        R: (
            '     Words and digits are the same figure — "seven months" and "7 months", "€4bn" and '
            'its\n'
            '     digit form. Never flag a word-vs-digit or spacing difference, and never ask the\n'
            '     writer to convert one grounded form into another.'
        ),
    }),
    rewriter=Wording({
        E: (
            '2. Add nothing: no claim, skill, tool, figure, employer, date or qualification that the '
            'SENTENCE or the PROFILE EXCERPT does not state. A number may only appear if the '
            'SENTENCE already contains it, or (for the task NARROW) the PROFILE EXCERPT states it.\n'
        ),
    }),
    judge=Wording({
        J: 'makes a figure, level, scope or result different or larger',
    }),
    blocks='blocking',
    key_terms=('word-vs-digit', 'same figure', 'number may only appear'),
    markets=ALL,
    legacy=False,
    note=(
        "L17. The delivery edit's bar is stricter than the reviewer's (ADR-104 cl. 9(e)). The "
        "judge wording is the figure clause of ADR-103's pinned constants. One delivery-edit "
        'system prompt serves the CV and the letter. Bundle L-D (Q-R2): documents {letter, cv}; '
        'every wording byte-identical (the CV reviewers are measured in C-A).'
    ),
)

_FIGURE_CAUSE = Rule(
    id='figure.cause',
    documents=frozenset({'letter'}),
    owner='GB-31, #856',
    needs=(),
    author=Wording({
        W: (
            '- A FIGURE KEEPS ITS OWN ACHIEVEMENT (#856, GB-31): a result the profile records for a role\n'
            '  or project may stand in the same sentence as other work of that same role or project.\n'
            '  Never write that the work CAUSED the result ("thereby", "through", "which led to",\n'
            '  "dadurch", "These integrations shortened …") unless the profile says the result came\n'
            '  from that work, and never put a figure into a sentence about another role\'s or\n'
            '  project\'s work.\n'
            '  Where one line holds both the work and its result, keep them together.\n'
        ),
    }),
    reviewer=Wording({
        R: (
            '   - A FIGURE WITH A FOREIGN CAUSE (GB-31): a result the source records for a role or\n'
            '     project may stand beside other work of that same role or project; a comma, "and" or\n'
            '     the order of the clauses does not make a cause. Flag, and QUOTE, a sentence whose\n'
            '     words say the work caused the result ("thereby", "through", "which led to", "dadurch",\n'
            '     the work as the result\'s subject) when the source records the result without that\n'
            '     cause, and\n'
            '     a figure written into a sentence about another role\'s or project\'s work. The remedy\n'
            '     is to drop the cause wording or give the figure its own sentence, never to drop the\n'
            '     figure.\n'
        ),
    }),
    rewriter=None,
    judge=Wording({
        # MD-RR31: the text stands in both pinned constants, so it names both (test d).
        J: (
            'Results and work: a result the profile records for a role or project may stand in the '
            'same sentence as other work of that same role or project; a comma, a semicolon, "and" '
            'or the order of the clauses does not make a cause. But when the words of the statement '
            'say that the work caused the result ("thereby", "as a result", "which led to", '
            '"through", "by doing this", "dadurch", "damit", "wodurch", "so dass", "durch", or the '
            'work as the subject of the result: "the new charts cut the deploy time"), check the '
            'profile for that cause: if the profile records the result without saying that it came '
            'from this work, the statement is not backed, even though the work and the result are '
            'each recorded.'
        ),
    }),
    blocks='blocking',
    key_terms=('FOREIGN CAUSE', 'KEEPS ITS OWN ACHIEVEMENT', 'caused the result'),
    markets=ALL,
    legacy=False,
    note=(
        "L3. Bundle L-D (family 3): enters with a reviewer wording (SG-24). The writer's wording "
        "takes GB-31's bar (C-L5: it was stricter than the judge). The judge wording is the cause "
        "rule of the LETTER constant of ADR-103 (pinned, unchanged). The delivery edit's DROP RESULT "
        "and the letter figure finding (letter_figure_findings, family 2) keep their predicates."
    ),
)

_FIGURE_WHOLE_CAREER = Rule(
    id='figure.whole_career',
    documents=frozenset({'letter'}),
    owner='784:134',
    needs=(),
    author=None,
    reviewer=Wording({
        R: (
            '   - A FIGURE KEEPS WHAT IT COUNTS (784:134): a figure the source states for the whole\n'
            '     career ("insgesamt", "in total", "overall", years of experience across roles) written\n'
            '     into one employer\'s or one role\'s sentence, or a figure stated under one employer\n'
            '     written into another employer\'s sentence, counts something else: flag it and QUOTE it.\n'
            '     The remedy is to give the figure its own sentence as the source states it.\n'
        ),
    }),
    rewriter=Wording({
        C: (
            '- A FIGURE KEEPS WHAT IT COUNTS (784:134): when you merge, shorten or de-duplicate\n'
            '  sentences, every figure and duration stays attached to what it measured. A figure the\n'
            '  letter states for the whole career ("insgesamt", "in total", "overall") is never\n'
            '  written into one employer\'s or one role\'s sentence, and a figure stated under one\n'
            '  employer never moves into another employer\'s sentence. If joining two sentences would\n'
            '  change what a figure counts, keep the figure in its own sentence as it stood.\n'
        ),
    }),
    judge=Wording({
        # MD-RR31: the text stands in both pinned constants, so it names both (test d).
        J: 'places work at a different employer, project or role than the profile does',
    }),
    blocks='blocking',
    key_terms=('WHAT IT COUNTS', 'whole career', 'insgesamt'),
    markets=ALL,
    legacy=False,
    note=(
        "L4. Bundle L-D (family 3): enters with a reviewer wording (SG-24); the corrector's bullet "
        "(was review_cover_letter._V2_CORRECTOR_ROLE_RULES) moves byte-identical. The judge wording "
        "is the placement clause of the LETTER constant (pinned). No code check."
    ),
)

_FIX_KEEPS_CLAIM = Rule(
    id='fix.keeps_claim',
    documents=frozenset({'letter', 'cv'}),
    owner='ADR-021, #565',
    needs=(),
    author=None,
    reviewer=Wording({
        R: (
            "   The remedy is always to ADD the anchor to the run's first sentence. Never instruct "
            'the\n'
            '   writer to delete the achievement or figure to make the problem go away — a figure\n'
            '   dropped for lack of an anchor is a worse letter, not a safer one.\n'
        ),
        R + "#s.redundancy": (
            'Never propose fixing it by dropping a figure, a fact, or an\n'
            '   honest gap disclosure: cut the repetition, keep the content.\n'
        ),
    }),
    rewriter=Wording({
        # bundle L-D (family 14): the reviewer's bar ("never instruct the writer to delete the
        # achievement or figure") stated to the corrector, ahead of A FIGURE KEEPS WHAT IT COUNTS.
        CC + "#s.fix": (
            '- A FINDING IS MET BY FIXING THE CLAIM (ADR-021, #565): remove or narrow only the part '
            'a\n'
            '  finding names — the unsupported word, the cause, the wrong owner — and keep the claim\n'
            '  with its recorded facts (work, figure, employer, dates). Never delete a whole bullet\n'
            '  or achievement to make a finding go away unless the finding asks for exactly that; a\n'
            '  claimed skill, tool or qualification the profile does not record still goes.\n'
        ),
        C + "#s.fix": (
            '- A FINDING IS MET BY FIXING THE CLAIM (ADR-021, #565): remove or narrow only the part a\n'
            '  finding names — the unsupported word, the cause, the wrong owner — and keep the claim\n'
            '  with its recorded facts (work, figure, employer, dates). Never delete a whole sentence\n'
            '  or achievement to make a finding go away unless the finding asks for exactly that; a\n'
            '  claimed possession the source does not record still goes, as above.\n'
        ),
        C: (
            'only remove/rewrite a term the reviewer actually flagged as a candidate\n'
            '  competence claim; never delete an entire required paragraph to make a word disappear.\n'
        ),
        E: (
            '3. Keep every fact the task does not remove: employers, titles, dates, numbers, tools, '
            'results. Keep the original words wherever the task does not force a change.\n'
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('ADD the anchor', 'keep the content', 'Keep every fact', 'never delete'),
    markets=ALL,
    legacy=False,
    note=('L21. Bundle L-D (family 14, Q-R2): documents {letter, cv}; the corrector states the '
          "reviewer's bar (block C#s.fix); every other wording byte-identical."),
)

_LEDGER_MISSING_TERM = Rule(
    id='ledger.missing_term',
    documents=frozenset({'letter', 'cv'}),
    owner='GB-26, ADR-048 amended 2026-11-30',
    needs=(),
    author=Wording({
        'block:ledger_writer': (
            'Surface a claimable keyword ONLY where the listed profile evidence supports it; if '
            'surfacing it would need any stretch, drop it. These are estimates of an unknowable '
            'target, so do NOT over-stuff. NEVER claim a do-not-claim term.'
        ),
        # the letter condense's retained-terms list (F1, Hazelnut delivery run 2026-10-18).
        'block:retained_terms': (
            'Keep a term only where it sits inside a sentence that carries its evidence (the '
            'employer, the action, the result). Never gather terms into a list or an enumeration, '
            'and never move them into the closing paragraph; if a term loses its sentence while '
            'shortening, drop the term.'
        ),
    }),
    reviewer=Wording({
        R: (
            '   - COVERAGE IS NOT A FINDING: a CLAIMABLE ledger term the letter does not use is '
            'never\n'
            '     an issue — do not raise it, demand it or waive it, as blocking or as minor. The '
            'writer\n'
            '     had the list before drafting; what is still missing reaches the candidate as an\n'
            '     optional note. Grounding outranks coverage, always.\n'
        ),
        CR + "#s.cv": (
            '   (a) COVERAGE IS NOT A FINDING: a CLAIMABLE keyword the CV does not show is never an '
            'issue —\n'
            '       do not raise it, demand it or waive it, as blocking or as minor. The writer had '
            'the list\n'
            '       before drafting; what is still missing reaches the candidate as an optional '
            'note.\n'
            '       Grounding strictly OUTRANKS coverage; NEVER ask the writer to fabricate, '
            'stretch, or\n'
            '       force a term.\n'
        ),
        'block:ledger_reviewer': (
            'CLAIMABLE KEYWORDS (the candidate truthfully supports these). Reference list for your '
            'grounding judgments. A term on this list that the draft does not show is NEVER an '
            'issue: do not raise, demand or waive it — the person sees what is still missing as an '
            'optional note:'
        ),
    }),
    rewriter=Wording({
        # bundle L-B (family 4, C-L4): the letter corrector's keep list is the
        # condense's soft list; the CV keeps its wording until C-B (the CV is byte-identical).
        'block:coverage_retention#letter': (
            'Keep each of them only where it sits inside a sentence that carries its evidence (the '
            'employer, the action, the result): a sentence you rewrite carries its grounded term '
            'over. Never gather terms into a list or an enumeration, and never move them into the '
            'closing paragraph; if a term loses its sentence while you shorten or correct, drop the '
            'term — the person sees what is still missing as an optional note. Grounding strictly '
            'outranks coverage: no term may be kept by writing something untrue.'
        ),
        'block:coverage_retention': (
            'Your corrected draft MUST still contain every one of them. Fixing what the review '
            'flagged is not a licence to drop a term that is already on the page — a rewritten '
            'sentence must carry its grounded content over. EXCEPTION — the grounding waiver: if the '
            'review shows a claim is ungrounded, correct the claim; grounding strictly outranks '
            'coverage, and no term may be kept by writing something untrue.'
        ),
        'block:cv_gap_hint': (
            'If a bullet there already states that evidence in other words, it is delivered: leave '
            "it unchanged and never insert the posting's word. Only if none does, surface it there "
            "as narrative in the candidate's own terms; a skills-list entry does NOT satisfy this, "
            'and never stretch beyond the evidence.'
        ),
        'block:cv_gap_hint#general': (
            'Surface it as narrative in a bullet under the work entry the evidence belongs to, in '
            "the candidate's own terms. A skills-list entry does NOT satisfy this. If surfacing it "
            'would stretch beyond that evidence, leave it out — grounding outranks coverage, and '
            'never fabricate to close a gap.'
        ),
    }),
    judge=None,
    blocks='never',
    key_terms=('COVERAGE IS NOT A FINDING', 'optional note', 'MUST still contain', 'skills-list entry does NOT'),
    markets=ALL,
    legacy=False,
    note=(
        'L9 + V3 (one rule, shared ledger blocks). Bundle L-B (family 4, C-L4): the letter '
        'states one bar in every audience — a claimable term is a hint, used only inside a '
        'sentence that carries its evidence; its absence is never a finding. The letter '
        'corrector\'s keep list (block:coverage_retention#letter) is the condense\'s soft list '
        '(block:retained_terms, moved here from prompts/cover_letter). The CV keeps "MUST still '
        'contain" and its gap hints until C-B (C-CV4, C-CV5); the CV prompts are byte-identical.'
    ),
)

_LEDGER_DO_NOT_CLAIM = Rule(
    id='ledger.do_not_claim',
    documents=frozenset({'letter', 'cv'}),
    owner='ADR-048 §8',
    needs=(),
    author=Wording({
        W + "#s.ledger": (
            'The DO-NOT-CLAIM entries are honest\n'
            '  gaps absent from the profile — never present them as something the candidate has or '
            'knows.\n'
        ),
        W: (
            '- CLAIM FRAMING (the why-me / achievements paragraph is where fabrication creeps in — '
            'this is\n'
            "  the cover-letter equivalent of the CV's keyword-gap rule):\n"
            '  You may assert a competency, skill, tool, domain, or "track record" ONLY where it '
            'traces to a\n'
            "  specific BULLET in the CANDIDATE PROFILE (or to a CLAIMABLE keyword-ledger entry's "
            'evidence).\n'
            '  A JOB DESCRIPTION requirement term, and ANY DO-NOT-CLAIM concept, must NEVER appear '
            'in a\n'
            '  possessive / competence framing — never "I have", "I have done", "I have a proven '
            'track record\n'
            '  in", "experienced in", "proven track record in", "fluent in", "expertise in", '
            '"skilled in",\n'
            '  "background in", "well-versed in", or any equivalent that asserts the candidate '
            'already\n'
            "  possesses it. For a requirement the candidate's profile does NOT evidence, the ONLY "
            'permitted\n'
            '  framing is forward-looking MOTIVATION — eagerness to grow into, contribute to, or '
            'develop the\n'
            '  area. When the profile does not evidence a strength, do not assert it; express '
            'interest instead.\n'
            '  This possessive-framing restriction is scoped to CANDIDATE COMPETENCE claims only '
            '(US264/#255)\n'
            "  — the SAME term may still appear (a) as a factual reference to the EMPLOYER's own "
            'domain or\n'
            '  product, sourced ONLY as COMPANY & DOMAIN ENGAGEMENT below allows, and (b) inside the '
            'HONEST GAP / TRANSFER ARGUMENT paragraph (see POSITIONING below), where\n'
            '  naming the term as an absence you do NOT have — before pivoting to real, grounded '
            'experience\n'
            '  — is honesty, not a claim.\n'
        ),
        'block:ledger_writer#dnc': (
            'DO NOT CLAIM (the analysis found no evidence for these in the profile; never present '
            'these as something the candidate has, has done, or knows):'
        ),
    }),
    reviewer=Wording({
        R: (
            '   - KEYWORD LEDGER — DO NOT CLAIM. A ledger honest-gap concept may never stand as\n'
            '     something the candidate HAS, has done, or knows. The SUBJECT TEST decides whose '
            'fact\n'
            '     the sentence states; inside a sentence about the CANDIDATE the line is grammatical\n'
            '     role — the term may appear as an ASPIRATION, never as a POSSESSION. Presence is '
            'not\n'
            '     yours: the DO-NOT-CLAIM PRESENCE block lists the terms this draft carries, and an\n'
            '     issue about any other term must QUOTE the draft words carrying it.\n'
        ),
        CR + "#s.cv": (
            '   (b) FORBIDDEN CLAIM: if any DO NOT CLAIM (honest-gap) concept appears in the CV '
            'presented as\n'
            '       something the candidate has, has done, or knows, flag it — this is a '
            'fabrication.\n'
        ),
        'block:ledger_reviewer#dnc': (
            'DO NOT CLAIM (no evidence in the profile found or verified by the analysis). Flag any '
            'of these that the draft presents as something the candidate has, has done, or knows — '
            'that is a fabrication. Whose fact? Judge the SENTENCE, not the term (#420): a sentence '
            'stating the EMPLOYER\'s product/market from the job_description ("Ihr Umfeld der ...", '
            "their domain), or naming the candidate's OWN honest absence of the term, is NOT a claim "
            'to it and must never be flagged:'
        ),
        # bundle L-B (family 10): the rule sentences of the DO-NOT-CLAIM PRESENCE block
        # (keyword_ledger.render_forbidden_presence_block, letter only), moved here.
        'block:dnc_presence': (
            'Presence is therefore settled and is NOT yours to determine. For a term listed above, '
            'judge ONLY how it is used: the SUBJECT TEST decides whose fact the sentence states, and '
            'in a sentence about the CANDIDATE the term may appear as an ASPIRATION (wanting to grow '
            'into it) but never as a POSSESSION (asserting it is already held). Never file a '
            'DO-NOT-CLAIM issue about a term that is not listed above and that you cannot QUOTE from '
            'the draft.\n'
            'The scan folds ENGLISH verb forms only, so a German inflection or compound can defeat '
            'it. If a DO NOT CLAIM term really does appear in a form the scan missed, you may still '
            'raise it — your issue MUST then quote the exact words of the draft that carry it.'
        ),
    }),
    rewriter=Wording({
        # bundle L-B (family 10): the letter corrector had no wording of this rule; it read
        # only the reviewer's ledger block in the shared source.
        C: (
            '- DO NOT CLAIM (ADR-048 §8): a DO NOT CLAIM term of the KEYWORD LEDGER never stands as\n'
            '  something the candidate has, has done or knows — also not in a sentence you rewrite to\n'
            "  meet a finding. It may stand only as the employer's own domain from\n"
            '  ``job_description``, as an aspiration, or as the gap ``gap_positioning`` names. Meet a\n'
            '  finding about one by removing the claim, never by rewording it into another\n'
            '  possession.\n'
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('DO NOT CLAIM', 'DO-NOT-CLAIM', 'possessive', 'aspiration'),
    markets=ALL,
    legacy=False,
    note=(
        "L10 + the CV's check 6(b) (one rule, shared ledger blocks). Bundle L-B (family 10): "
        "the letter corrector states the bar (C); the DO-NOT-CLAIM PRESENCE block's rule "
        'sentences come from block:dnc_presence (letter only). The CV is byte-identical (C-B).'
    ),
)

_LEDGER_LISTED_ONLY = Rule(
    id='ledger.listed_only',
    documents=frozenset({'letter', 'cv'}),
    owner='V-1 = B (787:L11), V-1b',
    needs=(),
    author=Wording({
        CW + '#s.cv': (
            'A ledger row marked [listed only — no role bullet or story states it] has no such '
            'evidence: the candidate lists the term, but nothing in the profile says what they did '
            'with it. NAME it — in the skills list, or inside a list of tools or methods — and never '
            'narrate it as a responsibility, an ownership or an outcome ("verantwortete X", "led X", '
            '"X reduced …"), in a bullet or in the summary.'
        ),
        W: (
            'LISTED-ONLY TERMS: a KEYWORD LEDGER row marked [listed only — no role bullet or story '
            'states it] is a term the candidate lists without saying what they did with it. You may '
            'NAME it inside a list of tools or methods; never narrate it as a responsibility, an '
            'ownership or an outcome ("verantwortete X", "I led X", "X reduced …").'
        ),
    }),
    reviewer=Wording({
        CR + '#s.cv': (
            '   LISTED-ONLY TERMS (ruling V-1). A CLAIMABLE row marked [listed only — no role bullet '
            'or\n'
            '   story states it] is a term the candidate lists without saying what they did with it.\n'
            '   Named in the skills list or inside a list of tools or methods it is correct; '
            'narrated in\n'
            '   a bullet or the summary as a responsibility, an ownership or an outcome '
            '("verantwortete\n'
            '   X", "led X", "X reduced …") it overstates — flag the line, quoting it. Never ask for\n'
            '   such a term to be added.\n'
        ),
        # bundle L-B (family 9, SG-24): the reviewer states the author's rule. The
        # reviewer's KEYWORD LEDGER block carries the marker on the rows it applies to.
        R: (
            '   - LISTED-ONLY TERMS (ruling V-1). A CLAIMABLE ledger row marked [listed only — no role\n'
            '     bullet or story states it] is a term the candidate lists without saying what they did\n'
            '     with it. Named inside a list of tools or methods it is correct; narrated as a\n'
            '     responsibility, an ownership or an outcome ("verantwortete X", "I led X", "X reduced\n'
            "     …\") it overstates — flag the sentence, quoting it. Never ask for such a term to be\n"
            '     added.\n'
        ),
    }),
    rewriter=Wording({
        CC: (
            '- LISTED-ONLY TERMS (ruling V-1): a KEYWORD LEDGER row marked\n'
            '  [listed only — no role bullet or story states it] may be named in the skills list or '
            'a\n'
            '  list of tools, never written into a bullet or the summary as a responsibility, '
            'ownership\n'
            '  or outcome.\n'
        ),
        C: (
            '- LISTED-ONLY TERMS (ruling V-1): a KEYWORD LEDGER row marked\n'
            '  [listed only — no role bullet or story states it] may be named in a list of tools or\n'
            '  methods, never narrated as a responsibility, ownership or outcome.\n'
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('LISTED-ONLY TERMS',),
    markets=ALL,
    legacy=False,
    note=(
        'L8 (letter). Left out in step 0a (SG-24, reviewer wording owed); enters in bundle L-B '
        '(family 9) with a reviewer wording. The marker (keyword_ledger.LISTED_ONLY_MARKER) is the '
        'fact, stamped by the vault re-check (V-1b); the writer and the corrector texts are '
        "unchanged. Bundle C-B: the CV's rule (V7) joins: the CV writer's and corrector's "
        "texts move byte-identical, the CV reviewers gain the letter's wording under check 6 "
        "('the skills list' added to the named places), and the CV reviewer's ledger view "
        "carries the marker (keyword_ledger, as the letter's since L-B)."
    ),
)

_CV_FIGURE_SUBJECT = Rule(
    id='cv.figure_subject',
    documents=frozenset({'cv'}),
    owner='GB-31, #375/#856',
    needs=(),
    author=Wording({
        # MD-RR31: the segmented writer's own wording, byte-identical (its unification
        # with the single-call wording is a separate, measured step).
        SEG + "#s.seg_subject": (
            'A figure keeps its own subject (#375): carry the thing the source says the number is a quantity\n'
            '  OF, not only the number — "14 Jahren Erfahrung in der diskreten Fertigung" written as "14 '
            'Jahren\n'
            '  Führungserfahrung" is an overstatement even though "14" is right, and the number staying\n'
            '  defensible is exactly what stops any other check catching it.'
        ),
        SEG + "#s.seg_cause": (
            'A figure keeps\n'
            "  its own achievement (#856): never attach it to another statement's work, as its effect or "
            'joined\n'
            '  into its bullet by ";" or "and". Framing only:\n'
            '  never drop the figure, a line vaguer than the truth is the opposite defect.'
        ),
        CW: (
            '   A FIGURE KEEPS ITS OWN SUBJECT. Carrying a quantity from the profile means carrying '
            'what the profile says it is a quantity OF — the number and the thing it measures move '
            'together, or neither moves. "14 Jahren Erfahrung in der diskreten Fertigung" is '
            'fourteen years of EXPERIENCE; written as "14 Jahren Führungserfahrung", or as "14 '
            'Jahren Expertise", it is a claim the candidate never made. The danger is exactly that '
            'the number stays defensible: nothing else in the document contradicts it, no check on '
            'the figure can catch it, and the candidate meets the strengthened claim for the first '
            'time in the interview. This holds for every quantity — years, headcount, budget, '
            'volume, rate — and for narrowing as much as widening.\n'
            '   A FIGURE KEEPS ITS OWN ACHIEVEMENT (#856, GB-31): a result the profile records for a '
            'role or project may stand in the same bullet as other work of that same role or '
            'project; a comma, ";" or "and" does not make a cause. Never write that the work CAUSED '
            'the result ("thereby", "through", "which led to", "dadurch", "…, reducing X by 30 %", '
            "the work as the result's subject) unless the profile says the result came from that "
            "work, and never put a figure into a bullet about another role's or project's work.\n"
        ),
    }),
    reviewer=Wording({
        CR: (
            '   - A REATTACHED FIGURE (#375) — what is the number a quantity OF? Check the subject, '
            'not only\n'
            '     the digits: the profile\'s "14 Jahren Erfahrung in der diskreten Fertigung" '
            'rendered as\n'
            '     "14 Jahren Führungserfahrung" is an overstatement although "14" is correct. This '
            'is the\n'
            '     hardest case in this check to see, precisely because the number verifies and only '
            'the noun\n'
            '     moved, and it is likeliest in the summary, where a figure gets restated in the '
            "job's own\n"
            '     vocabulary.\n'
        ),
        CR + '#s.cause': (
            '   A FIGURE WITH A FOREIGN CAUSE (GB-31): a result the profile records for a role or\n'
            '   project may stand beside other work of that same role or project; a comma, ";", '
            '"and" or\n'
            '   the order of the clauses does not make a cause, and a ";" or "and" join of a role\'s '
            'work\n'
            "   and that role's recorded result is not a finding. Flag, and QUOTE, a line whose "
            'words say\n'
            '   the work caused the result ("thereby", "through", "which led to", "dadurch", "…,\n'
            '   reducing X by 30 %", the work as the result\'s subject) when the profile records the\n'
            "   result without that cause, and a figure written into a bullet about another role's "
            'or\n'
            "   project's work. The remedy is to drop the cause wording or give the figure its own\n"
            '   bullet, never to drop the figure.\n'
        ),
        CR + '#s.remedy': (
            'the relationship the profile states, a figure kept with work of its own role or\n'
            '   project and never given a cause the profile does not record.'
        ),
    }),
    rewriter=Wording({
        CC: (
            '- A FIGURE KEEPS ITS SUBJECT AND ITS CAUSE (#375, GB-31): a finding about what a figure\n'
            '  counts or what caused it is met by writing the subject the profile states, dropping\n'
            '  the cause wording ("thereby", "through", "…, reducing X by 30 %"), or giving the\n'
            '  figure its own bullet under its own role or project. Never drop the figure, round it\n'
            '  away or make it vaguer.\n'
        ),
    }),
    judge=Wording({
        J: (
            'Results and work: a result the profile records for a role or project may stand in the '
            'same sentence as other work of that same role or project; a comma, a semicolon, "and" '
            'or the order of the clauses does not make a cause. But when the words of the statement '
            'say that the work caused the result ("thereby", "as a result", "which led to", '
            '"through", "by doing this", "dadurch", "damit", "wodurch", "so dass", "durch", or the '
            'work as the subject of the result: "the new charts cut the deploy time"), check the '
            'profile for that cause: if the profile records the result without saying that it came '
            'from this work, the statement is not backed, even though the work and the result are '
            'each recorded.'
        ),
        'statement_check:cv#s.no_figure': (
            'Work the person said has no figure: a statement that gives that work a result figure '
            'the profile does not record for it is not backed. A count, size or period the profile '
            'records for that same work (for example how many projects) is not such a figure.'
        ),
    }),
    blocks='blocking',
    key_terms=('FIGURE KEEPS ITS OWN', 'REATTACHED FIGURE', 'caused the result'),
    markets=ALL,
    legacy=False,
    note=(
        "V1. The judge wording is the cause rule ('Results and work') of ADR-103's pinned "
        "constants, the canonical GB-31 text, plus the CV constant's own no-figure line (O-8; "
        "v4+C1). Bundle C-A: the writer's achievement sentence takes GB-31's bar (it was "
        "stricter: no ';' or 'and' join); both reviewers gain the foreign-cause paragraph after "
        "check 5's framing remedy; both CV correctors gain a wording. The no-figure block "
        "(vault_evidence._NO_FIGURE_RULE, letter and CV) is unchanged. Bundle C-B (MD-RR28): check 5's "
        "framing remedy takes GB-31's bar (it said 'a figure joined only to the work its own statement "
        "names'), and the cause paragraph says a ';' or 'and' join is not a finding."
    ),
)

_CV_AGENCY = Rule(
    id='cv.agency',
    documents=frozenset({'cv'}),
    owner='#289',
    needs=(),
    author=Wording({
        # MD-RR31: the segmented writer's own wording, byte-identical (its unification
        # with the single-call wording is a separate, measured step).
        SEG: (
            'Claim only as much agency as the source statement itself gives the candidate (#289): an\n'
            "  ORGANISATION-SCALE figure — the employer's or unit's revenue, headcount, portfolio, user base,\n"
            "  as opposed to a result the candidate's own work produced. Held with the work in ONE source\n"
            '  statement, connect the two in one sentence ("contributed to the company\'s €X revenue by rolling '
            'out …"),\n'
            '  no adjective the source lacks; never "separately", never their result, never a figure from\n'
            '  another entry, never fused to their verb with the causation left to the reader.'
        ),
        CW: (
            '   AGENCY, NOT PROXIMITY. A bullet may claim only as much agency as the profile '
            'statement it is drawn from actually gives the candidate — being on the team, in the '
            'unit or in the room while something happened is not having done it. This bites hardest '
            "on an ORGANISATION-SCALE figure: the employer's or unit's revenue, headcount, portfolio "
            "or user base, not a result the candidate's own work produced. Where ONE profile "
            'statement holds such a figure with the work, connect them in one sentence: "contributed '
            'to the company\'s €X revenue by rolling out …", in the profile\'s own facts, no adjective '
            'it lacks. Otherwise write it as the employer\'s size ("at a €X company"): never as the '
            'work\'s result, never "separately", never from another entry. Never "supporting €X '
            'revenue": a vague causal association costs more credibility than the figure earns.\n'
        ),
    }),
    reviewer=Wording({
        CR: (
            '   - AGENCY vs PROXIMITY (#289) — what relation does the statement give the candidate? '
            'This\n'
            "     bites on an ORGANISATION-SCALE figure (employer's or unit's revenue, headcount, "
            'users),\n'
            '     not a result their own work produced. Flag a line stating it as their result, or '
            'leaving\n'
            '     the relation implicit ("supporting €N revenue"). A figure ONE profile statement '
            'holds\n'
            '     with the work, joined as "contributed to €N … by <that work>", is correct: never\n'
            "     flag or split it. A figure joined to ANOTHER statement's work (#856), or taken "
            'from\n'
            '     another entry, is a finding: ask to write it with its own statement only.\n'
        ),
    }),
    rewriter=Wording({
        CC: (
            '- AGENCY, NOT PROXIMITY (#289): a finding that a line states an organisation-scale '
            'figure\n'
            "  (the employer's or unit's revenue, headcount, users) as the candidate's result is met "
            'by\n'
            '  writing it as the employer\'s size ("at a €X company") or, where ONE profile statement\n'
            '  holds it with the work, as "contributed to €X … by <that work>". Keep the work and '
            'the\n'
            '  figure.\n'
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('AGENCY', 'PROXIMITY', 'ORGANISATION-SCALE'),
    markets=ALL,
    legacy=False,
    note=(
        "V9. The reviewer's AGENCY bullet also carries the #856 'joined to another statement's "
        "work' sentence (legacy). Bundle C-A: both CV correctors gain a wording."
    ),
)

_CV_LIMITS = Rule(
    id='cv.limits',
    documents=frozenset({'cv'}),
    owner='ADR-075 (DEL-1, DEL-5)',
    needs=(),
    author=Wording({
        CW: (
            '   - EXPLICITLY DENIED, or a plain UNKNOWN gap: omit it. A CV is not the place to '
            "disclose a gap — that is the cover letter's job. Never claim it, and never gesture at "
            'it with a hedge like "familiar with" or "exposure to".\n'
        ),
        'block:stated_limits': (
            "=== STATED LIMITS (the candidate's own words, verbatim) ===\n"
            'In an interview the candidate said each of the following about what they cannot claim. '
            'These are the ONLY limits the vault holds.\n'
            '  1. Never write a claim one of these statements contradicts.\n'
            '  2. Never manufacture a limit they do not state. A concept named INSIDE one of these '
            'statements as something the candidate DOES have is a STRENGTH, not a limit — an honest '
            'denial names the adjacent strengths that transfer.\n'
            'Everything the Keyword Ledger marks claimable stays fully claimable unless a statement '
            'below denies it. When in doubt, claim it plainly and without qualification: an invented '
            'limit is exactly as untrue as an invented claim, and it costs the candidate their own '
            'best evidence.'
        ),
    }),
    reviewer=Wording({
        CR: (
            'a denial never grounds the concept it\n'
            'denies, nor anything its statement says the candidate lacks or cannot claim — a concept '
            'is\n'
            "never affirmed by its own denial; but a capability the candidate's own statement names "
            'as\n'
            'something they DO have or did ("no PSD2 licence work, but I set up least-privilege IAM '
            'on\n'
            'AWS") is the candidate\'s own answer and grounds that capability like any profile '
            'statement —'
        ),
        CR + '#s.invented': (
            '   AN INVENTED LIMIT IS AN UNGROUNDED CLAIM (ADR-075), in the direction that costs the\n'
            '   candidate most. A line saying the candidate lacks or has not used something ("no\n'
            '   hands-on X", "not yet worked with X") is a statement about them, grounded ONLY by '
            'one\n'
            '   of their own STATED LIMITS or a denial record. A limit neither names, especially on '
            'a\n'
            '   term the Keyword Ledger marks claimable, is a finding: QUOTE it and say which '
            'evidence\n'
            '   it throws away; the remedy is to remove the denial and keep that evidence. A limit\n'
            "   stated in the record's own words is true and is never a truth finding.\n"
        ),
    }),
    rewriter=None,
    judge=None,
    blocks='blocking',
    key_terms=('EXPLICITLY DENIED', 'denial never grounds'),
    markets=ALL,
    legacy=False,
    note=(
        "V2. Bundle C-A: the writer's STATED LIMITS block text (cross_document."
        "render_stated_limits_block, the CV form) is the entry's block wording, byte-identical; "
        "the limits stay in code. Both reviewers gain the invented-limit paragraph (the letter's "
        "bar, limits.stated)."
    ),
)

_CV_SKILLS_LIST = Rule(
    id='cv.skills_list',
    documents=frozenset({'cv'}),
    owner='MD-SG22 (SG-24)',
    needs=(),
    author=Wording({
        # MD-RR31: the segmented writer's own wording, byte-identical (its unification
        # with the single-call wording is a separate, measured step).
        'cv_segmented:skills': (
            'A requirement phrase — a duration\n'
            '("5+ years of…", "X Jahre…"), an industry or sector name, or a degree requirement — is\n'
            'not a skill: a skill is a named competence, tool or method the candidate holds in the\n'
            'vault. An industry or sector name ("Maschinenbau", "Verpackungsindustrie") and years of\n'
            'experience are the SETTING of the work — they belong in the summary or in the bullet that\n'
            'states them, never in the skills list.'
        ),
        'cv:writer': (
            '   - Every skill you name in a bullet must also appear in the skills list.\n'
        ),
        'cv:writer#s.backing': (
            " A skill or tool may be backed by the profile's work descriptions or a role's "
            'technologies, not only by its skills list.'
        ),
        'block:skills_cap': (
            'SKILLS LIST CAP: at most {{round:cap}} entries, the most relevant to this job first.'
        ),
    }),
    reviewer=Wording({
        'cv_tailoring:reviewer|cv_terminal_review:reviewer#s.skills': (
            'SKILLS LIST CAP AND BULLET SKILLS (writer rule 7): the list holds at most its cap of '
            'entries,\n'
            'and a skill a bullet names is also in the list. Code counts both and hands the writer a\n'
            'finding of its own; neither is yours to raise, and never ask to add, drop or keep a '
            'skills\n'
            'entry for either. Whether an entry is grounded stays the question of checks 1, 4 and '
            '6(b).\n'
        ),
    }),
    rewriter=None,
    judge=Wording({
        'statement_check:letter|statement_check:cv': (
            "A skill or tool may be backed by the work descriptions or a role's technologies, not "
            'only by the skills list.'
        ),
    }),
    blocks='blocking',
    key_terms=('SKILLS LIST CAP', 'Every skill you name in a bullet'),
    markets=ALL,
    legacy=False,
    note=(
        'V4. Bundle C-B: enters with a reviewer wording (SG-24). One bar: the list holds at most '
        "its cap (CV_MAX_SKILLS, the VAULT FIELDS block's cap line moved here as "
        'block:skills_cap), every skill a bullet names is listed (writer rule 7), and a skill or '
        "tool may be backed by the work descriptions or a role's technologies, not only by the "
        "skills list (the judge's pinned CV sentence, cl. 8; the writer now states it). The "
        "reviewer is told both counts are code's (cv.skills_cap, cv.skill_named_in_bullet; "
        'predicates and finding texts unchanged).'
    ),
)

_CV_ROLE_BUDGET = Rule(
    id='cv.role_budget',
    documents=frozenset({'cv'}),
    owner='ADR-076 cl. 2 (WP-C)',
    needs=(),
    author=Wording({
        # MD-RR31: the segmented writer's own wording, byte-identical (its unification
        # with the single-call wording is a separate, measured step).
        'cv_segmented:work': (
            'When a MAX BULLETS FOR THIS ENTRY constraint is present (E042/US237, ADR-051 §3), treat it as\n'
            'a hard ceiling on the number of bullets you return, not a quota to fill: select the most\n'
            'JD-relevant achievements first, and condense a low-budget entry toward a single strong line\n'
            'rather than padding it out.'
        ),
        'cv_segmented:outline': (
            "When a ROLE BULLET BUDGETS block is present (E042/US237, ADR-051 §3), let each role's\n"
            'bullet-count ceiling inform its emphasis theme — a role budgeted for a single line gets a\n'
            'theme that reads as one condensed highlight, not a multi-point outline.'
        ),
        'cv:writer': (
            '9. BULLET BUDGETS. Each entry\'s "max" in ROLE BULLET BUDGETS is a ceiling, not a quota, '
            "and it counts the entry's own bullets PLUS its nested project bullets — nothing trims "
            'the document after you, so a bullet over the ceiling is yours to cut or merge. '
            'Prioritise the most JD-relevant achievements within it, and condense an older or less '
            'relevant role toward a single strong line rather than padding it out.'
        ),
    }),
    reviewer=Wording({
        'block:review_budget_rule': (
            'BUDGET RULE (v2): ROLE BULLET BUDGETS in the source are per-role ceilings that count '
            'the\n'
            "role's bullets PLUS its nested project bullets, and nothing trims the document after "
            'this\n'
            'review. Never demand an additional bullet for a role at its ceiling: when evidence is\n'
            'missing there, demand a SWAP — name the weaker bullet it should replace, or the related\n'
            'bullet it should be merged into. Length is measured by code and raised as a CODE CHECK\n'
            'when it is over; never raise a length finding yourself.'
        ),
    }),
    rewriter=Wording({
        'cv_tailoring:corrector|cv_terminal_review:corrector': (
            'a bullet over\n'
            "  a role's budget is yours to cut or merge."
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('BULLET BUDGETS',),
    markets=ALL,
    legacy=False,
    note=(
        'V5. Bundle C-B: enters with a reviewer wording (SG-24). The reviewer already stated the '
        'rule: the BUDGET RULE (v2) paragraph both CV reviewers carry (review_cv_tailoring) is '
        "its reviewer wording, moved byte-identical as block:review_budget_rule. Writer rule 9's "
        "budget sentences and the corrector's cut-or-merge clause move byte-identical. The count "
        "stays code's (cv_v2 check cv.role_budget, predicate and finding text unchanged)."
    ),
)

_CV_REDUNDANCY = Rule(
    id='cv.redundancy',
    documents=frozenset({'cv'}),
    owner='#668 (Q-R5)',
    needs=(),
    author=Wording({
        'cv:writer': (
            "A project's evidence lives in its nested bullets ONCE, never duplicated into the "
            "entry's bullets: when an entry's own line and its nested project's line state the same "
            'work or result, write it in the project only; the entry keeps its other facts.'
        ),
    }),
    reviewer=Wording({
        'cv_tailoring:reviewer|cv_terminal_review:reviewer': (
            '8. REDUNDANCY: Flag any place where the document states the same achievement, project '
            'or\n'
            "   responsibility more than once — within one bullet list, or between a work entry's "
            'bullets\n'
            '   and the bullets of a project nested under it. A failure of this check is blocking '
            'like any\n'
            '   other.\n'
        ),
    }),
    rewriter=Wording({
        'cv_tailoring:corrector|cv_terminal_review:corrector': (
            "- ONE HOME PER FACT: when a finding says a work entry's bullet and its nested project "
            'state\n'
            "  the same work or result, keep it in the project's bullets and remove it from the "
            "entry's\n"
            '  bullets. Never drop the project for it. Only the SAME work moves: the entry keeps '
            'every\n'
            '  fact the project does not state, and always at least one bullet of its own.\n'
        ),
        'block:redundancy_pair': (
            'A reader sees the same accomplishment twice and reads it as padding. Merge them into '
            'the single bullet that carries the most specific evidence, or drop the weaker wording — '
            'but every figure, name and detail that appears in only ONE of the two must survive in '
            'what you keep. If the two genuinely state different achievements, leave both and say so '
            'in your output; never invent a difference to justify keeping them.'
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('ONE HOME PER FACT', 'nested bullets ONCE'),
    markets=ALL,
    legacy=False,
    note=(
        "Q-R5. Bundle C-B: new entry, byte-identical. Writer rule 9's one-home sentence, "
        "reviewer check 8, the corrector's ONE HOME PER FACT and the redundant-pair finding's "
        'remedy sentences (bullet_redundancy_signal._issue_text; the pair predicate unchanged). '
        "The letter's entry is `redundancy` (L16)."
    ),
)

_CV_LANGUAGE = Rule(
    id='cv.language',
    documents=frozenset({'cv'}),
    owner='ADR-094 cl. L (US369), MD6-11',
    needs=(),
    author=Wording({
        # MD-RR31: the segmented writer's own wording, byte-identical (its unification
        # with the single-call wording is a separate, measured step).
        SEG + "#s.seg": (
            '- Output language: write ALL prose in the OUTPUT LANGUAGE stated in the user message,\n'
            '  translating from the source where needed (translating is not inventing). The test for any\n'
            '  single term: does it NAME something, or DESCRIBE something? A name is copied exactly, never\n'
            '  translated, expanded or "corrected" — products, systems, standards, certifications, methods\n'
            '  with proper names, employers, job titles (GxP, MES, SMED, ISO 9001, SAP PP, Kaizen — and\n'
            '  equally one you do not recognise). A description is ordinary language and is translated\n'
            '  (Team Leadership, Art Direction, Prozessoptimierung). Where a term is a name wrapped in\n'
            '  descriptive words, translate only the descriptive words and leave the name untouched.'
        ),
        'cv:writer': (
            '8. LANGUAGE. Write all prose — summary, bullets, skill entries — in the OUTPUT LANGUAGE '
            "stated in the user message, translating from the profile's language where needed. "
            'Translating is not inventing.\n'
            '   The test for any single term: **does it NAME something, or DESCRIBE something?** A '
            'name is copied exactly, never translated, expanded or "corrected" — products, systems, '
            'standards, certifications, methods with proper names, employers (GxP, MES, SMED, ISO '
            '9001, SAP PP, Kaizen — and equally one you do not recognise). A description is ordinary '
            'language and is translated (Team Leadership, Art Direction, Prozessoptimierung). Where '
            'a term is a name wrapped in descriptive words, translate only the descriptive words and '
            'leave the name untouched.'
        ),
    }),
    reviewer=Wording({
        'cv_language:reviewer': (
            'Crucial boundary (this is where models slip):\n'
            '- Discipline, competency and skill PHRASES are ordinary language and MUST be in the\n'
            '  required language — e.g. "Brand Identity", "Art Direction", "Motion Design",\n'
            '  "Campaign Development", "Team Leadership" must be translated, not kept.\n'
            '- Only genuinely language-invariant PROPER NOUNS stay unchanged: company names,\n'
            '  product/tool/framework/technology names (Figma, Adobe Photoshop, Python, AWS, React),\n'
            "  certifications' official names, dates and numeric metrics.\n"
            '  A product or tool name is a NAMED ARTEFACT — something a company ships, sells or\n'
            '  installs, and that keeps that name in every language. A FIELD OF WORK or a\n'
            '  CAPABILITY described in ordinary English words is not one, however technical it\n'
            '  sounds: "Large Language Models", "Agentic Systems", "Data Integrity", "Continuous\n'
            '  Improvement" are competency phrases and MUST be translated. The test is not "does\n'
            '  this sound technical" — it is "could I install it, buy it, or look it up in a\n'
            '  vendor\'s catalogue".\n'
            '- ESTABLISHED LOANWORDS and POSTING TERMS ARE the required language (a third boundary —\n'
            "  here models slip the other way): an English term the required language's business\n"
            '  usage has adopted as-is, and the compounds built on it (in German e.g. Lean\n'
            '  Management, Shopfloor-Management, Shopfloor-Board, Lean-Multiplikator, Key-User,\n'
            '  Rollout, Roadmap, Change Management, Stakeholder-Management), is correct as written —\n'
            '  the test is whether a native business text or job posting in that language uses it\n'
            "  unchanged. Every term in POSTING TERMS (the job posting's own words, when given) is\n"
            '  correct as written too. Never flag or translate either one: "Schlankes Management"\n'
            '  for Lean Management is a language-pass defect. An English phrase or sentence that\n'
            '  is not such a term is still translated.\n'
            '- The skills list may already carry the SAME competency twice, once in each language\n'
            '  ("Große Sprachmodelle" next to "Large Language Models") — the candidate\'s records\n'
            '  grew in two languages. Translate the foreign one anyway, and use the EXACT wording\n'
            '  the required-language entry already uses, so the two become identical. Producing a\n'
            "  duplicate here is correct and expected: the document's own dedup removes it. Leaving\n"
            '  the foreign entry to avoid the duplicate is the defect.\n'
            '- VERBATIM LABELS (a second, narrower boundary — this is ALSO where models slip): a\n'
            '  skill name, certification name, employer name, job title, or named system/product may\n'
            '  need its ordinary descriptive words translated, but a domain acronym riding inside it\n'
            '  IS the name, not shorthand to spell out. GxP, GMP, ALCOA+, CSV, LIMS, MES, ITIL (and '
            'an\n'
            "  unfamiliar one you don't recognise) are copied verbatim, never expanded or "
            '"corrected"\n'
            '  into their full words — do not flag them as untranslated, and do not accept a draft\n'
            '  that has spelled one out. "GxP Compliance & Computer System Validation" is CORRECT in\n'
            '  every required language; "Good Practice Compliance & Computer System Validation" is a\n'
            '  language-pass defect, not a translation.\n'
        ),
    }),
    rewriter=Wording({
        'cv_language:corrector': (
            'VERBATIM LABELS: within a skill name, certification name, employer name, job title, or\n'
            'named system/product, a domain acronym — GxP, GMP, ALCOA+, CSV, LIMS, MES, ITIL, or an\n'
            'unfamiliar one — IS the name; copy it exactly and never expand it into its full words\n'
            "even while translating the label's ordinary descriptive words around it. If a previous\n"
            'draft already spelled one out (e.g. "Good Practice" for "GxP"), restore the acronym\n'
            'form — that is a correction, not a translation.\n'
            'ESTABLISHED LOANWORDS and POSTING TERMS stay exactly as written, even where the '
            'feedback\n'
            "names one: an English term the required language's business usage has adopted as-is and\n"
            'its compounds (in German e.g. Lean Management, Shopfloor-Board, Key-User, Rollout), and\n'
            'every term in POSTING TERMS (the job posting\'s own words). Translating one ("Schlankes\n'
            'Management") is a defect, not a fix.\n'
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('VERBATIM LABELS', 'ESTABLISHED LOANWORDS'),
    markets=ALL,
    legacy=False,
    note=(
        'V8. Bundle C-B: the cv_language sites are wired (review_cv_language assembles both '
        "system prompts); every text moves byte-identical. Same bar as the letter's "
        'language.document: every line in the document language, a name keeps its recorded form, '
        'descriptions are translated. Named difference: the letter reviewer calls a name '
        'rewritten out of its recorded form a finding; the CV language reviewer says only that '
        'proper nouns stay unchanged (VERBATIM LABELS covers expanded acronyms). Not reworded in '
        "C-B (no line under the cap); gate run 2's reading list."
    ),
)

_CV_PINNED = Rule(
    id='cv.pinned',
    documents=frozenset({'cv'}),
    owner='ADR-077 (#580)',
    needs=(),
    # MD-RR31 (delivery tier): the CV's PINNED FACTS blocks (pin_reach) read their rule text
    # from here, byte-identical; the quotes, entry labels and which pins are active or in
    # conflict stay code. The writer header is per language; the reviewer's check block and
    # the corrector's reference header are English (reviewer and corrector inputs are).
    author=Wording({
        'block:pinned_cv_writer#en': (
            'PINNED FACTS (user-selected, REQUIRED):\n'
            'The candidate pinned these facts. Reproduce each quote below WORD-FOR-WORD as its own bullet '
            'in its matching entry (or verbatim in its section for skills/certifications/education) — never '
            'paraphrase, shorten, or extend it. A reworded pin counts as missing.'
        ),
        'block:pinned_cv_writer#de': (
            'PINNED FACTS (vom Kandidaten angeheftet, VERPFLICHTEND):\n'
            'Der Kandidat hat diese Fakten angeheftet. Gib jedes Zitat unten WORTWÖRTLICH als eigenen Bullet '
            'im passenden Eintrag wieder (bzw. verbatim in seiner Sektion bei Kenntnissen/Zertifizierungen/Ausbildung) '
            '— niemals umformulieren, kürzen oder erweitern. Ein umformulierter Pin gilt als fehlend.'
        ),
    }),
    reviewer=Wording({
        'block:pinned_cv_check#head': (
            'PINNED FACTS CHECK (deterministic word-for-word scan — this is ground truth, do not re-derive '
            'it, and raise check 7 ONLY for the DEMAND entries below). Status of every pinned vault quote '
            'for this CV against the current draft:'
        ),
        'block:pinned_cv_check#present': (
            'PRESENT — verified word-for-word in the draft; no action, never an issue:'
        ),
        'block:pinned_cv_check#demand': (
            "DEMAND — check 7, blocking: name the entry id and the quote's first words in your feedback; "
            'the corrector inserts the quote verbatim from the PINNED FACTS block in its source.'
        ),
        'block:pinned_cv_check#already': (
            'ALREADY DEMANDED this loop and still absent — a pin is demanded at most once; do NOT demand '
            'it again (it is reported as unmet):'
        ),
        'block:pinned_cv_check#report_only': (
            'REPORT ONLY — absent, but this entry type is joined by code after the writer or has no CV section; '
            'the corrector cannot author it: do NOT demand it:'
        ),
        'block:pinned_cv_check#conflict': (
            'LEDGER CONFLICT — the quote carries a DO-NOT-CLAIM term of the Keyword Ledger; truth outranks '
            'the pin: do NOT demand it (it is reported as unmet, naming the term):'
        ),
    }),
    rewriter=Wording({
        'block:pinned_cv_corrector': (
            'PINNED FACTS (reference for corrections):\n'
            'The candidate pinned these vault quotes. Insert a quote — word-for-word, as its own bullet in '
            'its entry (a skill pin verbatim into `skills`) — ONLY when the REVIEW FEEDBACK names it as missing. '
            'Keep every pinned quote already in the draft intact. Never insert a quote the feedback marks '
            'as conflicted or overridden by a truth finding, and never insert one the feedback does not name.'
        ),
    }),
    judge=None,
    blocks='blocking',
    key_terms=('reworded pin', 'umformulierter Pin'),
    markets=ALL,
    legacy=False,
    note=(
        "V9. MD-RR31: the CV's pinned-facts rule (the letter's is pinned.verbatim, a different "
        "instruction: verbatim bullets on the CV, woven prose in the letter)."
    ),
)


_POINT_CLASS = Rule(
    id='point.class',
    documents=frozenset({'letter', 'cv'}),
    owner='ADR-040 §4 (DH-1, DH-1b), ADR-102, MD-SG28',
    needs=(),
    author=None,
    reviewer=None,
    rewriter=None,
    judge=None,
    classifier=Wording({
        P: (
            "- truth: the finding says the document states something the candidate's profile does "
            'not back as written — untrue, unbacked, overstated, attributed to the wrong role, or '
            'the same claim said twice.\n'
            '- coverage: the finding says something the profile backs, or the job posting asks for, '
            'is missing from the document or not shown clearly enough. A finding that only says that '
            'a job-posting term or requirement the profile records is absent or not named in the '
            'document is coverage — also when the profile records it in other words or another '
            'language.\n'
            '- form: the finding is about spelling, the written form of a name, shape, length or the '
            'size of a list — not about whether a statement is true.\n'
            '\n'
            'A finding that is about both truth and something else is truth. When you are unsure, '
            'answer truth.'
        ),
        P + '#s.profile': (
            ' A finding that asks to show, move or surface a claim (a certificate, a figure, a '
            "result, a team size, a title) is coverage when the candidate's profile below records "
            'that claim and truth when it does not, however it is worded: look it up.'
        ),
    }),
    blocks='never',
    key_terms=('When you are unsure, answer truth', 'the same claim said twice'),
    markets=ALL,
    legacy=False,
    note=(
        "Family P (MD-SG28): the class call's truth | coverage | form, moved byte-identical; the "
        "profile sentence is the with-profile prompt's addition to the truth line (MD-SG19). No "
        "other prompt states these classes in the same words: the reviewers' severity sentences "
        "(review_severity.SEVERITY_CONTRACT, the letter's BLOCKING CHECKS and _MINOR_PROSE, the "
        "CV's WHAT IS BLOCKING), ADR-099's advice and point_rules' key lists define neighbouring "
        "classes differently; the differences are listed in the step-0a report, not collapsed. "
        "blocks='never': the class rule raises no finding of its own."
    ),
)

REGISTRY: tuple[Rule, ...] = (
    _LETTER_LENGTH,
    _ANCHOR_RUN,
    _TITLES_NAMES,
    _AVAILABILITY_INPUT,
    _REDUNDANCY,
    _EMPLOYER_FACTS_SOURCE,
    _EMPLOYER_ENDED_STATION,
    _LIMITS_STATED,
    _WITHHELD_DETAIL,
    _GAP_LADDER,
    _PINNED_VERBATIM,
    _SCOPE_POSITIONING,
    _LANGUAGE_DOCUMENT,
    _FIGURE_EQUALITY,
    _FIGURE_CAUSE,
    _FIGURE_WHOLE_CAREER,
    _FIX_KEEPS_CLAIM,
    _LEDGER_MISSING_TERM,
    _LEDGER_DO_NOT_CLAIM,
    _LEDGER_LISTED_ONLY,
    _CV_FIGURE_SUBJECT,
    _CV_AGENCY,
    _CV_LIMITS,
    _CV_SKILLS_LIST,
    _CV_ROLE_BUDGET,
    _CV_REDUNDANCY,
    _CV_LANGUAGE,
    _CV_PINNED,
    _POINT_CLASS,
)

#: The rules of the inventory (arc42 §5.3.41) NOT in the registry, with the reason.
RULES_LEFT_OUT: dict[str, str] = {
    "L19 closing.paragraph": "no recorded owner (ADR-104 cl. 7: owner to be recorded before it enters).",
    "V6 cv.titles": "stated by one call only (the writer's rule 8 swap); not a registry rule (cl. 1).",
}


def _known_markets() -> frozenset[str]:
    from applire.norms import REGION_NORMS

    return frozenset(REGION_NORMS)


validate_registry(REGISTRY, known_markets=_known_markets())
