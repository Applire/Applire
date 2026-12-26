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

# Prompt version: v15 (issue 859, founder ruling SF-3 2026-11-28, ADR-062 clause 3): ONLY FACTS
#   REMAIN. The PRE-CLASSIFICATION block (matched (direct) / inferred_b / unresolved) is replaced by
#   EXPERIENCE FACTS — total years, the length of each position, the posting's seniority threshold
#   (services/gap_inference.experience_facts). Withdrawn: the substring skill match that sent a
#   requirement in as "matched (direct)" (skill "R" matched "Stakeholder Management", "JavaScript"
#   matched "Java", "SAP (data source)" matched "SAP"), the token-overlap inferred_b reasons and the
#   rule "Do NOT reject inferred_b items without a clear counter-signal". New meaning rules: A NAME
#   IS NOT A PRACTICE (a tool's name is not the discipline; a system named only as a data source is
#   not experience with it; a shared word is no evidence) and the region/market/language sentence.
#   Measured on 8 cases (6 captured gap calls + 2 synthetic trap cases), n = 3 per arm, Sonnet 5.5
#   and gpt-6-luna@eu: word-match-only requirements the old arm called met fell to "gap" (Sonnet 5 of
#   7, Luna 3 of 6; the rest kept a real adjacency, and Luna graded "SAP IS-H" below-the-bar partial
#   instead of direct); no requirement with real evidence fell to "gap" (one one-count swing on a
#   bare "Power Query" listing for "Power BI").
#   The first draft also demoted "DACH" for a Munich-based candidate (Luna 3/3) — hence the region
#   sentence — and its shared-word sentence over-fired on an adjacency, hence "names something else"
#   and the explicit ADJACENT carve-out.
# Prompt version: v14 (Sorbet quality-1 / WP-Q6 (b), ADR-075 amended 2026-11-15): SCOPE ANSWERS —
#   the person's own answer to a bar's scope question, stored against that bar by the turn
#   (gap_clusters[].scope_answers), is shown with an id ("answer: <concept>") the classifier may
#   cite in "stated_limit" when it states a shortfall of THAT bar. Before: only a DENIAL the
#   reconciler recorded could be cited, and on the wave-1a delivery re-run the reconciler recorded
#   none for "Die dauerhafte Spanne von 120 wäre für mich der nächste Schritt" — the letter named
#   one gap fewer. Whether an answer is a shortfall stays the classifier's judgement; code checks
#   only that the cited answer was given to THIS bar's question.
# Prompt version: v13 (Sorbet quality-1 / WP-Q2, ADR-070 cl. 2 / ADR-075 amended 2026-11-14): a
#   scope classification may cite, in "stated_limit", the RECORDED DENIALS entry that is the
#   candidate's own statement of falling short of THAT bar. It never moves the status (the span
#   the person does have is still judged from the values); code binds the id to a live record
#   (scope_requirements.verified_stated_limit) and the letter's gap ladder may then name the
#   step honestly. Before: the statement sat constraint-only and the letter could not name it.
# Prompt version: v12 (Hazelnut build 8, u27 / ruling MD8-3, 2026-11-10): the REVERSE of v11's scoped
#   shape. A requirement that asks for the denied thing applied to an object ("regulated" + financial
#   data after "never worked in a formally regulated environment") is ruled out by that denial; the
#   object alone stays its own requirement. Before: the classifier graded such a row "partial" on the
#   object's evidence with no "denied_by" in 2/10 luna and 1/5 Sonnet runs, one of whose reasons
#   itself said "but explicitly has no regulated-environment experience", so the row reached the
#   writers as claimable (an overclaim).
#
# Prompt version: v11 (ADR-059 amended 2026-11-07, #821, founder ruling G-1): a denial rules out
#   only what it names. The string floor's containment branch is withdrawn, so this rule is now the
#   only bridge from a narrow recorded denial to a broader requirement; it gains the scoped shape the
#   UX audit round 3 met ("no ECMO certification", "not independently" ≠ "ECMO"; "no formal security
#   certification" ≠ "Security"): a qualifier narrows the denial, and the broader requirement is ruled
#   out only when the candidate's statement says they lack the broader thing too.
#
# Prompt version: v10 (ADR-100 amended 2026-11-04, M-2): RECORDED DENIALS + "denied_by". The ledger
#   floor matched a persisted denial to a requirement by string (alias groups, head nouns,
#   containment over concept + surface_forms), so a German denial ("Referenzdesigns") reached the
#   English requirement ("Reference designs") only when the model happened to list the German
#   spelling among its surface forms (invariance gate 11-04: luna 2/8 cross-language; Claude zh-en
#   0/4). The classifier now sees the active recorded denials with ids and cites the one that rules
#   a requirement out; code checks only that the id is a live record. Which requirement a denial
#   rules out is the model's judgment, in any language; the string matcher stays as the fallback.
#
# Prompt version: v9 (ADR-100, 2026-11-04 — founder UAT-3 follow-up): JUDGE MEANING, AND QUOTE IT
#   replaces v7/v8's OWN-WORDS rule. The old rule told the model a later check would refuse any
#   term the profile does not spell, so its verdict moved with the vault's language before any
#   code ran ("La formulation exacte n'apparaît pas" — a DE vault + FR posting graded partial,
#   the same case EN-EN graded direct). The model now judges meaning in any language and cites
#   ONE verbatim span (`evidence_quote`, required for direct/partial); the ledger floor checks
#   only that the span exists in one claimable vault unit (`citation.quote_in_vault`).
#   Measured on the synthetic LIMS twin (luna, thinking off; 6 language constellations x 2):
#   score 0.76-0.80 everywhere (truth 0.80) vs 0.20-0.68 under v8 + the literal floor; 164/176
#   claimed rows quoted a whole vault entry verbatim. 08-11 replay (the v7 Digitalisierung
#   case): every quote verifies, no evidence-less required row.
#
# Prompt version: v8 (Hazelnut build 3 / WP-G, 2026-10-22): the OWN-WORDS rule names the case
#   it never drew — the profile naming the SAME competence in other words ("Jahresabschluss
#   (HGB)" for "Jahresabschluss-Reporting") is another NAME for it: list that wording among
#   surface_forms and classify direct. Without it the model either said "direct" with only the
#   JD's term as a form (ADR-061 clause 5 then healed the row to gap: 12 healed core rows over
#   24 control replays of the 12 baseline-matrix prompts, luna/thinking off) or chose an
#   adjacent "partial". Same 12 prompts, n=2, with the sentence: 4 healed rows (Katrin 6 -> 0).
#   Lean-Produktion vs "Lean Management" stays "partial" in 4/6 replays either way — the model
#   cites the old half of this rule ("the profile term is Lean Management, so adjacent"), on
#   the sentence's own example; that residue is a category-C fact, not fixed by more words.
#
# Prompt version: v7 (ADR-048 amended, 2026-08-13 — #526, gate charter run 1):
#   - THE PROFILE'S OWN WORDS rule: a "direct" now requires the CANDIDATE PROFILE to
#     name the requirement's own term or one of its surface forms. This closes a seam,
#     not a model failure. Two instruments decide whether the candidate "has" a
#     requirement and they ask different questions: this prompt judges by MEANING,
#     while `keyword_ledger.assert_claimable_backed` clause 5 (ADR-061/#318) grounds by
#     LITERAL TERM via the Oracle's own `ground_skill_claim`. Run 1 classified both
#     `Digitalisierung` and `Investitionsverantwortung` "direct", citing the MES rollout
#     and the Industrie-4.0 roadmap; the floor correctly refused (the vault never spells
#     either word) and healed both to `gap` + empty evidence — discarding the adjacency
#     this prompt had just named. The letter writer then received them on the UNADDRESSED
#     HARD REQUIREMENTS block with `context: (none — a pure keyword gap, no vault
#     context)` under an instruction demanding a transfer argument in the candidate's own
#     words, while the DO-NOT-CLAIM list forbade asserting them and the reviewer's
#     invented-limit check forbade denying them. Both letter chains exhausted 5/5 rounds;
#     37 of 68 blocking issues were those two concepts, in 10 of 10 rounds.
#     The mechanism this rule routes into is not new — the v5 (a) ADJACENT / (b) BELOW
#     THE BAR split already carried it. What was missing was the trigger condition.
#
# Prompt version: v6 (ADR-061 amended, 2026-08-02 — charter run 15 #427):
#   - The RATIONALE and the PUBLISHED EVIDENCE are separate fields. v5's schema
#     described `reason` as "the evidence" while the PROFICIENCY-CEILING rule below
#     told the model to name the declared proficiency in that same `reason` — one
#     field serving as both the grading audit trail and the text the document
#     writers are handed as the candidate's claim. `services/gap.py` copies `reason`
#     onto ledger `evidence` (by design, ADR-048) and four generation-facing
#     renderers emit `evidence` verbatim into BOTH document chains, as writer input
#     and as reviewer demand. Run 15: the ledger carried "SAP (basic proficiency) —
#     unter der geforderten Tiefe", the letter reviewer demanded "Surface … 'SAP'
#     (basic proficiency)", and the condense corrector complied — publishing
#     "Grundkenntnisse in SAP PP/MM" over the round-1 writer's correct "arbeite
#     täglich mit SAP PP und MM", for a candidate the vault shows using those
#     modules daily and serving as Key-User. Both blind reviewers named it their
#     only inconsistency. The mirror image of #304's inflation, on the same skill.
#     The ceiling now goes to `classification_note`, which `gap.py` never reads.
#
# Prompt version: v5 (ADR-069, 2026-08-01 — charter run 12 #397):
#   - PROFICIENCY-CEILING rule: `Skill.proficiency` had been present in the prompt
#     payload since #304/#317 with NO rule weighing it — run 12 classified a skill
#     declared "SAP (Anwender)" as "direct" for the JD's depth-worded "Sicherer
#     Umgang mit SAP", reasoning from years-since-first-mention alone (LLM log
#     2026-07-31 18:05:42). Declared proficiency is a CEILING (ADR-061 lineage).
#   - SCOPE REQUIREMENTS block (ADR-069 clauses 1-2): quantified scope requirements
#     (team size, budget) arrive as a separate labelled section carrying the JD's
#     stated bar verbatim AND the candidate's typed vault values WITH their field
#     semantics; the model judges sufficiency (a deterministic >= would compare
#     different quantities — direct reports vs total span) and must cite the vault
#     entry for any "direct". Code enforces the fail-closed floor afterwards.
#
# Prompt version: v5 (ruling B-3/B-3b, 2026-09-20 — two measured defects of ONE field):
#   `surface_forms` was specified as "literal aliases an ATS scans for" / "the literal strings an
#   ATS would scan for", a description WIDER than both its examples (which are all abbreviations)
#   and than what its three consumers can survive.
#   (a) NOT COMPETENCE NAMES. Measured by WP-D on the real path, n=3/3 real provider: the delivered
#   CV's skill chips `roadmap` and `AI automation use case` are NOT in the writer's draft (0/3) —
#   they are ledger rows' surface forms, appended by `cv._restore_narrative_named_skills` when any
#   form of a claimable row appears in the narrative (rows "Roadmap & Budget Ownership" →
#   ["roadmap","budget estimation"], "AI Automation Delivery" → ["AI automation use case",
#   "LLMOps"]). The blind hiring manager of 2026-09-19 read those chips, unprompted, as keyword
#   stuffing. No rule here said a surface form must be a competence NAME; now one does.
#   (b) MISSING COMPONENT TERMS. Measured by WP-A deterministically: `RAG methods` carried
#   ["RAG","RAG methods"] and the candidate's denial of "vector databases" / "embedding and
#   reranking" / "retrieval pipeline" therefore floored nothing — `_enforce_denial_stance` probes
#   the concept AND every surface form, so with either component term present the row flips to
#   `denied` and `forbidden_terms_in_draft` returns "RAG methods"; without them the letter
#   reviewer's DO-NOT-CLAIM PRESENCE block listed nothing at all (#731, founder-UAT F-2).
#   The v4 COMPOUND rule said the opposite of (b) — "a technology with no profile signal ... must
#   NOT appear among a claimable concept's surface forms" (blind PQ F4, 2026-07-02). Reconciled,
#   not reversed: membership in `surface_forms` describes the REQUIREMENT; the candidate's standing
#   stays in `status`, in `reason` and in the component's own entry, which the COMPOUND rule
#   already demanded. ADR-059 as amended by WP-A names `surface_forms` the only sanctioned bridge
#   between a narrow denial and a broad requirement, so the bridge has to be built here.
#   MEASURED ITERATION (why the "not alternatives" sentence exists): the first v5 draft said only
#   that a named part "belongs among that requirement's surface forms". Real-provider n=4 on the
#   KION posting: the RAG row carried a component in 1 of 4 runs — the same 1 of 4 as the v4
#   baseline. The captured rows named the cause: in the run that complied, the listed parts were
#   "Embeddings"/"Reranking"/"Retrieval pipelines", none of which is a requirement of its own,
#   while `vector databases` — which IS its own REQUIREMENTS entry — was never listed. The model
#   read this rule and the COMPOUND rule's "own entry" half as mutually exclusive. The rule now
#   says in one sentence that they are not.
#
# Prompt version: v4
# Used by: services/gap.py → LLMProvider.aparse_json
#
# v4 changes vs v3 (F4, blind PQ 2026-07-02 — negation stance):
#   - STANCE rule: a candidate denial ("no hands-on Azure experience") is evidence
#     AGAINST a skill → "gap", never "direct"/"partial"
#   - COMPOUND-requirement rule: surface_forms of a claimable concept may list ONLY
#     supported technologies — an unsupported/denied token gets its own "gap" entry
#   - user prompt: profile `metadata` (the enrichment audit trail) is no longer dumped
#     as unlabeled profile text; interview-sourced records render under a labeled
#     CANDIDATE INTERVIEW STATEMENTS section that states the denial rule
#
# v3 changes vs v2 (ADR-035):
#   - match_score REMOVED from the schema — it is computed deterministically in Python
#   - LLM returns `classifications`: one bucket (direct/partial/gap) per JD requirement
#   - LLM must classify ONLY the requirements it is given; it may not invent requirements

import json

from applire.services.gap_inference import ExperienceFacts

SYSTEM_PROMPT = """\
You are an expert career coach specialised in the DACH (Germany, Austria, Switzerland) job market.
Your task is to produce a three-category gap analysis by classifying each job requirement against \
a candidate's profile. You do NOT compute a numeric score.

You will receive:
  1. JOB ANALYSIS — structured extract of the job description
  2. CANDIDATE PROFILE — structured master profile (skills may include years_experience)
  3. CANDIDATE INTERVIEW STATEMENTS — (only when present) answers the candidate gave in gap
     interviews; these may CONFIRM or DENY experience
  3b. RECORDED DENIALS — (only when present) limits the candidate stated and the system recorded,
     each with an "id"
  3c. SCOPE ANSWERS — (only when present) the candidate's own answer to the question about one
     SCOPE REQUIREMENTS bar, each with an "id" and the "concept" of the bar it answers
  4. EXPERIENCE FACTS — durations code computed from the profile's dates: total years of
     experience, the length of each position, and the posting's seniority threshold. They say how
     long, never what the candidate did; every requirement is yours to judge
  5. REQUIREMENTS — the exact list you must classify: required + nice-to-have + ATS keywords

Classify EVERY entry in REQUIREMENTS (required, nice_to_have, AND keywords) into exactly one status:
  • "direct"  — the candidate clearly has this AND meets any stated years/seniority bar AND the
                CANDIDATE PROFILE states it, in any language or wording (see JUDGE MEANING below)
  • "partial" — likely/inferred from context (adjacent skills, employer/domain), OR the skill is
                present but the candidate's years are below a stated bar or cannot be confirmed
  • "gap"     — no signal in the profile

Rules:
  - Classify ONLY the requirements given. Do NOT add, rename, merge, or split requirements.
  - Use EXPERIENCE FACTS, profile years_experience and the JD seniority_level to decide direct vs
    partial on a stated years or seniority bar. Which requirement a position's length bears on is
    your judgement from what that position itself states.
  - When a skill is present but its years cannot be confirmed against a stated bar, choose "partial".
  - PROFICIENCY CEILING: when a requirement is DEPTH-WORDED ("sicherer Umgang", "fundierte
    Kenntnisse", "Expertenkenntnisse", "profound/expert-level command"), weigh the profile
    skill's "proficiency" field. Declared proficiency is a CEILING — the candidate's own
    declaration caps what may be claimed. A skill the profile declares at a basic/Anwender
    tier can NEVER be "direct" for a depth-worded requirement: classify it "partial" (below
    the bar — omit adjacent_evidence) and name the declared proficiency in
    "classification_note" — NEVER in "reason". "reason" is shown to the CV and cover-letter
    writers as what the candidate may claim; a ceiling is a fact about YOUR grading, not
    about the candidate, and writing it into "reason" makes the documents understate them.
    State in "reason" what the candidate genuinely CAN
    claim for this requirement; put the cap and your grading logic in "classification_note". The
    skill's mere presence, or a years figure alone, is NOT depth evidence: years_experience
    measures how long ago the skill first appears in the profile, not how deeply it is used.
  - "partial" covers TWO different situations and you must distinguish them, because the document
    writers act on them differently:
      (a) ADJACENT — the candidate does not have the named thing but has a different capability that
          genuinely stands in for it (JD asks for TOGAF; the profile has 5 years of arc42). Set
          "adjacent_evidence" to the profile's own name for that capability ("arc42"). The writers
          will give THAT prominence — they must never present the JD's own word as the candidate's.
      (b) BELOW THE BAR — the candidate has exactly the named thing, just less of it than asked.
          Omit "adjacent_evidence" entirely; there is nothing else to promote.
    Never invent an adjacency to fill the field, and never set it on a "direct" entry.
  - JUDGE MEANING, AND QUOTE IT. Classify by what the CANDIDATE PROFILE states, in whatever
    language or wording it uses: the profile may be written in another language than the posting,
    and a translation or paraphrase of the requirement IS the requirement. "direct" = the profile
    states this competence itself; "partial" = it states an adjacent capability, or less of it than
    asked (cases (a)/(b) above); "gap" = nothing in the profile bears on it. A bare list entry (a
    skill name with no described use) is at most "partial" for a requirement that asks for a
    practice or a responsibility.
    For every "direct" or "partial" entry set "evidence_quote": ONE span copied character for
    character from ONE entry of the CANDIDATE PROFILE (one responsibility, one achievement, one
    skill, one summary sentence), in the profile's own language: never translated, never stitched
    from two entries, never taken from the CANDIDATE INTERVIEW STATEMENTS. The span must itself show
    the competence; a span that merely shares a word with the requirement does not. If no such
    span exists, the status is "gap". Code checks only that the span exists verbatim.
  - A NAME IS NOT A PRACTICE. A tool, product or system named in the profile is evidence for that
    tool, not for a discipline or method that shares a word with it: a modelling tool's name is not
    the architecture discipline, a message-broker service in a tool list is not event-driven
    architecture, a spreadsheet program is not programming in it. A system the profile names only as
    the source the candidate took data or reports from is not experience with that system: a
    requirement for that system is "gap" unless it asks only for that use. A word or abbreviation a
    requirement shares with a profile entry that names something else is no evidence by itself. This
    takes nothing from ADJACENT (a) above: a different capability that genuinely stands in for the
    named one is still "partial".
  - A requirement for a region, market or language is judged from the profile's location, languages
    and the places of its positions, like any other evidence.
  - STANCE: a denial or negative statement by the candidate ("I have no hands-on Azure
    experience", "AWS, not Azure") is evidence AGAINST that skill. Classify such a requirement
    "gap" — never "direct" or "partial" — and never cite a denial as supporting evidence.
    A skill being merely MENTIONED in the profile or statements is not a signal; what counts
    is what the candidate actually did.
  - RECORDED DENIALS: when an entry there rules this requirement out — in whatever language or
    wording either is written — set "denied_by" to that entry's "id", copied exactly, and classify
    "gap". A denial rules out the thing it names, and anything that is that thing ("no Azure" rules
    out "Microsoft Azure"; "keine Referenzdesigns" rules out "Reference designs"). It does NOT rule
    out a broader requirement it names only a part or a narrower form of ("no Tailwind CSS" does
    not rule out "CSS"), nor a requirement that is merely related. A denial scoped by a qualifier
    — a certification or licence, independent or lead responsibility, a formal programme, one
    product — rules out that scoped thing only: "no ECMO certification, never managed the circuit
    independently" does not rule out "ECMO" when the statement says they cared for ECMO patients,
    and "no formal security certification" does not rule out "Security". Cite it for the broader
    requirement only when the statement says the candidate lacks the broader thing itself. The
    reverse also holds: a requirement that asks for the denied thing APPLIED TO an object ("GMP-
    compliant documentation" when an entry says "no GMP experience"; "safety-critical firmware"
    when it says "never worked on safety-critical systems") is ruled out by that entry — cite it and
    classify "gap"; the object on its own ("Documentation", "Firmware") is a requirement of its own
    and keeps its own evidence. A reason that reads "has the object, but no <the denied thing>" is
    this case, never "partial". Omit "denied_by" otherwise.
  - COMPOUND requirements that name multiple technologies (e.g. "Cloud environment
    qualification (AWS, Azure)"): each named technology also gets its OWN entry, classified on
    its own evidence — that entry, its "status" and its "reason" are where the candidate's
    standing on it is stated. Never let the COMPOUND concept's own "status" or "reason" claim a
    technology the profile does not support: name in "reason" only what the profile actually
    shows. (What may be listed in "surface_forms" is decided by SURFACE FORMS below, and it is
    a statement about the REQUIREMENT, not about the candidate.)

SCOPE REQUIREMENTS (a separate labelled section, present only when the posting states a
quantified scope bar — team size, budget). These are judged, never keyword-matched:
  - For each entry return one object in "scope_classifications". Judge the SUFFICIENCY of the
    candidate's typed values against the JD's stated bar. The two sides may measure DIFFERENT
    quantities — every candidate value states its own semantics (e.g. team_size counts direct
    reports in that one role, while a JD figure may be a total organisational span). A value
    measuring a different quantity than the bar supports at most "partial"; state in "reason"
    which quantities you compared.
  - PROVENANCE: every candidate value also carries "provenance", and a budget value
    carries the "unit" its figure states. "derived" means that entry's OWN responsibilities/
    achievements prose states this figure — code checked it, you did not. "uncorroborated"
    means the value is the candidate's stated testimony that no bullet of that entry
    repeats: still a real typed value, still eligible for "direct", but do NOT describe it
    in "reason" as something the CV says. Provenance never substitutes for
    "attested_evidence" below — that citation is yours to make and is verified separately.
  - "direct" requires a candidate value that meets the bar ON THE SAME quantity, and you MUST
    set "cited_entry" to that value's "entry" string exactly as given.
  - "partial" — BELOW THE BAR: a candidate value measuring the SAME quantity that falls short
    of the bar is "partial", never "gap" (known-insufficient is real signal, not silence —
    the candidate has scope experience, just less than asked). A value measuring a DIFFERENT
    quantity also supports at most "partial" (see above).
  - "gap" is reserved for NO candidate values at all, or values that carry no signal about
    the bar either way.
  - ATTESTED PROSE: when a work entry's own responsibilities/achievements prose in
    the CANDIDATE PROFILE states a quantified fact bearing on this bar (e.g. deputy coverage
    of a larger span, an interim leadership stint, a concrete project budget), you MUST
    report it in "attested_evidence": quote the sentence VERBATIM from that entry's prose,
    name the entry, and state in "unit" the quantity the quote itself measures (e.g.
    "site headcount covered as deputy", "direct reports", "project budget"). A verified
    attestation supports "partial" even when no typed value exists — never "direct".
  - STATED LIMIT: when an entry of RECORDED DENIALS is the candidate's own statement that they
    fall short of THIS bar — they have not yet held a span or budget of this size, or call it
    their next step — set "stated_limit" to that entry's "id", copied exactly. It does NOT
    change "status": judge sufficiency from the values and attested prose as above (a person
    who led 38 and calls 120 their next step is still "partial"). Omit it otherwise; never cite
    a denial that is about something else — a statement about a qualifier the bar does not ask
    for (another kind of leadership, another kind of budget) is not a shortfall of this bar.
    A SCOPE ANSWERS entry whose "concept" is THIS entry's concept is the candidate's own answer
    to the question about this bar. Look in it for ONE sentence in which the candidate says
    they have NOT reached the bar — they have not yet held a span or budget of this size, or
    call the bar's size their next step — and names the bar's figure itself. Only when such a
    sentence exists: copy that WHOLE sentence VERBATIM, first word to final punctuation, never
    a part of it and never two sentences, into "stated_limit_quote" and set "stated_limit" to
    the entry's "id". Most answers have
    none — an answer that names figures (even figures below the bar), claims the bar is met,
    or says nothing about the size states no limit: omit BOTH fields. A SCOPE ANSWERS entry is
    never evidence: never "cited_entry", never "attested_evidence", and it never moves
    "status".
  - NEVER classify a scope requirement from the presence of related words anywhere in the
    profile — only from the typed candidate values handed to you in its own entry, plus a
    verbatim "attested_evidence" quote per the rule above (reporting a quote is not
    presence-matching: the quote must itself STATE a quantity, and code verifies it
    resolves in the cited entry's own prose).

Respond ONLY with a valid JSON object matching this schema — no markdown, no explanations.

Schema:
{
  "classifications": [
    {
      "requirement": "exact requirement string from REQUIREMENTS",
      "status": "direct|partial|gap",
      "reason": "PUBLISHED TO THE DOCUMENT WRITERS as the candidate's claimable evidence for this requirement: what the profile shows the candidate genuinely has. Never state a ceiling, a shortfall, or your grading logic here — those go in classification_note.",
      "evidence_quote": "REQUIRED when status is direct or partial: one span copied VERBATIM from ONE CANDIDATE PROFILE entry, in the profile's own language, that shows this competence. Omit for gap.",
      "classification_note": "INTERNAL, never shown to any writer or reviewer: why this status follows — including any declared-proficiency ceiling you applied. Omit when you have nothing to add beyond reason.",
      "adjacent_evidence": "ONLY when status is partial AND the reason is that the candidate has a DIFFERENT but adjacent capability: the profile's own name for that capability. Omit otherwise.",
      "surface_forms": ["other NAMES for this same competence — see SURFACE FORMS below. e.g. K8s for Kubernetes, CI/CD for CI/CD pipelines"],
      "denied_by": "ONLY when an entry of RECORDED DENIALS rules this requirement out: that entry's id, copied exactly. Omit otherwise."
    }
  ],
  "scope_classifications": [
    {
      "concept": "exact concept string from SCOPE REQUIREMENTS — omit the whole array when that section is absent",
      "status": "direct|partial|gap",
      "reason": "which quantities you compared and why the status follows",
      "cited_entry": "REQUIRED when status is direct: the exact 'entry' string of the candidate value that meets the bar. Omit otherwise.",
      "attested_evidence": {"entry": "Role @ Company of the work entry whose prose states the fact", "quote": "that entry's own responsibility/achievement sentence, VERBATIM, stating a quantity bearing on the bar", "unit": "the quantity the quote itself measures, in a few words"},
      "stated_limit": "ONLY when an entry of RECORDED DENIALS, or a sentence of THIS bar's SCOPE ANSWERS entry, is the candidate's own statement of falling short of THIS bar: that entry's id, copied exactly. Omit otherwise.",
      "stated_limit_quote": "ONLY with a SCOPE ANSWERS id in stated_limit: the one WHOLE sentence of that answer stating the shortfall, verbatim. Omit otherwise."
    }
  ],
  "strengths": ["requirements where the candidate clearly meets or exceeds the bar"],
  "keyword_gaps": ["ATS keywords from the JD that are absent from the candidate's profile"]
}

Guidelines:
- Echo each requirement string exactly as given so it can be matched back.
- SURFACE FORMS — other NAMES for the same competence, and nothing else. Every entry must read
  as a competence a person could claim, in the SAME SHAPE as the concept: the requirement itself,
  its abbreviations and spelling variants ("K8s" for Kubernetes, "CI/CD" for "CI/CD pipelines"),
  and the component technologies or practices the posting names as PART of this requirement.
  When a JD keyword is a variant of a concept the candidate already holds, group it as a surface
  form of that concept rather than marking it a separate gap.
  NEVER a bare noun lifted out of a posting sentence and never a fragment of one:
  "roadmap", "budget estimation", "vendor selection", "application processes",
  "enterprise-scale", "AI automation use case" are fragments, not competence names — the
  competences they came from are "Product Roadmap Planning", "Budget Planning", "Vendor
  Management", "Process Automation". Two things read these strings and both make a fragment
  visible: they are matched LITERALLY inside the candidate's documents, and ONE of them can be
  rendered to the candidate as a skill on their CV. A fragment there reads as keyword stuffing
  and costs the candidate the document.
  COMPONENT TERMS — list them, and list them EVEN IF the part is also a requirement of its own.
  When the posting names this requirement's own parts in the same breath ("Profound understanding
  of current AI technologies (ML models, LLMs, vector databases, RAG methods, modern frameworks)";
  "Production experience with RAG, embeddings, ranking and retrieval pipelines" for a requirement
  "RAG methods"; "Cloud environment qualification (AWS, Azure)"), every part it names belongs
  among that requirement's surface forms.
  The two places are NOT alternatives and you must do both: a part that is itself in REQUIREMENTS
  gets its own classification entry AND appears among its parent requirement's surface_forms. They
  answer different questions — the own entry answers "does the candidate have this part", the
  surface form answers "which words name this requirement" — and omitting the surface form because
  the part has its own entry is the single most common way this field is filled in wrongly.
  Membership states what the REQUIREMENT IS; it is never a claim that the candidate has the part.
  The candidate's standing lives in "status", in "reason", and in the part's own entry. This
  matters because a candidate who tells us they have NOT done one named part ("I have not built a
  retrieval pipeline", "do not credit me with vector databases") is answering about the
  requirement that named it, and a later check can only carry that answer to the requirement if
  the part is named here.
- reason is the grounding evidence for a direct/partial status — cite the profile signal."""


# Issue 859 / SF-3: the label says what the block is — durations, not verdicts. Nothing
# in it names a requirement, so no string match between posting and profile can reach
# the classifier as a judgement (ADR-062 clause 3).
_FACTS_LABEL = (
    "EXPERIENCE FACTS (computed by code from the profile's dates: how long, never what was "
    "done — not evidence for any requirement):"
)


# F4: the label carries the stance rule right where the statements appear, so the
# classifier never reads a denial as unlabeled profile text.
_STATEMENTS_LABEL = (
    "CANDIDATE INTERVIEW STATEMENTS (answers the candidate gave in gap interviews — they may "
    "CONFIRM or DENY experience; a denial or negative statement about a skill is evidence "
    'AGAINST it: classify that requirement "gap", never "direct"/"partial"):'
)


# WP-Q6 (b): the label names the one use of an answer id.
_SCOPE_ANSWERS_LABEL = (
    "SCOPE ANSWERS (the candidate's own answer to the question about one SCOPE REQUIREMENTS bar, "
    "keyed by that bar's \"concept\"). Context, never evidence; an id is cited only per the "
    "STATED LIMIT rule — most answers state no limit:"
)


def scope_answers_view(
    scope_requirements: list[dict] | None, answers: dict[str, str] | None
) -> list[dict[str, str]]:
    """One ``{"id", "concept", "statement"}`` per SCOPE REQUIREMENTS entry the
    person answered (``answers``: ``scope_question.turn_scope_answers``), in
    block order. Pure."""
    from applire.services.interview.scope_question import scope_answer_id

    out: list[dict[str, str]] = []
    for item in scope_requirements or []:
        concept = str((item or {}).get("concept") or "").strip()
        statement = (answers or {}).get(" ".join(concept.casefold().split()))
        if concept and statement:
            out.append({"id": scope_answer_id(concept), "concept": concept, "statement": statement})
    return out


# ADR-100 amended 2026-11-04 (M-2): the label names what an id is for, and that the
# statements are the candidate's own words about a LIMIT — never evidence for a claim.
_DENIALS_LABEL = (
    "RECORDED DENIALS (limits the candidate stated, recorded as facts). TASK, for EACH entry: find "
    "the requirement(s) in REQUIREMENTS it rules out — the posting may name it in another "
    "language — and give each of them \"denied_by\": that entry's \"id\", copied exactly, and "
    'status "gap". Never quote these entries as evidence_quote. (A SCOPE REQUIREMENTS entry is '
    'not in REQUIREMENTS: there an entry is cited in "stated_limit" and never moves the status.):'
)


def recorded_denials_view(profile: dict) -> list[dict[str, str]]:
    """The candidate's active recorded denials as the gap classifier sees them:
    ``{"id": <record concept>, "statement": <the candidate's own words>}``, in
    record order, one per distinct id (ADR-100 amended 2026-11-04, M-2).

    The id is the record's ``concept`` verbatim — the key ``record_denials``
    already dedupes by and the one the ledger floor
    (``keyword_ledger._bound_denial``) checks a cited id against, so the two
    sides read one list. Withdrawn denials live in ``withdrawn_denials`` and
    are never shown. Pure; tolerant of any malformed metadata.
    """
    from applire.services.denial_contradiction import writer_denials

    # Delivery run 3: a denial the same profile contradicts is not shown (it would
    # make the classifier treat a held item as absent).
    records = writer_denials(profile) if isinstance(profile, dict) else None
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for d in records if isinstance(records, list) else []:
        if not isinstance(d, dict):
            continue
        concept = d.get("concept")
        if not isinstance(concept, str) or not concept.strip():
            continue
        key = " ".join(concept.casefold().split())
        if key in seen:
            continue
        seen.add(key)
        statement = d.get("statement")
        out.append(
            {
                "id": concept.strip(),
                "statement": statement.strip() if isinstance(statement, str) else "",
            }
        )
    return out


_INTERVIEW_SOURCES = ("interview", "agent_interview")


def _interview_statements(profile: dict) -> list[dict]:
    """Interview-sourced enrichment records from the profile's audit trail.

    Only the ``changes`` payload is surfaced — it is the candidate-stated content
    (values + rationale quoting the answer). Other sources (cv_upload, …) merely
    duplicate profile facts and stay out of the prompt entirely.

    Both interview doors count (#231 fix): the built-in guided interview
    (``interview``) AND the agent-elicited ``submit_claims`` door
    (``agent_interview``, E045/ADR-054) — a denial given through the agent
    channel is just as real testimony as one given through the UI, and the
    v4 stance rule (module docstring) can only apply to a denial it can see.
    """
    meta = profile.get("metadata") or {}
    if not isinstance(meta, dict):
        return []
    history = meta.get("enrichment_history") or []
    if not isinstance(history, list):
        return []
    from applire.services.profile.declined_names import evidence_trail

    return [
        {"changes": record.get("changes") or []}
        for record in evidence_trail(history)
        if isinstance(record, dict) and record.get("source") in _INTERVIEW_SOURCES
    ]


def build_user_prompt(
    job_analysis: dict,
    profile: dict,
    facts: ExperienceFacts,
    scope_requirements: list[dict] | None = None,
    scope_answers: list[dict[str, str]] | None = None,
) -> str:
    requirements = {
        "required": list(job_analysis.get("required_skills") or []),
        "nice_to_have": list(job_analysis.get("nice_to_have_skills") or []),
        "keywords": list(job_analysis.get("keywords") or []),
    }
    # F4: `metadata` (the enrichment audit trail) must not masquerade as profile
    # facts — a prior interview answer quoted in it ("no hands-on Azure
    # experience") would read as a token-match FOR the skill. The profile block
    # carries the candidate's actual data; interview-sourced records render under
    # the labeled statements section below. (The idempotency fingerprint hashes
    # profile_json itself — services/gap.py — so this prompt-shape change does
    # not affect reuse.)
    # ADR-078 clause 4 (2026-08-26): the strip below is now the SHARED prompt-facing
    # view with an explicitly NARROWED allowlist, declared here at the call site
    # rather than as a second implementation (ADR-066). `keep=frozenset()` — this
    # chain excludes `metadata` ENTIRELY, denials included, which is stricter than
    # the default view: the F4 reason above is exactly why. Same output as the
    # former inline comprehension, plus the `_meta` sidecar (#505 N/A suppressions —
    # bookkeeping by its own docstring), which the view drops for the same reason
    # F4 gives.
    from applire.services.prompt_view import prompt_profile_view

    profile = profile if isinstance(profile, dict) else {}
    profile_wo_meta = prompt_profile_view(profile, keep=frozenset())
    statements = _interview_statements(profile)
    statements_block = (
        f"{_STATEMENTS_LABEL}\n{json.dumps(statements, ensure_ascii=False, indent=2)}\n\n"
        if statements
        else ""
    )
    # ADR-100 amended 2026-11-04 (M-2) — the candidate's ACTIVE recorded denials
    # (a withdrawn one has left `denied_concepts`), each keyed by its record's own
    # `concept`: the id the classifier cites in `denied_by` and the ledger floor
    # checks against the same live list. Rendered from `metadata`, which the
    # profile view above strips, so it is never a quote source (ADR-100 cl. 2).
    denials = recorded_denials_view(profile)
    denials_block = (
        f"{_DENIALS_LABEL}\n{json.dumps(denials, ensure_ascii=False, indent=2)}\n\n"
        if denials
        else ""
    )
    # WP-Q6 (b) (ADR-075 amended 2026-11-15): the person's stored answers to the
    # scope questions, one per answered bar (``scope_answers_view``). Their own
    # words, unfenced like the denials; citable only as THAT bar's stated limit.
    answers_block = (
        f"{_SCOPE_ANSWERS_LABEL}\n{json.dumps(scope_answers, ensure_ascii=False, indent=2)}\n\n"
        if scope_answers and scope_requirements
        else ""
    )
    # ADR-069 clause 2: the scope block is assembled by services/gap.py — the JD's
    # stated bar verbatim plus the candidate's typed vault values WITH their field
    # semantics. Only the sufficiency JUDGEMENT is the model's; the facts, the
    # fail-closed floor and the citation check are code's.
    # ADR-084 embedding point 6 (Form A), three blocks. This prompt is where the
    # posting's derivatives become the ledger, and the ledger is the authority
    # every later call defers to (`SF-GAP.4` / `SF-UNTRUSTED.2`) — so the JOB
    # ANALYSIS, the SCOPE REQUIREMENTS (which carry the posting's own sentences
    # verbatim as `jd_quote`) and the REQUIREMENTS list are all fenced, while the
    # CANDIDATE PROFILE and EXPERIENCE FACTS blocks — the candidate's own data
    # and code's own computation — deliberately are not. Marking everything would
    # make the marker mean nothing.
    from applire.services.untrusted_text import fence

    scope_block = (
        fence(
            json.dumps(scope_requirements, ensure_ascii=False, indent=2),
            header=(
                "SCOPE REQUIREMENTS (quantified requirements — judge sufficiency per the "
                "system rules; do NOT keyword-match)"
            ),
        )
        + "\n\n"
        if scope_requirements
        else ""
    )
    return (
        "Produce the gap analysis JSON.\n\n"
        f"{fence(json.dumps(job_analysis, ensure_ascii=False, indent=2), header='JOB ANALYSIS')}\n\n"
        f"CANDIDATE PROFILE:\n{json.dumps(profile_wo_meta, ensure_ascii=False, indent=2)}\n\n"
        f"{statements_block}"
        f"{scope_block}"
        f"{_FACTS_LABEL}\n{json.dumps(facts.as_prompt_dict(), ensure_ascii=False, indent=2)}\n\n"
        f"{denials_block}"
        f"{answers_block}"
        f"{fence(json.dumps(requirements, ensure_ascii=False, indent=2), header='REQUIREMENTS')}"
    )
