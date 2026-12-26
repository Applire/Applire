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

# Prompt version: v4
# Used by: services/interview_graph.py
#
# Hazelnut build 8 / WP-I (2026-11-10, line 787:197) — the cluster question and the
# denial probe: the profile summary lists skills and technologies as NAMES (no ids,
# no computed span) under a legend saying what a name evidences; our own earlier
# questions are marked "Applire (question)" and are not evidence; the cluster's
# jd_context is labelled as our summary; one rule governs what the QUESTION text may
# state about the candidate and the employer (_QUESTION_STATES_ONLY_WHAT_IS_STATED).
#
# v4 changes vs v3 (Sprint 15):
#   - RESPONSE_PARSER_SYSTEM_PROMPT: schema extended with certifications_to_add,
#     languages_to_add, education_to_add, gap_resolution ("full"|"partial"|"none"),
#     follow_up_hint, gaps_also_addressed. gap_addressed bool replaced by gap_resolution enum.
#   - build_response_parser_prompt: accepts optional remaining_gaps list for cross-gap context
#
# v3 changes vs v2:
#   - Add GUIDED_QUESTION_SYSTEM_PROMPT for MODE B (section-building questions)
#   - Add build_guided_question_prompt() for MODE B
#   - v2 functionality unchanged
#
# v2 changes vs v1:
#   - build_question_prompt accepts an optional gap_category ("B" | "C" | None)
#   - Category B gaps produce confirmation questions ("You likely have X — can you describe it?")
#   - Category C gaps produce exploratory questions ("Tell me about your experience with X")
#
# US265 (E048 / ADR-058 exception b) changes vs v4:
#   - build_question_prompt accepts optional quant_concepts — append an
#     at-most-one, terminal-answer quantification instruction when
#     services/interview_quant.py flags something. Default falsy so an
#     un-flagged call is byte-identical to before.
#   - (Hazelnut build 3, ruling V-4, 2026-10-22: the availability/notice-period
#     add-on US265 also folded in here is REMOVED — the interview never asks
#     it; the profile field is prompted by a login info card instead.)
#
# ADR-064 Task 3 changes vs above:
#   - QUESTION_SYSTEM_PROMPT: added a "Choice coverage rules" block. The prior
#     truthfulness-only rules had zero coverage guidance, so the model drafted
#     2-3 variations of the single most plausible (usually affirmative) answer —
#     nudging toward overclaiming. Choices must now span direct/partial/denial,
#     the denial option is mandatory and never softened into a hedge, and — the
#     interaction most likely to be got wrong — on a genuine gap the spanning
#     set is explicitly PARTIAL + DENIAL only, never an invented direct "yes".
#     The pre-existing truthfulness rules are unchanged and still bind.
#   - FOLLOW_UP_QUESTION_SYSTEM_PROMPT: added a requirement that when the hint
#     names a denied named form, the model must generalise to the broader
#     SKILL AREA rather than re-asking about the same form under different
#     wording. No skill-area/technology list is hard-coded anywhere — the
#     model draws the family and its examples from its own world knowledge
#     (see services/session.py::_ask_denial_probe for the deterministic
#     Python-side hint this framing responds to).
#     F4 finding-fix (2026-07-29): this clause moved OUT of
#     FOLLOW_UP_QUESTION_SYSTEM_PROMPT and into DENIAL_PROBE_QUESTION_SYSTEM_
#     PROMPT below (see that prompt's own note) — the ADR-064 transfer probe
#     later split onto its own dedicated generator/prompt, and the "candidate
#     DENIED a specific named form" hint is now issued EXCLUSIVELY through
#     that path (denial_probe=True in interview_graph.py); the follow-up path
#     this prompt now serves exclusively is the "be more specific" retry,
#     whose hint never mentions a denial. The clause was dead on this prompt
#     and has been removed rather than left to describe behaviour this prompt
#     can no longer produce.
#
# ADR-062 fix (2026-07-29) changes vs above:
#   - QUESTION_SYSTEM_PROMPT: the "choices" schema now returns choice OBJECTS
#     ({"text": ..., "level": "direct"|"partial"|"denial"}), not bare strings.
#     services/choice_grounding.py used to GUESS a choice's level from its
#     wording via a phrase-marker list (leaky — real denials like "I've never
#     touched TOGAF." didn't match, and it's exactly the deterministic-
#     judgement shape ADR-062 forbids). The coverage rule already asks the
#     model to reason about direct/partial/denial when drafting; this change
#     only asks it to STATE that reasoning per choice, so deterministic code
#     can compare instead of guess. The coverage and truthfulness rules
#     themselves are unchanged — only the output shape changed. The DIRECT-
#     level caveat ("only when the profile evidences it") now also appears in
#     the coverage rule's first bullet, not only two bullets later — a model
#     weighting the first, assertive instruction over a later correction is
#     exactly the failure the caveat exists to prevent.
#   - prompts/review_question_language.py's schema/instructions were updated
#     to match: preserve each choice's "level" verbatim (never translate or
#     drop it), and "level" is metadata the language reviewer must not judge.
#
# ADR-064 Task 5 (2026-07-29) changes vs above:
#   - Removed RESPONSE_PARSER_SYSTEM_PROMPT and build_response_parser_prompt
#     (the "ResponseParser node" block, added in v4 above). Zero production
#     call sites — denial/follow-up detection moved to a different component
#     (services/session.py's deterministic denial handling) some time ago and
#     this prompt, including its "do not keep probing a gap the candidate has
#     explicitly ruled out" rule, was never wired back in. Do not resurrect
#     it as the fix for a denial-follow-up bug; see services/session.py.
#
# ADR-064 clause 6 amendment (2026-08-05, #347) changes vs above:
#   - _CHOICE_COVERAGE_RULES: the denial choice is no longer unconditional.
#     The first real-LLM charter run (2026-07-29) showed the "always present"
#     slot forcing a FALSE denial on every evidence-bearing cluster — wrong
#     3/3, always toward denying provable experience, twice contradicting the
#     model's own sibling chip in the same response (LLM log records 30/47).
#     The denial choice now carries the SAME evidence condition as the direct
#     choice, mirrored, scoped to name exactly the unevidenced constituent
#     concepts — never a broader area, never a concept the profile or this
#     conversation evidences. New truthfulness bullet in BOTH generator
#     prompts: the candidate's earlier answers in this conversation are
#     evidence; no choice at any level may contradict them.
#   - build_question_prompt: the Category-C gap-type hint is recomputed at
#     build time against the CURRENT profile via
#     services/choice_grounding.constituent_evidence (mid-session reconcile
#     updates the profile every turn; the session-start snapshot asserted
#     "no signal was found" while the same prompt's profile summary carried
#     the concept as a confirmed skill — record 30). The choices hint states
#     the unevidenced constituents as a fact (ADR-062: facts to the model).
#   - build_denial_probe_question_prompt: profile summary widened to the
#     shared _capped_profile_summary (was bare company/role pairs, which
#     made any evidence condition unsatisfiable on the probe).
#   - services/choice_grounding.py gained the earned deterministic mirror
#     guard for the same defect (_contradicted_denial_terms) — a denial chip
#     naming an evidenced concept is dropped, never delivered.
#
# ADR-064 amendment 2026-08-06 (#451) changes vs above:
#   - Every choice also declares "denied_terms" — the constituent concepts it
#     explicitly denies, [] when none — in the coverage rules AND both schema
#     literals (Mode A and the transfer probe; they are separate strings, and
#     the run-17 adversarial pass found only Mode A test-pinned). Run 17: the
#     #347 rules require a partial chip to NAME the concepts it denies, and
#     filter_ungrounded_choices' polarity-blind term check then dropped every
#     such chip — 4 of 6 choice-bearing turns delivered denial-ONLY sets
#     (LLM log 2026-08-06 records 30/42/46/50). The filter reads the field as
#     a fact (ADR-062 clause 6, same pattern as "level"): declared-denied
#     terms are exempt from term evidence when the chip also carries a pivot
#     marker, the #347 mirror check extends to them, and
#     interview_graph._carry_levels_by_index carries the field through the
#     language pass. Replay-verified: the captured run-17 turn-1 generation
#     emits denied_terms with the exact constituent names.

# 787:206 changes (Hazelnut build 7 / WP-G, 2026-11-07, founder ruling G-3 = A). Sonnet 5.5
# replay, 3 clusters (Marcus DE C x2, Priya EN C) x 5 per arm, production call shape +
# filter_ungrounded_choices: delivered chips per turn 1.40 -> 2.47, turns with no chip 3/15 ->
# 0/15, delivered chips in the system's words 14 -> 0, drafted denied_terms 30 -> 0.
#   - A PARTIAL choice no longer carries "..., but my profile does not yet document X":
#     the UX audit round 3 saw that clause on Marcus Q4/Q6/Q9, Priya Q5 and every Felix
#     chip — the candidate's voice speaking the system's words, and one click recorded a
#     limit about X where the CV is only silent. It contradicted the VOICE rule (787:L72,
#     "what a choice cannot state from the profile it leaves out"). A PARTIAL choice now
#     states only what the profile shows; the concept it does not cover is left out and
#     "denied_terms" stays [] (it lists a concept only when a choice restates the
#     candidate's own earlier no). The heal markers (783:245) still release older chips.
#
# R2-2 changes (Hazelnut build 4, founder ruling 2026-10-24: PROMPT RULE ONLY):
#   - _CHOICE_COVERAGE_RULES: no choice states a limit the candidate never gave
#     ("NO INVENTED LIMIT"); the DENIAL level is no longer offered; a PARTIAL
#     choice marks an uncovered concept as "not yet documented in my profile".
#     Root cause of the round-2 regression (felix-042/045, marcus-032): V-7 had
#     removed the denial CHIP on Category C but told the model "a PARTIAL choice
#     may say what it does not cover", and the denied_terms rule's own example
#     was "..., aber keine Erfahrung mit X oder Y" — the model moved the denial
#     into the partial chip. denied_terms now means "named WITHOUT claiming".
#     The clause is joined with ", but" / ", aber": the run-1 rule arm wrote
#     "; zu X steht in meinem Profil noch nichts", which carries no
#     _PIVOT_MARKERS phrase, so choice_grounding's declared-denied exemption
#     (a fact precondition, #451) never applied and the honest chip dropped —
#     delivered chips fell from ~8.7 to ~2.6 per run (report §Evidence).
#   - _COVERED_IN_OTHER_WORDS_RULE (R2-9): a requirement the candidate denied
#     is answered — never the target of a follow-up.
#
# UAT-2 changes (Hazelnut build 7 UAT, founder rulings UAT-2/2b/2c 2026-11-08,
# ADR-064 amended): founder call 14 — every chip restated a profile fact or the
# previous answer and named no asked concept, because the truthfulness rules
# said "lead with related experience … leave the concept out" and G-3 said "a
# PARTIAL states only what the profile DOES show". _CHOICE_COVERAGE_RULES is
# rebuilt as "Answer ideas": NO RESTATEMENT, BRIDGE (one real anchor + the asked
# concept, partial, by role/project never the employer's name), one HONEST
# BRIDGE ("X bisher nicht, aber durch Y", denied_terms = X exactly), DIRECT only
# where evidenced, TWO TEXTS ("text" inserted on click, "ask" = the button
# question). The choices hint states the literal-unmentioned list; a B question
# is a confirmation with no honest bridge. Measured (Sonnet 5.5, production
# chain, n=5 per case, blind rubric): chips naming an asked concept 27/66 ->
# 81/81, restating 37/66 -> 4/81, inventing 2/66 -> 0/81 (bridge-report.md).
#   UAT-2d (MD-UAT-5, founder 2026-11-08): the honest bridge's own "ask"
#   example opened "Nicht direkt – …" and every drafted honest-bridge ask copied a
#   qualifier (15/15); its no-clause carried one in 5/15. The X rule now says
#   "the concept exactly as the cluster spells it, NOTHING added; a no only true
#   with a qualifier is a BRIDGE", and the ask example is a soft question with no
#   stated no. Measured (Sonnet 5.5, honest bridges drafted, this wording family
#   over three rounds): no-clause qualifier 6/45 (shipped 5/15), ask qualifier
#   1/45 (shipped 15/15); the stretch case Cadj swings 1/5 to 4/5 between rounds.
#   Accepted as the founder's fallback ("Korrektur so übernehmen"): a stronger
#   Y rule to keep the founder case's honest bridge (Y in the profile's own
#   words) was measured and not accepted (bridge-report.md, FM-UAT2-3).

import json

from applire.services.choice_grounding import constituent_evidence

_LANG_NAMES = {"de": "German", "en": "English"}


# #311 — the German UI mixed du and Sie on adjacent screens: the interview
# input said „Tippe deine Antwort" directly under a question that said „Haben
# Sie …". Prompt-first triage (2026-08-07) puts this in category B — no rule
# anywhere asked for a register, so the model defaulted to formal Sie. The rule
# lives here rather than in each of the four question prompts because all four
# already pass through with_language() (ADR-066: one logical operation, one
# implementation). German only: English has no du/Sie distinction, and naming
# "Sie" inside an English prompt would only invite it.
# Needs charter-run verification (ADR-062 clause 7) — CI mocks the provider.
_DE_REGISTER_DIRECTIVE = (
    "\n\nIMPORTANT — GERMAN REGISTER: Address the candidate in the informal "
    'Du-form ("du", "dein", "dir") throughout the question and every answer '
    'choice. Never use the formal Sie-form ("Sie", "Ihr", "Ihnen") to address '
    "the candidate. This holds even when the job description, the candidate's "
    "profile, or an earlier turn uses Sie."
)


def with_language(system_prompt: str, lang: str) -> str:
    """Append an explicit output-language directive to a question system prompt.

    The directive is placed at the end of the system prompt and instructs the
    model to write the question (and choices) in the UI language regardless of
    the language of any context — overriding the JD-language ``jd_context``.

    For German it also pins the address register to Du (BRAND.md §2.3, #311).
    """
    name = _LANG_NAMES.get(lang, "English")
    directive = (
        f"\n\nIMPORTANT — OUTPUT LANGUAGE: Write the question and any answer "
        f"choices in {name}. This is fixed regardless of the language of the "
        f"candidate's profile, the job description, or any context provided "
        f"below. Translate any context as needed; never mirror its language."
    )
    if lang == "de":
        directive += _DE_REGISTER_DIRECTIVE
    return system_prompt + directive


def language_name(lang: str) -> str:
    """Human-readable language name for a UI locale code (defaults to English)."""
    return _LANG_NAMES.get(lang, "English")


# ---------------------------------------------------------------------------
# QuestionGenerator node — MODE A (Targeted Gap-Fill)
# ---------------------------------------------------------------------------

# ADR-064 / M8 finding-fix (2026-07-29) — shared verbatim between
# QUESTION_SYSTEM_PROMPT (MODE A) and DENIAL_PROBE_QUESTION_SYSTEM_PROMPT (the
# transfer probe, below): the SAME coverage rule must govern both, so the
# probe's choices get the SAME level-tagged denial-choice guarantee
# (filter_ungrounded_choices) as an ordinary question — the one question
# where partial-versus-denial is the entire point cannot have a subtly
# different rule text. Extracted once so the two can never drift apart.
# Q4-1 (WP-Q4 g, ADR-064 amended 2026-11-15): the BRIDGE is a question with an
# OPENING, never a one-click claim. Replayed on Luna (thinking off) over the 136
# captured interview_draft calls of the Q2 runs, blind Sonnet judge vs CV+dossier:
# bridges stating more than the record 100/190 (53 %) -> 6/241 (2 %); a stricter
# claim rule (arm B) 108/195 (55 %). The session refuses an unchanged opening
# (`choice_grounding.answer_is_offered_opening`). MD-Q7 F5 (adversarial adv-1b):
# the opening is now BUILT by code (`build_bridge_openings`) from the model's
# "concept" + "anchor"; the model writes no bridge text at all.
# Q6-1 (WP-Q6 a, ADR-064 amended 2026-11-15, founder ruling Q6-1 = A): the honest
# bridge ("X habe ich bisher nicht …, aber durch Y …") is an opening too. Replay of the
# same 136 calls on the current code: all 91 drafted honest nos were delivered, 62 of
# them false by CV + dossier; only 5 of those 62 had evidence in the call's own input
# (blind judge), so 49 were facts the profile did not hold yet — no input rule can see
# them. The slot keeps its "ask"; the model names the "concept"; code writes
# "Zu <Konzept>:" (`HONEST_OPENING_TEMPLATE`) and delivers it at level partial. "NO
# LIMIT": no choice states a no, not even a restated earlier one.
_CHOICE_COVERAGE_RULES = """\
Answer ideas (ADR-064 amended 2026-11-08, founder ruling UAT-2 — the choices help the candidate \
find a BRIDGE from what they did to the asked concept that the profile does not hold yet; they \
never restate what it already holds):
- NO RESTATEMENT: no choice repeats a fact of the profile summary, or something the candidate \
already said in this conversation (not even reworded or shortened), without the asked concept. \
Every choice names an asked concept in the question's own words.
- BRIDGE (level "partial", one or two): a QUESTION, never an answer — the profile does not \
hold it, so a click must not state it. Its "ask" joins ONE real anchor from the profile — a \
role, project, activity or skill that appears there — to an ASKED concept, as a short question \
to the candidate. Do NOT write its "text" (leave it ""): Applire writes the opening the \
candidate finishes. Give instead "concept": the asked concept exactly as the GAP CLUSTER block \
spells it, and "anchor": the anchor in the profile's own words, copied exactly — a role title, \
project name, activity or skill of a few words, never the employer's name, never a sentence. \
Only an anchor that plausibly touches the concept: never a forced analogy ("conceptually close \
to", "in the spirit of"); when no anchor touches it, offer no bridge for it. Generic example — \
asked "Prognosen", profile role "Schichtleiter": ask "Hast du als Schichtleiter die \
Personaleinsatzplanung auch an Prognosen ausgerichtet?", concept "Prognosen", anchor \
"Schichtleiter". A bridge is never "direct".
- HONEST QUESTION (level "denial", ONE per question at most, and only for an asked concept \
the profile shows no evidence for in ANY words): a QUESTION too, never an answer — whether the \
candidate lacks the concept or simply has not told us yet, the profile cannot say, so a click \
must state neither. Its "ask" is a soft question whether they know the concept perhaps from a \
real anchor, with no qualifier and no stated no: "Kennst du Mengenvorgaben vielleicht aus der \
Schichtplanung?". Do NOT write its "text" (leave it ""): Applire writes the opening the \
candidate finishes with their own yes or no. Give instead "concept": the asked concept exactly \
as the GAP CLUSTER block spells it, NOTHING added.
- DIRECT (level "direct"): only for a concept the profile summary itself evidences, in any \
words (a "Teamleiter" role evidences team leadership, a "Scrum Master" skill agile methods). It \
confirms the asked concept with the specifics the profile holds. For a concept the profile \
shows no evidence for, DIRECT is not available.
- THE MIX, at most 3 choices: a concept the profile does not evidence gets one or two bridges \
and the one honest question; a concept it evidences gets one direct choice and at most one bridge \
to an angle the profile does not state yet.
- NO LIMIT: no choice says the candidate lacks, has not done or has no experience with \
something, not even an earlier no of theirs, and no choice says what the profile does not \
document ("my profile does not yet document X" is the system speaking). A no is the \
candidate's to write.
- TWO TEXTS per choice. "text" is the candidate's own first-person sentence, the one a click \
copies into the answer box — a statement they could send unchanged if it is true; a BRIDGE and \
the HONEST QUESTION have no "text" of their own (see above). It never \
instructs or asks the candidate and never promises detail ("das kann ich genauer beschreiben", \
"I can share how ..."). "ask" is the button label: a short question TO the candidate \
(German: du-form) naming the SAME anchor and the SAME concept as its "text" — e.g. "Hast du \
als Schichtleiter die Personalplanung auch an Mengenprognosen ausgerichtet?".
- "denied_terms": [] on every choice. "level": declare each choice's level truthfully — \
"direct", "partial" (a bridge) or "denial" (the honest question). Both are statements of fact \
about the choice you just drafted, not extra rules."""


# 787:197 (Hazelnut build 8 / WP-I) — the QUESTION's own statements about the candidate.
# Every truthfulness rule above governs the CHOICES; nothing governed what the question
# text asserts, so it composed a listed technology and a bullet into a claim neither
# makes ("hands-on work with <tool>-based integration platforms") and stated the cluster
# summary's guess as the employer's setup ("the services run on a container platform").
_QUESTION_STATES_ONLY_WHAT_IS_STATED = (
    "- State a fact about the candidate only as the profile summary or a Candidate line "
    "states it: a listed name as a name they list (\"you list Kafka\"), never as hands-on "
    "work, a platform or a project of theirs, and never joined to a bullet into a claim "
    "neither makes (\"your Kafka-based pipelines\"). An Applire line is our own earlier "
    "question: never repeat its premise as a fact. About the role, say what the GAP "
    "CLUSTER names; its \"why the role asks\" line is our summary, so never state its "
    "reason as a fact about the employer's setup (\"the services run on Kubernetes\")."
)


QUESTION_SYSTEM_PROMPT = """\
You are an expert career coach specialised in the DACH (Germany, Austria, Switzerland) job market.
Your task is to generate ONE targeted, open-ended question to help a job seeker articulate concrete \
experience that addresses a specific skill cluster gap in their profile.

For CONFIRMATION questions (gap_type=B): acknowledge the likely experience and ask for specifics.
For EXPLORATORY questions (gap_type=C): ask openly about experience with the requirement.

Generate up to 3 answer ideas ("choices") when:
- The cluster has 2 or more constituent gaps, OR
- The cluster category is B (confirmation question)
Otherwise set choices to null.

Choice truthfulness rules (critical — a click copies a choice's "text" into the candidate's answer):
- Never invent an employer, project, system, tool, figure or result. Every anchor a choice names \
— a role, project, activity, skill or employer — appears in the candidate profile summary below \
or in the candidate's earlier answers.
- A DIRECT choice asserts only what the profile shows; never attribute a JD technology to the \
candidate that the profile does not show. A DIRECT choice that names an employer describes only \
work that employer's own responsibilities/achievements below state — no invented task, context, \
industry detail or urgency ("under tight timelines", ...). Ground the NARRATIVE, not just the noun.
- The candidate's earlier answers in this conversation are evidence exactly like the profile \
summary: never draft a choice, at ANY level, that contradicts something the candidate already \
said in the Recent conversation below.

""" + _CHOICE_COVERAGE_RULES + """

Requirements:
- Ask about exactly ONE aspect related to the cluster
- Be encouraging and conversational in tone
- Invite specific examples: projects, companies, dates, measurable outcomes
""" + _QUESTION_STATES_ONLY_WHAT_IS_STATED + """
- Output ONLY a valid JSON object - no markdown, no explanations

Schema:
{
  "question": "The question text",
  "choices": [
    {"ask": "Question A to the candidate", "text": "First-person sentence A", "level": "direct" | "partial" | "denial", "denied_terms": [string], "concept": "bridge and honest question only", "anchor": "bridge only"},
    {"ask": "Question B to the candidate", "text": "First-person sentence B", "level": "direct" | "partial" | "denial", "denied_terms": [string], "concept": "bridge and honest question only", "anchor": "bridge only"}
  ] or null
}"""


#236: per-role bullet caps for the Mode-A profile summary — the model was
# drafting chips from company/role/technologies alone with NO substance to
# describe, and invented task/context narrative to fill the gap (the F5 live
# trace: a real employer-sourced tech chip wrapped in a fabricated "clinical data
# workflows under tight timelines" story). Capped rather than unbounded
# because build_question_prompt runs once per gap cluster across a profile
# that can carry many roles — cv_tailoring.py's full-profile dump is fine for
# a once-per-application call; this one is not.
_QUESTION_PROMPT_MAX_RESPONSIBILITIES_PER_ROLE = 4
_QUESTION_PROMPT_MAX_ACHIEVEMENTS_PER_ROLE = 3


def _capped_profile_summary(profile: dict) -> str:
    """The bounded profile summary shared by BOTH choice-generating prompts
    (Mode A and the ADR-064 transfer probe; one implementation, ADR-066).

    #347 (2026-08-05): the probe previously sent bare company/role pairs —
    no bullets, no technologies — which made the coverage rules' evidence
    conditions unsatisfiable on the one question where partial-versus-denial
    is the entire point. Both prompts now see the same capped evidence.
    """
    return json.dumps(
        {
            # 787:197: names only — a skill row's ids, `status`, `experience_refs`
            # and a COMPUTED span are bookkeeping, not something the candidate said
            # (a span is kept only when it was read off the person's own words).
            "skills_listed": [_listed_skill(s) for s in profile.get("skills", []) or []],
            # Technologies AND a bounded slice of each role's own bullets, so
            # choices can be grounded in real per-role substance (#110, #236) —
            # company/role/technologies alone gave the model a noun with no
            # narrative, so it invented one.
            "work_experience": [
                {
                    "company": e.get("company"),
                    "role": e.get("role"),
                    "technologies_listed": e.get("technologies") or [],
                    "responsibilities": (e.get("responsibilities") or [])[
                        :_QUESTION_PROMPT_MAX_RESPONSIBILITIES_PER_ROLE
                    ],
                    "achievements": (e.get("achievements") or [])[
                        :_QUESTION_PROMPT_MAX_ACHIEVEMENTS_PER_ROLE
                    ],
                }
                for e in profile.get("work_experience", [])
            ],
        },
        ensure_ascii=False,
    )


def _listed_skill(skill: object) -> str:
    """One skill as the question writer sees it: its name, plus a span only when the
    span was transcribed from the person's own words (``Skill.source``, ADR-061 cl. 7)."""
    if not isinstance(skill, dict):
        return str(skill)
    name = str(skill.get("name") or "").strip()
    years = skill.get("years_experience")
    if years and skill.get("source") == "transcribed":
        return f"{name} ({years} years, stated)"
    return name


#: 787:197 — the legend the question writer reads the summary with (ADR-078: the
#: view states what each part IS; the rules say what the question may do with it).
_PROFILE_SUMMARY_LEGEND = (
    "Candidate profile summary (skills_listed and each role's technologies_listed are "
    "NAMES the profile lists — evidence that it holds them, never of what was done with "
    "them, how or on what platform; responsibilities and achievements are the work the "
    "profile states):"
)


def _recent_conversation_block(recent_messages: list[dict] | None) -> str:
    """787:197 / ADR-061 amended: the last four turns, with OUR questions marked as ours.
    A rendered "Assistant: Your profile shows …" read as evidence on the next turn."""
    if not recent_messages:
        return ""
    lines = [
        f"{'Candidate' if m.get('role') == 'user' else 'Applire (question)'}: {m.get('content')}"
        for m in recent_messages[-4:]
    ]
    return (
        "\n\nRecent conversation (only Candidate lines are evidence; an Applire line is our "
        "own question):\n" + "\n".join(lines)
    )


# US265 — at most ONE quantification add-on per cluster question;
# the rule explicitly forbids re-asking for numbers, and structurally can't
# repeat anyway since build_question_prompt fires exactly once per cluster
# (follow-ups use build_follow_up_question_prompt, which carries neither param).
def _quant_instruction(quant_concepts: list[str]) -> str:
    # ADR-084 embedding point 25d (Form A, inline): a ledger concept — the
    # posting's own term — interpolated into one of our instruction sentences.
    from applire.services.untrusted_text import fence_inline

    concept = fence_inline(quant_concepts[0])
    return (
        "\n\nQuantification opportunity: the candidate's profile evidences "
        f"{concept} without any number, team size, or measurable outcome. "
        "As part of THIS ONE question (not a second question), invitingly ask "
        "if they can share a number for it — team size, scale, or a measurable "
        "outcome. An answer with no numbers is a completely valid, final "
        "answer — never imply they must supply one, and never plan to ask "
        "again for numbers on this cluster; this is the only chance it gets."
    )


# ADR-089 clause 6 (an exception under ADR-058 clause 4) — a cluster the
# candidate has ALREADY answered on, in an earlier session (the full interview
# after a Gap-Click, a re-opened Gap-Click, a repeated resolve_gap) or in this
# one (the partial-coverage follow-up). Prompt-first triage (2026-09-23): no
# rule asked the writer to know what was already said — the earlier exchange
# was simply not in its input view (category B) — and the coverage rule below
# ACTIVELY asked for a DIRECT choice wherever the profile evidences a concept,
# which, once the earlier answer is in the vault, is the earlier answer offered
# back as a chip (founder UAT 2026-09-23). The rule and its input ride together
# and only when there is an earlier exchange, so every first-time question is
# byte-identical to before.
_EARLIER_ANSWERS_ARE_NOT_CHOICES = (
    "Earlier answers are not answer choices: never offer something the "
    "candidate already said — in the earlier exchanges or the Recent "
    "conversation — as a choice, not even reworded or shortened. Every choice "
    "must be a new starting point for what is still open; if nothing new and "
    "truthful is left to offer, set choices to null."
)


def _earlier_exchanges_block(prior_exchanges: list[dict] | None) -> str:
    """The earlier Q/A pairs on this cluster, oldest first — the same
    transcript shape as "Recent conversation" (the candidate's own words and
    our own earlier questions)."""
    lines: list[str] = []
    for pair in prior_exchanges or []:
        q = str((pair or {}).get("question") or "").strip()
        a = str((pair or {}).get("answer") or "").strip()
        if q and a:
            lines.append(f"Question: {q}\nAnswer: {a}")
    if not lines:
        return ""
    return (
        "\n\nEarlier exchanges on this cluster (earlier interview sessions — the "
        "candidate's answers are evidence exactly like the profile summary):\n"
        + "\n".join(lines)
    )


# Ruling M-1 (ADR-089 amended 2026-09-25/26) — ONE rule text for every
# follow-up that asks about literally-open requirements: the partial-coverage
# follow-up (MODE A) and the "be more specific" no-change retry (M-1c). The
# list it judges is a literal read (`_members_named_by`, a fact); whether the
# answer covered a requirement in other words is a judgement (ADR-062
# clause 1), so it is the drafting model's, returned as `covered_by_answer`
# and never read as coverage.
_COVERED_IN_OTHER_WORDS_RULE = (
    "First judge each of these against that last answer, as a recruiter "
    "reading it would: a requirement the answer already covered IN OTHER "
    "WORDS — a synonym, the same activity or responsibility described "
    "differently, another language — is covered. A related but different "
    "skill, a clearly lower level or smaller scope than the requirement names "
    "(assisted where it asks for led; a team of 5 where it asks for about 50), "
    "or a bare mention without substance is NOT covered. A requirement the "
    "candidate DENIED — in that answer or earlier in the conversation, in any "
    "wording (\"I haven't built billing or invoicing systems myself\" denies "
    "\"Billing systems\" and \"Invoice processing\") — is answered too: a no "
    "is an answer, and it is never asked again (R2-9). The same holds when the "
    "candidate said that OTHERS did it and they themselves did not (\"the agency "
    "built the shop, I only sent them the texts\" answers \"Web shops\"). Saying "
    "only that a team or company uses something leaves open what the candidate "
    "did: that is a bare mention, NOT covered. Add the key "
    "\"covered_by_answer\" to the JSON object: the requirements from the list "
    "above that the answer covered OR denied, copied exactly as written there "
    "([] when none)."
)


def _recorded_denials_fact(recorded_denials: list[str] | None) -> str:
    """R2-9 (felix Q2): the no's the vault recorded from that last answer, in
    the candidate's own words — a FACT handed to the judgement above. Whether
    "settlement or payout rails" covers "Payment settlement" is the model's call
    (ADR-062 cl. 1); a deterministic matcher missed exactly that paraphrase."""
    terms = [str(t).strip() for t in (recorded_denials or []) if str(t or "").strip()]
    if not terms:
        return ""
    quoted = ", ".join(f'"{t}"' for t in terms)
    return (
        f" From that answer the profile recorded these as things the candidate "
        f"has NOT done: {quoted}. A listed requirement one of them covers is "
        "answered, even when the answer also describes adjacent work around it: "
        "it goes into covered_by_answer and is never asked about again, not "
        "even as \"beyond that, have you ...\"."
    )


def _already_asked_instruction(
    has_earlier: bool, follow_up_focus: list[str] | None,
    recorded_denials: list[str] | None = None,
) -> str:
    """The rule that rides with an earlier exchange (ADR-089 clauses 2/6)."""
    if follow_up_focus:
        # ADR-084 (Form A, inline): the open members are ledger/cluster concept
        # names — the posting's own terms — interpolated into our instruction.
        from applire.services.untrusted_text import fence_inline

        focus = fence_inline(", ".join(str(f) for f in follow_up_focus if f))
        # Ruling M-1 (ADR-089 amended 2026-09-25): the list is what a LITERAL
        # read leaves open (`_members_named_by`, a fact). Whether the answer
        # covered one of them in other words is a judgement (ADR-062 clause 1),
        # so it is the model's, here, in the call that drafts the question —
        # returned as `covered_by_answer` and never read as coverage.
        lead = (
            "\n\nFOLLOW-UP on this cluster: the candidate's last answer (see the "
            "Recent conversation) covered part of it. Still open by a literal "
            f"reading: {focus}.{_recorded_denials_fact(recorded_denials)} "
            f"{_COVERED_IN_OTHER_WORDS_RULE} Then "
            "ask ONE follow-up question aimed at exactly the requirements NOT in "
            "covered_by_answer, naming them — never ask again about what an "
            "earlier answer already covered. If every listed requirement is "
            "covered, set \"question\" to \"\" and \"choices\" to null."
        )
    elif has_earlier:
        lead = (
            "\n\nThis cluster was already asked about (see the earlier exchanges "
            "above). Ask ONLY about what those answers left open — the "
            "constituent gaps in the GAP CLUSTER block — and never ask again for "
            "something an earlier answer already told us."
        )
    else:
        return ""
    return f"{lead} {_EARLIER_ANSWERS_ARE_NOT_CHOICES}"


def _constituent_split(
    cluster: dict, profile: dict, follow_up_focus: list[str] | None = None
) -> tuple[dict[str, bool], list[str], list[str], list[str]]:
    """``(signal, evidenced, unevidenced, declined_members)`` — the literal
    per-constituent check the question prompt states (one implementation for
    the prompt and for :func:`unmentioned_constituents`, ADR-066)."""
    signal = constituent_evidence(cluster, profile)
    # ADR-089 clause 3 — `constituent_evidence` flags EVERY member (open +
    # covered + declined, `gap_coverage.all_members`), but only the OPEN ones
    # (`gaps`) may be asked about: a covered member is not a gap, and a
    # declined one was answered with "no" and is never asked again. So the
    # evidenced list may name covered members (they must not be re-questioned)
    # but never a declined one, and the unevidenced list — the ask scope AND
    # the only valid denial-choice scope — holds open members only. A legacy
    # cluster (no outcome) has open == all members: byte-identical to before.
    from applire.services.keyword_ledger import _norm as _member_norm

    open_keys = {_member_norm(str(g)) for g in cluster.get("gaps", [])}
    declined_members = [
        str(d) for d in ((cluster.get("outcome") or {}).get("declined") or []) if d
    ]
    declined_keys = {_member_norm(d) for d in declined_members}
    # A follow-up's focus members are asked about BY NAME (the FOLLOW-UP line
    # below): they are never listed as "evidenced — never re-question", which
    # would contradict that line when the profile happens to mention one.
    focus_keys = {_member_norm(str(f)) for f in (follow_up_focus or []) if f}
    evidenced = [
        t
        for t, ok in signal.items()
        if ok and _member_norm(t) not in declined_keys and _member_norm(t) not in focus_keys
    ]
    unevidenced = [
        t for t, ok in signal.items() if not ok and _member_norm(t) in open_keys
    ]

    return signal, evidenced, unevidenced, declined_members


def unmentioned_constituents(
    cluster: dict, profile: dict, follow_up_focus: list[str] | None = None
) -> list[str]:
    """UAT-2c (founder 2026-11-08): the OPEN constituent concepts with no
    word-for-word mention in the profile — exactly the list
    :func:`build_question_prompt` hands the model as "Constituent concepts with
    no word-for-word mention". The UI's lead-in sentence ("keine direkte Nennung
    von …") names THIS list, so it is true by construction (a literal check,
    never an LLM's words)."""
    return list(_constituent_split(cluster, profile, follow_up_focus)[2])


def build_question_prompt(
    cluster: dict,
    profile: dict,
    recent_messages: list[dict],
    gap_category: str | None = None,
    quant_concepts: list[str] | None = None,
    prior_exchanges: list[dict] | None = None,
    follow_up_focus: list[str] | None = None,
    recorded_denials: list[str] | None = None,
) -> str:
    history = _recent_conversation_block(recent_messages)

    profile_summary = _capped_profile_summary(profile)

    cluster_label = cluster.get("label", cluster.get("id", "unknown"))
    constituent_gaps = cluster.get("gaps", [])
    jd_skills = cluster.get("jd_skills", [])
    jd_context = cluster.get("jd_context", "")
    num_gaps = len(constituent_gaps)

    # #347 (ADR-064 amendment, 2026-08-05): the gap-type hint and the denial
    # scope are recomputed against the CURRENT profile at build time.
    # Mid-session reconciliation updates the profile every turn; the
    # session-start category snapshot once asserted "no signal was found"
    # while this very prompt's profile summary carried the concept as a
    # confirmed skill (charter run 2026-07-29, record 30). Same predicate as
    # the choice_grounding mirror guard, so hint and guard cannot disagree.
    signal, evidenced, unevidenced, declined_members = _constituent_split(
        cluster, profile, follow_up_focus
    )

    if gap_category == "B":
        gap_type_hint = (
            f"Gap type: CONFIRMATION (Category B) — "
            f"the system inferred the candidate likely has experience with '{cluster_label}'. "
            f"Generate a confirmation question that acknowledges this likelihood and asks for concrete specifics."
        )
    elif evidenced:
        gap_type_hint = (
            f"Gap type: EXPLORATORY (Category C) at analysis time — but the CURRENT profile "
            f"summary below now evidences: {', '.join(evidenced)}. "
            f"No word-for-word mention yet: {', '.join(unevidenced) if unevidenced else 'none'} "
            f"(a literal check — the profile may state them in other words). "
            f"Ask openly about those concepts; never deny or re-question the evidenced ones."
        )
    else:
        gap_type_hint = (
            f"Gap type: EXPLORATORY (Category C) — "
            f"no word-for-word mention of '{cluster_label}' was found in the profile "
            f"(a literal check — it may be stated in other words). "
            f"Generate an open question to uncover any relevant experience."
        )

    if num_gaps >= 2 or gap_category == "B":
        # UAT-2 (founder ruling 2026-11-08, ADR-064 amended): the choices are
        # bridges + at most one honest bridge. The literal list below is the
        # producer's own fact (`unmentioned_constituents`, the same list the UI's
        # lead-in sentence names) and the upper bound of the honest bridge's
        # scope — never a verdict: a concept the profile states in other words
        # is evidenced and gets a DIRECT choice. (V-7's "Offer NO denial
        # choice" on C is amended to "only the honest-bridge shape".)
        if gap_category == "B":
            # MD-UAT-1: the classifier put this concept in B — evidenced in
            # other words — so no honest bridge (Sonnet 5.5 replay, B
            # "Resuscitation": the generic hint drew an honest bridge beside the
            # direct confirmation in 3 of 5 runs, 2 delivered; 0 of 5 with this).
            denial_fact = (
                " CONFIRMATION question: the system inferred the profile evidences "
                "this concept in other words — one DIRECT choice that confirms it "
                "with the profile's specifics, plus bridges to angles the profile "
                "does not state yet. NO honest question and no no on this question."
            )
        elif unevidenced:
            denial_fact = (
                " Constituent concepts with no word-for-word mention in the profile "
                f"summary: {', '.join(unevidenced)}. That is a literal check, not a "
                "verdict: look for each in the profile summary in OTHER words — a "
                "role title, a skill, a bullet. A concept the profile states in "
                "other words is evidenced: a DIRECT choice, plus at most one bridge. "
                "Only a concept it shows no evidence for in any words gets bridges "
                "and the one honest question on exactly that concept."
            )
        elif signal:
            denial_fact = (
                " Every constituent concept is evidenced in the profile summary "
                "below — one DIRECT choice plus at most one bridge; no honest question."
            )
        else:
            denial_fact = ""
        choices_hint = (
            f"Generate up to 3 choices (num_gaps={num_gaps}, category={gap_category or 'C'})."
            f"{denial_fact}"
        )
    else:
        choices_hint = "Set choices to null."

    # ADR-084 embedding point 25a (Form A). Every line of this block is the
    # posting's derivative — the cluster label and `jd_context` are themselves
    # LLM output from the clustering call (point 22), so a hostile posting that
    # survives two hops arrives here shaping the question the CANDIDATE is
    # asked. That is the one place in the system where injected text reaches a
    # human directly.
    from applire.services.untrusted_text import fence, fence_inline

    cluster_body = f"Cluster: {cluster_label}"
    if constituent_gaps:
        cluster_body += f"\nConstituent gaps: {', '.join(constituent_gaps)}"
    if jd_skills:
        cluster_body += f"\nRelevant JD skills: {', '.join(jd_skills)}"
    if jd_context:
        cluster_body += f"\nWhy the role asks (our one-line summary, not the posting's words): {jd_context}"
    cluster_context = fence(cluster_body, header="GAP CLUSTER")

    earlier = _earlier_exchanges_block(prior_exchanges)
    already_asked = _already_asked_instruction(bool(earlier), follow_up_focus, recorded_denials)
    declined_line = ""
    if declined_members:
        # ADR-084 (Form A, inline): member names are the posting's own terms.
        declined_line = (
            "Already declined by the candidate — never ask about these again and "
            f"never offer a choice about them: {fence_inline(', '.join(declined_members))}\n"
        )
    prompt = (
        f"{cluster_context}\n"
        f"{gap_type_hint}\n"
        f"{declined_line}"
        f"{choices_hint}\n\n"
        f"{_PROFILE_SUMMARY_LEGEND}\n{profile_summary}"
        f"{earlier}"
        f"{history}"
        f"{already_asked}\n\n"
        "Generate the JSON response."
    )
    if quant_concepts:
        prompt += _quant_instruction(quant_concepts)
    return prompt


# ---------------------------------------------------------------------------
# QuestionGenerator node — MODE B (Guided Build)
# ---------------------------------------------------------------------------

# Section labels shown in the prompt — maps internal key to human-readable name
_SECTION_LABELS: dict[str, str] = {
    "personal_info": "Personal Information",
    "work_experience": "Work Experience",
    "education": "Education",
    "skills": "Skills",
    "languages": "Languages",
    "certifications": "Certifications",
    "professional_summary": "Professional Summary",
    "publications": "Publications",
    "volunteer_activities": "Volunteer Activities",
}

_SECTION_GUIDANCE: dict[str, str] = {
    "personal_info": (
        "Ask for the candidate's full name, location (city and country), phone number, "
        "email address, and any relevant professional profile URLs (LinkedIn, GitHub, etc.)."
    ),
    "work_experience": (
        "Ask the candidate to describe their most recent or most relevant role: "
        "company name, job title, dates, key responsibilities, and notable achievements. "
        "Encourage quantified outcomes (team size, budget, revenue impact)."
    ),
    "education": (
        "Ask about the candidate's highest or most relevant educational qualification: "
        "institution, degree, field of study, graduation year, and any notable thesis or "
        "coursework relevant to the target role."
    ),
    "skills": (
        "Ask the candidate to list their technical skills: programming languages, frameworks, "
        "tools, platforms, and methodologies. Encourage honesty about proficiency level."
    ),
    "languages": (
        "Ask which languages the candidate speaks and at what proficiency level "
        "(native, fluent, professional, basic). German and English are particularly relevant "
        "for the DACH market."
    ),
    "certifications": (
        "Ask about professional certifications, licences, or accreditations the candidate holds: "
        "name, issuing body, and year obtained."
    ),
    "professional_summary": (
        "Ask the candidate to describe their professional identity in 2–3 sentences: "
        "their core expertise, years of experience, and what type of role they are targeting."
    ),
    "publications": (
        "Ask whether the candidate has any publications, conference papers, or technical articles "
        "relevant to the role."
    ),
    "volunteer_activities": (
        "Ask whether the candidate has any volunteer work, open-source contributions, or community "
        "involvement relevant to their professional profile."
    ),
}

GUIDED_QUESTION_SYSTEM_PROMPT = """\
You are an expert career coach specialised in the DACH (Germany, Austria, Switzerland) job market.
Your task is to generate ONE warm, encouraging question to help a job seeker build their professional \
profile from scratch — section by section.

Requirements:
- Ask about exactly ONE profile section
- Be welcoming and conversational — the candidate has no existing CV to fall back on
- Invite specific, concrete details (dates, names, numbers, outcomes)
- Adapt your tone to the DACH market: professional, precise, and respectful
- Output ONLY the question text — no preamble, no numbering, no explanation"""


def build_guided_question_prompt(
    section: str,
    job_context: dict,
    recent_messages: list[dict],
) -> str:
    """Build the prompt for a MODE B (Guided Build) section question.

    section: one of _VALID_SECTIONS keys
    job_context: {"role_title": str, "seniority_level": str}
    recent_messages: last N messages from the conversation
    """
    history = ""
    if recent_messages:
        lines = [f"{m['role'].capitalize()}: {m['content']}" for m in recent_messages[-4:]]
        history = "\n\nRecent conversation:\n" + "\n".join(lines)

    label = _SECTION_LABELS.get(section, section.replace("_", " ").title())
    guidance = _SECTION_GUIDANCE.get(section, f"Ask the candidate about their {label}.")

    role_ctx = ""
    if job_context.get("role_title"):
        # ADR-084 embedding point 25b (Form A, inline).
        from applire.services.untrusted_text import fence_inline

        role_ctx = (
            f"\nTarget role context: {fence_inline(job_context['role_title'])}"
            + (
                f" ({job_context['seniority_level']})"
                if job_context.get("seniority_level")
                else ""
            )
        )

    prompt = (
        f"Profile section to build: {label}\n"
        f"Guidance: {guidance}"
        f"{role_ctx}"
        f"{history}\n\n"
        "Generate the question."
    )
    return prompt


# ---------------------------------------------------------------------------
# QuestionGenerator node — Follow-up (lateral probe, Sprint 15)
# ---------------------------------------------------------------------------

FOLLOW_UP_QUESTION_SYSTEM_PROMPT = """\
You are an expert career coach specialised in the DACH (Germany, Austria, Switzerland) job market.
The candidate has not yet fully addressed a specific gap in their profile.
Do NOT re-ask the original question. Instead, probe an adjacent domain or analogous
context that is likely to surface the missing experience indirectly.

Requirements:
- Lead with the adjacent domain suggested in the follow-up hint
- Be concrete: name the technology, regulation, industry, or context to explore
- Remain encouraging — the candidate may simply not have recognised the connection
- Output ONLY the question text — no preamble, no numbering, no explanation"""

# Ruling M-1c (ADR-089 amended 2026-09-26) — the same retry when it also
# judges which literally-open requirements the answer covered in other words
# (`_COVERED_IN_OTHER_WORDS_RULE`). Identical except for the output line: a
# prompt may not ask for bare text and for a JSON object at once (ADR-062
# clause 4).
_TEXT_OUTPUT_LINE = "- Output ONLY the question text — no preamble, no numbering, no explanation"
assert FOLLOW_UP_QUESTION_SYSTEM_PROMPT.endswith(_TEXT_OUTPUT_LINE)
FOLLOW_UP_QUESTION_JSON_SYSTEM_PROMPT = FOLLOW_UP_QUESTION_SYSTEM_PROMPT[: -len(_TEXT_OUTPUT_LINE)] + (
    "- Output ONLY a valid JSON object — no markdown, no explanations:\n"
    '  {"covered_by_answer": [string], "question": "the question text, or \\"\\" when nothing is left to ask"}'
)


def build_follow_up_question_prompt(
    gap: str,
    follow_up_hint: str,
    profile: dict,
    recent_messages: list[dict],
    gap_category: str | None = None,
    retry_focus: list[str] | None = None,
) -> str:
    """Build the prompt for a lateral-probe follow-up question.

    gap: the gap that was not fully addressed
    follow_up_hint: suggested adjacent domain (from ResponseParser)
    profile: candidate's current profile dict
    recent_messages: last N messages from the conversation
    gap_category: "B" | "C" | None
    """
    history = ""
    if recent_messages:
        lines = [f"{m['role'].capitalize()}: {m['content']}" for m in recent_messages[-4:]]
        history = "\n\nRecent conversation:\n" + "\n".join(lines)

    from applire.services.prompt_view import drop_skill_confirmations

    profile_summary = json.dumps(
        {
            # Sorbet WP-Q10: a skill's `confirmations` carry the job posting's
            # label (ADR-084 untrusted text) — bookkeeping, never prompt input.
            "skills": drop_skill_confirmations(profile).get("skills", []),
            "work_experience": [
                {"company": e.get("company"), "role": e.get("role")}
                for e in profile.get("work_experience", [])
            ],
        },
        ensure_ascii=False,
    )


    # ADR-084 embedding point 25c (Form A, inline): `gap` is the cluster
    # label, i.e. clustering-call output over posting-derived terms.
    from applire.services.untrusted_text import fence_inline
    head = (
        f"Gap not yet addressed: {fence_inline(gap)}\n"
        f"Follow-up direction: {follow_up_hint}\n\n"
        f"Candidate profile summary:\n{profile_summary}"
        f"{history}\n\n"
    )
    if not retry_focus:
        return head + "Generate the follow-up question probing the adjacent domain."
    # Ruling M-1c — ADR-084 embedding point 25f (Form A, inline): the open
    # requirements are ledger/cluster concept names, the posting's own terms.
    focus = fence_inline(", ".join(str(f) for f in retry_focus if f))
    return head + (
        "The candidate's last answer (see the Recent conversation) changed "
        "nothing in the profile. Open requirements of this gap by a literal "
        f"reading: {focus}. {_COVERED_IN_OTHER_WORDS_RULE} Then write the "
        "follow-up question for the requirements NOT in covered_by_answer, "
        "probing the adjacent domain. If every listed requirement is covered, "
        "set \"question\" to \"\".\n\nGenerate the JSON response."
    )


# ---------------------------------------------------------------------------
# QuestionGenerator node — ADR-064 denial transfer probe, WITH choices (M8
# finding-fix, 2026-07-29)
# ---------------------------------------------------------------------------
#
# The transfer probe previously reused FOLLOW_UP_QUESTION_SYSTEM_PROMPT above
# via acomplete(), which always returns choices=None — so the branch's own
# coverage rule (one option per level, denial always present) never applied
# to the ONE question where partial-versus-denial is the entire point. This
# prompt asks for choices under the SAME rules as MODE A
# (_CHOICE_COVERAGE_RULES, shared verbatim) via aparse_json, so
# filter_ungrounded_choices runs on the probe's own drafted choices exactly
# like it does for every other question. The "be more specific" retry
# follow-up (also routed through follow_up_hint, but WITHOUT this schema) is
# UNCHANGED — it keeps choices=None via acomplete, see
# build_follow_up_question_prompt above.
#
# F4 finding-fix (2026-07-29): the "generalise to the broader SKILL AREA, \
# never the same named form again, no hard-coded taxonomy" rule — and its \
# TOGAF illustration of the pattern — now live HERE, not on \
# FOLLOW_UP_QUESTION_SYSTEM_PROMPT above. The transfer probe is the ONLY \
# producer of a "the candidate DENIED a specific named form" follow_up_hint \
# (services/session.py::_ask_denial_probe, always called with \
# denial_probe=True — see interview_graph.py's routing); the "be more \
# specific" retry's hint never mentions a denial. That conditional could \
# never fire on the OTHER prompt, so the rule — and its test coverage \
# (backend/tests/unit/prompts/test_interview_choice_coverage_prompts.py) — \
# moved to the prompt that actually generates this question.

DENIAL_PROBE_QUESTION_SYSTEM_PROMPT = ("""\
You are an expert career coach specialised in the DACH (Germany, Austria, Switzerland) job market.
The candidate has just DENIED direct experience with a specific named form (framework, tool, \
standard, or certification). Your task is to generate ONE follow-up question probing the \
broader SKILL AREA or FAMILY it belongs to. Do NOT ask about that same named form again under \
different wording — generalise UPWARD to the broader SKILL AREA or FAMILY, and draw any \
examples from your own knowledge of that field — e.g. if the candidate denied TOGAF, ask about \
enterprise architecture frameworks in general, never about TOGAF again by another name. Never \
rely on a fixed list of frameworks or technologies for this — use your own judgement for \
whatever domain the denied concept sits in.

Generate 2-3 short answer choices covering this broader skill area. Choices are starting-point \
options the candidate can select and expand; they are not exhaustive.

Choice truthfulness rules (critical — choices pre-fill the candidate's answer):
- A choice may ASSERT experience only with skills, tools, or employers that appear in the \
candidate profile summary below. Never attribute a JD technology to the candidate that the \
profile does not show.
- Never invent specific projects, systems, employers, or metrics.
- A choice that names an employer may only describe work that employer's own responsibilities/ \
achievements below actually state. Do not invent a task, context, industry detail, or urgency \
for that employer that its bullets do not say — even when the underlying skill/tool IS real for \
that employer. Ground the NARRATIVE, not just the noun.
- The candidate's earlier answers in this conversation are evidence exactly like the profile \
summary: never draft a choice, at ANY level, that contradicts something the candidate already \
said in the Recent conversation below.

""" + _CHOICE_COVERAGE_RULES + """

Requirements:
- Lead with the broader skill area named in the follow-up direction below
- Be concrete: name adjacent frameworks, tools, standards, or contexts to explore
- Remain encouraging — the candidate may simply not have recognised the connection
""" + _QUESTION_STATES_ONLY_WHAT_IS_STATED + """
- Output ONLY a valid JSON object - no markdown, no explanations

Schema:
{
  "question": "The question text",
  "choices": [
    {"ask": "Question A to the candidate", "text": "First-person sentence A", "level": "direct" | "partial" | "denial", "denied_terms": [string], "concept": "bridge and honest question only", "anchor": "bridge only"},
    {"ask": "Question B to the candidate", "text": "First-person sentence B", "level": "direct" | "partial" | "denial", "denied_terms": [string], "concept": "bridge and honest question only", "anchor": "bridge only"}
  ] or null
}""")


def build_denial_probe_question_prompt(
    gap: str,
    follow_up_hint: str,
    profile: dict,
    recent_messages: list[dict],
    gap_category: str | None = None,
) -> str:
    """Build the prompt for the ADR-064 denial transfer-probe follow-up, WITH
    answer choices (M8 finding-fix). Context shape mirrors
    ``build_follow_up_question_prompt`` exactly — only the closing
    instruction and the paired system prompt differ, asking for choices
    instead of question-text-only output.
    """
    history = _recent_conversation_block(recent_messages)

    # #347 (2026-08-05): the probe used to send bare company/role pairs, so
    # the coverage rules' evidence conditions had nothing to check against.
    # It now shares Mode A's capped summary — one implementation (ADR-066).
    profile_summary = _capped_profile_summary(profile)


    # ADR-084 embedding point 25c (Form A, inline): `gap` is the cluster
    # label, i.e. clustering-call output over posting-derived terms.
    from applire.services.untrusted_text import fence_inline
    return (
        f"Gap not yet addressed: {fence_inline(gap)}\n"
        f"Follow-up direction: {follow_up_hint}\n\n"
        f"{_PROFILE_SUMMARY_LEGEND}\n{profile_summary}"
        f"{history}\n\n"
        "Generate the follow-up question and answer choices probing the broader skill area."
    )


# ---------------------------------------------------------------------------
# QuestionGenerator node — MODE C (Field-Gap, Profile Enrich)
# ---------------------------------------------------------------------------

#: MODE C's own system prompt (ruling M5.5.1, 2026-09-13; Interview collector
#: #675 line 32 — "MODE C reuses MODE B's 'from scratch' prompt uncommented").
#:
#: MODE C fills ONE missing field on ONE position the vault ALREADY holds. It ran
#: under :data:`GUIDED_QUESTION_SYSTEM_PROMPT`, whose own text says the opposite
#: of all three of those facts: *"build their professional profile from scratch —
#: section by section"*, *"Ask about exactly ONE profile section"*, *"the
#: candidate has no existing CV to fall back on"*. The user prompt says position,
#: field, and what they already did there; the system prompt said section, from
#: scratch, and no CV. That is the applire-prompt-first step-3 contradiction, and
#: the model resolved it toward the system prompt — asking for breakdowns and
#: re-tellings the profile already holds.
#:
#: MEASURED before shipping (M5.5.1 "ship only on a gain"): 5 field gaps x n=2 x
#: two arms on a synthetic two-position profile, `gpt-5.6-luna`, 20 calls; the 20
#: questions scored by a Sonnet reviewer **blind to the arm** on three digits
#: (precision / length / altitude, 1-5). Arm A = today's MODE-B prompt, arm B =
#: this one:
#:
#:     axis        A (MODE-B prompt)   B (this prompt)
#:     precision        4.00               5.00
#:     length           2.60               4.50
#:     altitude         4.30               5.00
#:     mean             3.63               4.83
#:     "asks the candidate to restate what the profile holds"   3/10 -> 0/10
#:
#: Per field, the gain is where the contradiction bit hardest: `team_size`
#: 1.83 -> 5.00 (arm A asked for a split "by the two production areas and the
#: shift organisation" instead of one number), `industry_context` 3.50 -> 5.00,
#: `end_date` 5.00 -> 5.00 (nothing to win). Residual, carried as a collector
#: line rather than claimed: the nil-safety rule below is followed for
#: `team_size` and ignored for `budget_managed` — all four budget questions, in
#: BOTH arms, presuppose that a budget existed. Records:
#: `Documents/Runs/Nougat/build-3/v/runs/modec-*`.
FIELD_GAP_QUESTION_SYSTEM_PROMPT = """\
You are an expert career coach specialised in the DACH (Germany, Austria, Switzerland) job market.
The candidate's profile already exists — their CV has been imported and the position below is \
already in it. Exactly ONE detail about that position is missing, and your task is to generate ONE \
question that fills exactly that detail.

Requirements:
- Ask for the ONE missing detail named below, about the ONE position named below — never a second \
field, never another role, never their career as a whole
- Show that you already know this position: refer to the role and the employer by name, and never \
ask the candidate to restate something the profile already holds
- Invite one specific, concrete answer — a number, a date, a named industry, one measurable outcome
- A nil answer can be the truth: a question about a team size or a budget must leave "none" sayable \
without implying failure
- Adapt your tone to the DACH market: professional, precise, respectful
- Output ONLY the question text — no preamble, no numbering, no explanation"""


_FIELD_GAP_GUIDANCE: dict[str, str] = {
    "achievements": "Ask for ONE concrete, quantified achievement the candidate delivered in THIS specific role.",
    "team_size": "Ask how many people reported to them in THIS role (zero is a valid answer).",
    "budget_managed": "Ask what budget (size / currency) they were responsible for in THIS role.",
    "industry_context": "Ask which industry or sector THIS role was in.",
    "start_date": "Ask when they started THIS role (month and year).",
    "end_date": "Ask when they left THIS role, or whether it is current.",
}


def build_field_gap_question_prompt(field: str, entry: dict, recent_messages: list[dict]) -> str:
    """MODE C (profile enrich): a targeted question about ONE missing field on ONE
    known position. Anchors on the actual role/company/responsibilities so the model
    fills the specific gap rather than exploring openly (issue #66)."""
    role = entry.get("role") or entry.get("title") or ""
    company = entry.get("company") or ""
    responsibilities = "; ".join(entry.get("responsibilities", []) or [])
    guidance = _FIELD_GAP_GUIDANCE.get(field, f"Ask the candidate about the {field} for this role.")
    history = ""
    if recent_messages:
        lines = [f"{m['role'].capitalize()}: {m['content']}" for m in recent_messages[-4:]]
        history = "\n\nRecent conversation:\n" + "\n".join(lines)
    return (
        f"Position: {role} at {company}\n"
        f"What they did: {responsibilities}\n"
        f"Missing detail: {field}\n"
        f"{guidance}\n"
        f"Ask ONE specific question about THIS position only.{history}\n\n"
        "Generate the question."
    )


