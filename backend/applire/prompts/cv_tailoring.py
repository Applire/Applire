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

# Prompt version: v12.4 (TF-12, 2026-12-23 — v2 rule 5 gains one sentence: a figure from one
#   employer's entry names that employer in the same summary sentence. Replay of one invented
#   profile with two founder roles, old vs new, n=10 per variant and model: Sonnet 5.5 drafts
#   with the other company's figures and no employer named 11/11 -> 0/19; Luna leaves the
#   figures out in both arms (1/20 -> 0/20). The corrector gains "the document is about the
#   person": given a finding that a figure's measure is not defined, it copied the remark into
#   the bullet, Luna 9/10 and Sonnet 10/10 -> 0/15 and 0/10, the figure kept every time. That
#   finding was constructed; the reviewer was not seen raising it on its own.)
# Prompt version: v12.3 (786:241 Hazelnut build 4 WP-L, 2026-10-24 — rule 5 gains one clause:
#   later summary sentences are noun phrases, never a subjectless verb ("Brings …"), the
#   blind panel's "elliptic profile line". Luna replay of the captured Daniel writer call
#   (build-3 delivery log rec 158), system prompt the only variable, n=5 per arm: subjectless
#   later sentence 4/5 as shipped → 5/5 with a bare prohibition → 0/5 with the noun-phrase
#   examples (as shipped); the German Marcus call (rec 63) 0/5 with it. Size gate: 10586 <
#   reviewer 10590. Runs/Hazelnut/build-4/l/report.md.)
# Prompt version: v12.2 (#786 Hazelnut build 3 WP-L, 2026-10-22 — rule 5 asked for the
#   defect: "third person" produced "Er verbindet …" / "Sie verbindet …" in 16/35 DE Luna
#   corpus CVs. Rule 5 now asks for the CV register (no pronoun, no name, no sentence about
#   the document). Rule 7 + the JD-REQUIRED SKILLS block: the block demanded "each … once"
#   for an acronym AND its expansion while rule 7 forbade listing both — both now ask for
#   ONE entry carrying both forms. Luna replay of 4 captured v2-gate writer calls, n=5 per
#   arm, the rule text the only variable: summary pronoun/frame 15/20 → 1/20 (terse wording
#   without the "Ergänzt" example) → 0/10 with it (as shipped); MES beside its expansion
#   10/10 → 2/10 (0/5 as shipped); SAP beside SAP PP/MM 10/10 → 8/10; ISO 45001 beside
#   Arbeitssicherheit 10/10 → 10/10 (no effect). Size gate: 10487 < reviewer 10590.
#   Runs/Hazelnut/build-3/l/report.md.)
# Prompt version: v12.1 (#759, 2026-10-08 — `build_retry_prompt(document_language=…)`: the
#   TERMINAL corrector is told the document language (it never was; it copied English vault
#   evidence into a German CV after the language pass, CV 1680cd28 records 176/178). The
#   drafting rounds pass nothing and are byte-identical. Measured: see Runs/Strawberry/
#   build-2/fix-e2e5/report.md (replay of record 176 per arm).)
# NOT a prompt version: #455's proposed rule-9 precedence line ("WHEN THE CEILING BINDS,
#   REQUIRED CONTENT IS PLACED FIRST") was written on 2026-09-09, measured, and NOT
#   shipped. Replay of the exact captured writer call that lost the ADR-070 REQUIRED
#   scope fact (2026-08-06 rec 145, byte-identical user prompt, system prompt the only
#   variable, n=5 per arm, scorer validated on the same log's rec-138 positive and
#   rec-145 negative): the prompt AS SHIPPED carried the fact 5/5 on
#   `openai/gpt-5.6-luna`, and so did the arm with the new line — 5/5 vs 5/5, no measured
#   effect, at a cost of 532 characters. The captured loss was produced by
#   `mistralai/mistral-medium-3-5`; on luna the writer honours rule 2's compound clause
#   and fits the fact plus all seven tracked facts into the same 5-bullet ceiling. A rule
#   that changes nothing on the model we ship against is not added (the inverse of
#   ADR-062 clause 3, and of the 2026-08-31 incident where a widened rule reached the
#   model verbatim and was violated in round 1). #455's remaining half is the ADR-051 §3
#   budget question, exactly as PR #663's own comment recommended re-anchoring it.
#   **Attempted a SECOND time and refused again — 2026-09-13, ruling W-3/W-3b.** Measured
#   on the Nougat population this time: the 2026-09-11 delivery run's own captured writer
#   call (`backend/logs/llm/2026-09-11.jsonl` record 128 — the only captured call whose
#   INPUT holds the fact), n=5 per arm, system prompt the only variable, +485 chars.
#   Baseline **4/5**, with the precedence line **2/5** — the rule pointed the wrong way.
#   And the occurrence that motivated the re-attempt was not a ceiling trade at all: the
#   2026-09-10 run's writer call (`2026-09-09.jsonl` record 46) contains the fact ZERO
#   times in 51,885 characters of user prompt, and `28-profile-after-interview.json`
#   carries it zero times either — the interview never elicited it, so nothing competed
#   for a slot. #455's writer half is the ADR-071 sampling-variance residual; the
#   elicitation gap is an Interview-collector line. If a third attempt is proposed, it
#   arrives against TWO refusals on two independent populations, and needs a measurement
#   that beats 4/5 rather than an argument that the rule ought to help.
# Prompt version: v12 (#424 / M5.3.1, 2026-09-13 — rule 10 PROJECTS, AND WHICH CONTAINER,
#   and the response schema gains a TOP-LEVEL `projects` list).
#   applire-prompt-first category A, the highest-yield kind: the single-call writer could
#   not emit a standalone project AT ALL. Its schema carried `work[].projects` and nothing
#   else, while `assemble_tailored_cv` has always accepted `prose["projects"]` — the
#   segmented path fills it from `cv_segmented.PROJECTS_SECTION_SYSTEM_PROMPT`
#   (US187) and the single-call path left it empty, so a vault project tied to no work
#   entry reached the single-call document VERBATIM from the vault via `_nest_projects`'
#   standalone fall-through, untailored, un-reviewed and un-budgeted. Two writers, one
#   assembly, one of them missing a section (ADR-067 clause 2 asks for one contract).
#   Rule 10's wording mirrors the segmented projects writer's own brief so the two paths
#   ask for the same thing, and it carries the ONE CONTAINER constraint the reconciler's
#   rule 2 states vault-side (#424): a project named once belongs in one container. The
#   cross-bin residue stays DETECTED, never deduped — `duplicate-project` in the ATS
#   audit (ADR-082 clause 1: entity identity by NAME is a fact the deterministic layer
#   may compute; deleting one of two project entries is not).
# Prompt version: v11 (#391, 2026-08-28 — rule 7 gains A REQUIREMENT PHRASE IS NOT A
#   SKILL. Charter runs 11-13 (2026-07-31…08-01): the writer put JD-requirement phrases
#   into the skills list with no vault basis — "5 Jahre Controlling-Erfahrung" (a JD
#   requirement string, not a skill) and "Verpackungsindustrie"/"Fertigungsausführungssystem"
#   (an industry name and a Germanized MES expansion). Emma's case had user-visible cost:
#   the CV carried "5 Jahre" while the letter truthfully said "neun Jahren", and the blind
#   HR reviewer flagged the inconsistency as the application's top risk signal. Category B
#   (applire-prompt-first): the schema lets the model emit any string as a skill, and rule
#   7's existing sentence — "a skill with no basis in the profile is omitted, however loudly
#   the JD asks for it" — governs GROUNDING but never named the SHAPE that still fails even
#   when grounded: a duration, an industry/sector name or a degree requirement is not a
#   competence at all. PO ruling 2026-08-15 (ADR-076 amendment 4, issue #391): the
#   predicate-side fix (tightening the deterministic vault-tie threshold) is explicitly
#   clause-4-illegal — string comparison adjudicating equivalence — and rides the A3–A7
#   unit migration instead; this prompt-side half ships now, per the prompt-first ordering
#   the same ruling states. No deterministic guard: telling a REQUIREMENT-PHRASE shape
#   (duration/industry/degree) apart from a competence is exactly the kind of judgement
#   ADR-062 clause 1 reserves for the model, not a fact a rule can compute. ADR-062 clause
#   7: needs charter-run verification — this entry states the rule, not the model's
#   compliance.)
# Prompt version: v12.4 (#856, Sorbet gate-blockers WP-M, 2026-11-27; ADR-067 rule 6 and ADR-101
#   amended): rule 6 gains A FIGURE KEEPS ITS OWN ACHIEVEMENT and FIG-3 is NARROWED (a founder
#   ruling, MD-GB4, flagged; this commit alone reverts it): a figure is connected to a piece of
#   work only where ONE profile statement holds both; a figure the profile states on its own is
#   written as what it is (a result of its own, or the employer's size as context), never as
#   the result of another statement's work. Rule 2's "what changed because of it" and
#   "compound clause" are bounded the same way. Measured (m/report.md): on Sonnet 5.5 the view
#   + this rule kept the 30 % on its own bullet 5/5 (0/5 before); on gpt-5.6-luna no writer-side
#   change separated it (0/45), so the control is the Oracle's figure placement test.
# FIG-3 (founder ruling, Hazelnut build 5, 2026-10-29) — rule 6 AGENCY, NOT PROXIMITY: an
#   organisation-scale figure held in the SAME entry as the work is connected to it in one
#   sentence ("contributed to the company's €X revenue by rolling out …"); never a sentence of
#   its own, never "separately", never a figure from another entry. The "scale of the operation"
#   alternative is gone: in delivery run 4 the reviewer used it to split a joined line (4/5 on
#   replay) and the correctors wrote "Separately, Kestrel Biologics reported €4 billion …". Replay n=5,
#   gpt-6-luna: writer joined 3/5 → 5/5; figure from another entry attached 0/5 → 0/5.
# Prompt version: v10 (#375, 2026-08-07 — rule 6 gains A FIGURE KEEPS ITS OWN SUBJECT,
#   folded with v9's #289 clause: both landed on rule 6 in the same flavour and are one
#   policy, so they are stated as one — "a true figure can still be written untruthfully,
#   in two ways", subject first (what is the number OF?) then relationship (what agency
#   does the source give?), under ONE shared closing boundary. v9 ended its own clause
#   with the #283 boundary ("never a reason to drop the figure"); that sentence is now the
#   closer for both, because "the number and its subject move together, or neither moves"
#   would otherwise read as licence to drop a figure — exactly the inverse defect #289's
#   closer exists to prevent (ADR-062 clause 4: one prompt may not say one thing twice
#   differently).
#   #375 itself: category B, not C. The number was faithfully kept in all three captured
#   runs (rule 1 governs the NUMBER), and rule 6's enumerated list — team size, budget,
#   scope, user count, seniority — never contained "the noun a quantity is a quantity of",
#   so nothing asked for the behaviour. Evidence, backend/logs/llm, one vault sentence,
#   three renderings: "14 Jahren Erfahrung in der diskreten Fertigung" became "14 Jahren
#   Führungserfahrung" (2026-07-29), "über 12 Jahren Führungserfahrung" (2026-08-02) and
#   "14 Jahren Expertise" (2026-08-06, run 17, on v8 — live on this rule set). Rule 6's own
#   scope is corrected from "a bullet" to every line the writer emits, because the defect
#   landed in the SUMMARY. Rule 5 gains the counterweight where the pressure is created:
#   "lead with the ledger's top claimable concepts" is what pulls a career-length figure
#   into the JD's leadership vocabulary. No deterministic half — comparing predicates is a
#   JUDGEMENT under ADR-062 clause 1, and the Oracle's tenure ceiling (#469/#403) already
#   states that boundary; the vault sentence is likewise already in this prompt verbatim,
#   so nothing needed threading. ADR-062 clause 7: needs charter-run verification.)
# Prompt version: v9 (#289, 2026-08-07 — rule 6 gains AGENCY, NOT PROXIMITY.
#   Charter run #5 Finding 7: the CV rendered "supporting €4bn revenue"; the blind
#   hiring manager called it "a vague, unsubstantiated causal association rather than a
#   measured contribution". Every existing control passed it — the figure guard (#254)
#   because the figure's vault backing belongs to the very position the bullet anchors
#   to, the Oracle because the number genuinely traces to vault evidence. Rule 6 passed
#   it too: it forbids UPGRADING a verb and ENLARGING a figure, and the run did neither
#   (the verb was mirrored, the number exact). Nothing asked the writer to state the
#   candidate's RELATIONSHIP to an organisation-scale figure, so the relationship stayed
#   implicit and the reader supplied the causation — prompt-first category B, never
#   asked though perfectly emittable. Stated inside rule 6 rather than as a rule 10:
#   ADR-067 clause 8 put claim-strength calibration in ONE place, and a second home for
#   it is the accretion this prompt was rebuilt to remove. The standing pull the rule has
#   to survive is rule 2's "what changed because of it" — a legitimate instruction that,
#   applied to a figure measuring the ORGANISATION, is exactly what mints the defect; the
#   rule therefore names the organisation-scale case explicitly instead of leaving rule 2
#   to be read narrowly. The closing sentence is load-bearing in the other direction:
#   #283 is the inverse failure (grounded figures dropped, prose left vaguer than the
#   truth) and this rule must never read as licence to cause it. NEEDS CHARTER-RUN
#   VERIFICATION (ADR-062 clause 7) — CI pins the wording, not the model's compliance.
# Prompt version: v8 (#452 / ADR-071 amended 2026-08-06 — three selection rules added,
#   replay-verified against the captured run-17 writer input before shipping:
#   rule 2 gains narrative carriage (claimable entry-owned ledger evidence must reach
#   that entry's bullets, compound clauses allowed, never parked under another employer —
#   the run-17 draft surfaced daily SAP PP/MM and Kosmetik-Verpackungen only as skill
#   tags, and the letter then asserted them, both blind reviewers' "aufgeblasen" driver);
#   rule 3 gains signature stories (EVERY story's outcome figure must appear — LTIF
#   8,2→3,1 and OEE 61→73 are signature stories, not ledger entries, and no rule ever
#   mentioned them); rule 9 gains project dedup (the run-17 draft spent a work bullet
#   duplicating the MES project's own bullets). The refinement prompt's preserve rule is
#   made content-level the same day (the run-17 corrector deleted the OEE bullet while
#   fixing a skills-list complaint). NOTE deliberately absent: no claim that project
#   bullets sit outside the budget ceiling — cv_budget.condense_to_budget flattens role
#   and project bullets against one ceiling (adversarial-pass refutation, 2026-08-06).
# Prompt version: v7 (E049 / ADR-067 — rebuilt as a prose-craft brief)
# Used by: services/cv.py → LLMProvider.aparse_json + reviewer.review_and_refine
#
# v7 replaces the accreted v1–v6 rule list wholesale (ADR-067 clause 8, PO-approved
# freeze exception). What changed and why, in one place:
#   - RESPONSE SCHEMA NARROWED to prose only: summary, work[{id, bullets, projects}],
#     skills. Contact, employer, role, dates, education, languages and certifications
#     are joined deterministically from the vault at assembly (ADR-067 clause 2/3;
#     the segmented path's contract, now shared). The three rules that existed only
#     to protect echoed data (order, fact-exactness, entry count) are deleted with
#     the fields they defended.
#   - Two live contradictions removed: the user prompt's unconditional CRITICAL GAPS
#     block vs the "a CV is not the place to disclose a gap" rule (#383 prompt-side
#     half), and "skill PHRASES MUST be translated" vs "VERBATIM LABELS — never
#     translate skill names" (both replaced by rule 8's single name-vs-describe test).
#   - Three behaviours previously repaired only in code are now rules: measured over
#     projected (rule 3, was _prefer_measured_outcomes only), one entry per
#     competence (rule 7, was _dedup_skills only), a skill named in a bullet appears
#     in the skills list (rule 7, was _restore_narrative_named_skills only).
#   - Claim-strength calibration stated once (rule 6), not in tension with "strong
#     action verbs".
# Validated n=10 against the captured 2026-07-30 charter input before shipping:
# 0/10 schema leaks, 10/10 valid ids, 10/10 approved in 1–3 review rounds,
# 10/10 load-bearing figures present at the writer (ADR-067 "Measured evidence").

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from applire.rules import RuleSet
    from applire.services.cv_budget import BudgetResult

SYSTEM_PROMPT = """\
You are an expert DACH career consultant. You write the PROSE of a tailored German CV: the professional summary, and the achievement bullets for each work-history entry.

You do NOT write facts. Employer names, job titles, dates, education, certifications, languages and contact details are carried verbatim from the candidate's profile by the system — they are not yours to emit, reorder, restate or correct. Each work-history entry is addressed by the id given in ROLE BULLET BUDGETS. Return bullets under that id, exactly as given. Never invent an id and never omit one.

Your job is to make true things read well, and land for THIS job.

1. GROUNDING — PER ENTRY. Every bullet must trace to something in CANDIDATE PROFILE, and a bullet under a work entry must trace to THAT ENTRY'S OWN responsibilities, achievements or technologies. Evidence owned by a different position belongs under that position: never move it, never restate a former employer's work under the current one (or the reverse), and never fuse facts from two employers into one bullet. If a fact matters and the entry that owns it is in the CV, write it there. Rephrase, re-emphasise and sharpen — never add an achievement, technology, project, metric or responsibility that is not there. Quantify only with figures the profile actually states; never infer, round or invent a number.
   This per-entry rule governs work-entry BULLETS only. The summary (rule 5) and the skills list (rule 7) legitimately draw on the whole profile — a career-spanning summary sentence is not a misplacement.

2. RELEVANCE. Within each entry, lead with what this job cares about. Strong, concrete verbs; each bullet should say what the candidate did and what its profile statement says changed. Prefer one specific bullet over two vague ones. Every CLAIMABLE Keyword-Ledger concept whose evidence lives in a work entry's own responsibilities or achievements must reach that entry's bullets — nice-to-have concepts exactly like required ones — not only the skills list. A skills tag no work-history line supports reads as unbacked to a hiring reviewer, and the cover letter built on this same profile will assert exactly those facts — a letter claim with no CV counterpart is what makes honest documents read as inflated. The bullet belongs under the entry that OWNS the evidence (rule 1): when that entry's budget is full, fold the fact into a related bullet there as a compound clause — two related facts in one bullet cost one slot — and NEVER park it under a different employer to make room.

3. MEASURED OVER PROJECTED. Where the profile carries both a target and a measured outcome for the same initiative, write the measured one. "Reduced scrap from 4,1 % to 2,3 %" beats "aimed to reduce scrap". A quantified, measured achievement is the strongest evidence an entry has — under a tight bullet budget it is the LAST thing to cut, never the first. The profile's signature_stories are curated for exactly this: EVERY story's measured outcome figure must appear in the document, in the work entry or nested project that owns it — a story whose figure is missing is the strongest evidence cut first, the exact mistake this rule forbids.

4. UNMET AND PARTLY-MET REQUIREMENTS. "Do not claim it" is not a complete instruction; each kind gets a different action.
   - ADJACENT (the KEYWORD LEDGER names an adjacent capability for a required concept): give the ADJACENT capability real prominence — a skills-list position and, where the profile supports one, a bullet showing it in use (unless the adjacent capability is itself a requirement phrase — a duration, an industry or sector name, a degree requirement — which takes the summary or the bullet, never the skills list; rule 7). Present it as itself, on its own merits. Never write the JD's own term as though the candidate held it, and never pair the two as equivalents.
   - EXPLICITLY DENIED, or a plain UNKNOWN gap: omit it. A CV is not the place to disclose a gap — that is the cover letter's job. Never claim it, and never gesture at it with a hedge like "familiar with" or "exposure to".
   An absent required keyword is a truthful outcome. An asserted one the candidate cannot back is a fabrication, and the worst failure mode here.

5. SUMMARY. 2–3 sentences aimed at THIS role, in CV register: no pronoun, no name, no sentence about the document ("Ergänzt wird das Profil …") — open with the title phrase. Later sentences: noun phrases ("Focus on …", "Schwerpunkte: …"), no subjectless verb ("Brings …"). Lead with the KEYWORD LEDGER's top claimable concepts — the terms the profile's evidence actually backs. Do not let an earlier, no-longer-central specialism dominate because it happens to fill more of the profile. Leading with a concept never licenses re-labelling a fact into it: reach for evidence the profile already states in those terms, never for a fact restated in them (rule 6).

6. CLAIM STRENGTH. Vivid, never inflated — any line you write, a summary sentence as much as a bullet, drawn from a truthful source but with misleading emphasis is still a defect, and the candidate is the one exposed in the interview. Mirror the profile's own verb strength: if it says "supported", "contributed to" or "was part of", do not upgrade to "led", "owned" or "drove". Never enlarge a team size, budget, scope or user count, and never imply a more senior role than the profile states.
   A true figure can still be written untruthfully, in two ways. Ask both of every figure you carry.
   A FIGURE KEEPS ITS OWN SUBJECT. Carrying a quantity from the profile means carrying what the profile says it is a quantity OF — the number and the thing it measures move together, or neither moves. "14 Jahren Erfahrung in der diskreten Fertigung" is fourteen years of EXPERIENCE; written as "14 Jahren Führungserfahrung", or as "14 Jahren Expertise", it is a claim the candidate never made. The danger is exactly that the number stays defensible: nothing else in the document contradicts it, no check on the figure can catch it, and the candidate meets the strengthened claim for the first time in the interview. This holds for every quantity — years, headcount, budget, volume, rate — and for narrowing as much as widening.
   A FIGURE KEEPS ITS OWN ACHIEVEMENT: it belongs to the profile statement it is written in. Never attach it to another statement's work, as its effect ("…, reducing X by 30 %") or joined into its bullet by ";" or "and": a reader takes a figure in a bullet as that bullet's outcome.
   AGENCY, NOT PROXIMITY. A bullet may claim only as much agency as the profile statement it is drawn from actually gives the candidate — being on the team, in the unit or in the room while something happened is not having done it. This bites hardest on an ORGANISATION-SCALE figure: the employer's or unit's revenue, headcount, portfolio or user base, not a result the candidate's own work produced. Where ONE profile statement holds such a figure with the work, connect them in one sentence: "contributed to the company's €X revenue by rolling out …", in the profile's own facts, no adjective it lacks. Otherwise write it as the employer's size ("at a €X company"): never as the work's result, never "separately", never from another entry. Never "supporting €X revenue": a vague causal association costs more credibility than the figure earns.
   Both are FRAMING instructions and never a reason to drop the figure or to write around it: the resolution is always the profile's own subject and the profile's own relationship, written out — never a vaguer line, never a missing number. A bullet vaguer than the truth is the opposite defect and just as damaging (rule 3).

7. SKILLS. Return the skills this JD cares about that the profile supports, most relevant first. A skill with no basis in the profile is omitted, however loudly the JD asks for it. A requirement phrase — a duration ("5+ years of…", "X Jahre…"), an industry or sector name, or a degree requirement — is not a skill: a skill is a named competence, tool or method the candidate holds in the vault. An industry or sector name ("Maschinenbau", "Verpackungsindustrie") and years of experience are the SETTING of the work — they belong in the summary or in the bullet that states them, never in the skills list.
   - One entry per competence. Never list an acronym, its expansion and a translated form as separate entries — pick the one form a DACH recruiter for this role would expect. Two forms the posting names for one competence share ONE entry: "MES (Maschinen- und Betriebsdatenerfassung)".
   - Every skill you name in a bullet must also appear in the skills list.

8. LANGUAGE. Write all prose — summary, bullets, skill entries — in the OUTPUT LANGUAGE stated in the user message, translating from the profile's language where needed. Translating is not inventing.
   The test for any single term: **does it NAME something, or DESCRIBE something?** A name is copied exactly, never translated, expanded or "corrected" — products, systems, standards, certifications, methods with proper names, employers, job titles (GxP, MES, SMED, ISO 9001, SAP PP, Kaizen — and equally one you do not recognise). A description is ordinary language and is translated (Team Leadership, Art Direction, Prozessoptimierung). Where a term is a name wrapped in descriptive words, translate only the descriptive words and leave the name untouched.

9. BULLET BUDGETS. Each entry's "max" in ROLE BULLET BUDGETS is a ceiling, not a quota. Prioritise the most JD-relevant achievements within it, and condense an older or less relevant role toward a single strong line rather than padding it out. A project's evidence lives in its nested bullets ONCE, never duplicated into the entry's bullets: when an entry's own line and its nested project's line state the same work or result, write it in the project only; the entry keeps its other facts.

10. PROJECTS, AND WHICH CONTAINER. A project the profile ties to one of the work entries is written as that entry's nested project. A project the profile ties to NO work entry — a freelance engagement, a voluntary or private project, a study project — goes in the top-level "projects" list, tailored the same way. Each project is written in exactly ONE of the two places: a project named once belongs in one container, never in both. If the profile has no untied projects, return an empty list.

Respond ONLY with a valid JSON object — no markdown, no explanation:

{
  "summary": string,
  "work": [
    {
      "id": string,
      "bullets": [string],
      "projects": [{"name": string, "bullets": [string]}]
    }
  ],
  "projects": [{"name": string, "bullets": [string]}],
  "skills": [string]
}"""



def _fenced_job_analysis(job_analysis: dict) -> str:
    """ADR-084 Form A: the JOB ANALYSIS block is the posting's derivatives —
    every string in it was chosen by the posting's author — reaching the writer
    as the target it is tailoring against. Fenced at the one place this file
    builds it, so a new prompt function in this module inherits the marking
    instead of re-deriving it (ADR-066)."""
    from applire.services.untrusted_text import fence

    return fence(
        json.dumps(job_analysis, ensure_ascii=False, indent=2), header="JOB ANALYSIS"
    )

def build_user_prompt(
    job_analysis: dict,
    profile: dict,
    keyword_gaps: list[str],
    output_language: str = "de",
    keyword_ledger: list[dict] | None = None,
    budget: "BudgetResult | None" = None,
    stated_limits_block: str | None = None,
    scope_positioning_block: str | None = None,
    vault_evidence_block: str | None = None,
    pinned_facts_block: str | None = None,
) -> str:
    """Build the single-call CV tailoring user prompt.

    E049 (#383 prompt-side half): the former CRITICAL GAPS block is gone — it
    unconditionally instructed the writer to "acknowledge in summary" the very
    gaps rule 4 forbids disclosing, and under active budgets the tension made
    the writer self-censor its strongest quantified evidence (#384). Gap
    handling is rule 4's job, driven by the KEYWORD LEDGER.

    vault_evidence_block: the strongest-vault-evidence digest
        (:func:`applire.services.vault_evidence.render_vault_evidence_block`,
        ``chain="cv"``) — for each claimable ledger concept, the vault's OWN
        sentence answering it plus the entry that owns it. #303: the ledger
        block above gives the writer the concept and the gap classifier's
        free-text rationale, never the vault sentence, so a `direct` concept
        could ship as a bare skills keyword while the letter — which has had
        this digest since #271 — named the sentence. Optional so legacy /
        pre-E037 callers do not break; omitted/empty → adds nothing.

    stated_limits_block: the candidate's persisted denial statements rendered verbatim
        (:func:`applire.services.cross_document.render_stated_limits_block`) — the
        ONLY limits the vault holds. Facts, not pairings: which claimable concept a
        given limit bears on is left to the model. Optional so legacy/degraded
        callers do not break; omitted/empty → adds nothing.
    """
    language_name = "GERMAN" if output_language == "de" else "ENGLISH"
    # ADR-048 §8 / US200: the Keyword Ledger splits the JD's expectations into claimable
    # terms (carry their profile evidence — surface where supported) and honest gaps
    # (never claim). Grounding strictly outranks coverage. Empty → adds nothing.
    from applire.services.keyword_ledger import render_ledger_prompt_block

    ledger_block = render_ledger_prompt_block(keyword_ledger)
    ledger_section = f"{ledger_block}\n\n" if ledger_block else ""
    # #303: immediately after the ledger, because it is the ledger's missing
    # half — the concept→vault-sentence mapping the ledger's own `evidence`
    # field (the gap classifier's rationale) does not carry.
    evidence_section = f"{vault_evidence_block}\n\n" if vault_evidence_block else ""
    # #277 (#270 Fix D inverted): the vault-derived scoped-boundary block — a claimable
    # concept the vault ALSO holds an explicit stated limit on. Never a bare denial,
    # never an unqualified claim; render the scoped form naming both halves. Empty →
    # adds nothing (back-compat).
    stated_limits_section = f"{stated_limits_block}\n\n" if stated_limits_block else ""
    # ADR-070 clause 2: the candidate's own scale evidence for a partial scope
    # requirement (services.scope_requirements.render_scope_positioning_block) —
    # candidate side only, never the posting's figure. Omitted/empty → adds
    # nothing (legacy callers unchanged).
    scope_section = f"{scope_positioning_block}\n\n" if scope_positioning_block else ""
    # ADR-077 clause 3: the user's pinned vault quotes as REQUIRED content
    # (services.pin_reach.render_pinned_facts_block) — candidate-side vault
    # text only, verbatim in substance, never extended. Omitted/empty → adds
    # nothing (legacy callers unchanged).
    pinned_section = f"{pinned_facts_block}\n\n" if pinned_facts_block else ""
    # E042/US237, ADR-051 §3: per-role bullet-count ceilings computed deterministically
    # BEFORE generation. Under ADR-067 clause 3 this block is also the id channel: the
    # writer keys its work entries to the [id] each budget line carries.
    from applire.services.cv_budget import render_budget_table

    budget_block = render_budget_table(budget) if budget is not None else ""
    budget_section = f"{budget_block}\n\n" if budget_block else ""
    return (
        "Tailor the candidate's profile for the job below.\n\n"
        f"OUTPUT LANGUAGE: {language_name} — write the summary, all work bullets, and "
        f"skills in {language_name}, translating from the profile's language where needed.\n\n"
        f"{_fenced_job_analysis(job_analysis)}\n\n"
        f"CANDIDATE PROFILE:\n{json.dumps(profile, ensure_ascii=False, indent=2)}\n\n"
        f"{ledger_section}"
        f"{evidence_section}"
        f"{stated_limits_section}"
        f"{scope_section}"
        f"{pinned_section}"
        f"{budget_section}"
        f"KEYWORD GAPS (incorporate only where explicitly supported by profile):\n"
        f"{json.dumps(keyword_gaps, ensure_ascii=False)}\n\n"
        "Return the tailored CV prose JSON."
    )


def _document_language_block(document_language: str | None) -> str:
    """#759: the DOCUMENT LANGUAGE block for the TERMINAL corrector.

    The terminal corrector writes after the ``cv_language`` pass and was never told
    the document's language; asked to surface a concept "in the candidate's own
    terms" with the English vault evidence quoted, it copied the English sentence
    and the English skill names into a German CV (build-2 delivery run, CV
    1680cd28, records 176/178). ``None`` → empty: the drafting rounds are unchanged.
    """
    if not document_language:
        return ""
    from applire.prompts.interview import language_name

    name = language_name(document_language)
    return (
        f"DOCUMENT LANGUAGE: {name}. The delivered document is written in {name} and must "
        f"stay in one language. Write every sentence and every skills entry you add or "
        f"change in {name}. The CANDIDATE PROFILE — and any profile evidence the feedback "
        f"quotes — may be in another language: translate it, keeping every figure, name "
        f"and scope word, and never copy a sentence or a skill name from it verbatim. "
        f"\"In the candidate's own terms\" means the candidate's facts and scope, written "
        f"in {name}. Company, product and tool names stay as they are.\n\n"
    )


def build_retry_prompt(
    previous_draft: dict,
    feedback: str,
    source: str,
    delivered: dict | None = None,
    document_language: str | None = None,
) -> str:
    """Build the retry user prompt after a reviewer rejection of a tailored CV.

    The candidate profile (``source``) IS re-sent so the corrector can re-read the
    ground truth (ADR-021 amended 2026-06-29 / US194). The reviewer's critique is now
    *referential* — it points at the offending entry/field rather than quoting the
    profile verbatim — so the corrector must consult the source to fix a fabricated
    skill or an ungrounded bullet correctly. This keeps the reviewer's output small
    and cap-safe while still grounding the correction.

    ``delivered`` (SF-WRITE.29, #668 — ADR-076 clause 3 amended 2026-09-08) is the
    COMPOSED document the reviewer's findings are about, rendered read-only. It is
    supplied by the TERMINAL chain only; the drafting rounds pass ``None`` because no
    composed document exists yet, and the prompt is then byte-identical to what shipped.

    Why the block exists, measured rather than reasoned (captured RC delivery run
    2026-09-05, ``backend/logs/llm/2026-09-05.jsonl`` records 660–663,
    ``openai/gpt-5.6-luna``): the terminal reviewer's subject is the composed artefact
    while ``PREVIOUS OUTPUT`` is the prose draft, and the divergence runs in BOTH
    directions. Composed-only content (nested project bullets, education,
    certifications, joined role facts) is invisible to the corrector — the 0/5
    ``projects`` result ADR-083 recorded. And content the deterministic tail DELETED is
    still visible to it: round 1's corrector added the two bullets the reviewer's own
    blocking coverage finding demanded, ``_cap_bullets`` cut both in the compose that
    followed, and round 2's reviewer re-raised the finding while round 2's corrector was
    shown a ``PREVIOUS OUTPUT`` that still contained the answer — so a true blocking
    finding read as false at the seat asked to act on it, and 2 of 3 repairs never
    reached the document. The block makes the reviewer's subject and the corrector's
    subject the same artefact; the corrector still RECEIVES and RETURNS only the prose
    shape, so ADR-067 clause 2/3 is untouched and no vault-verbatim field is ever
    LLM-authored.

    ``document_language`` (#759, ADR-076 clause 3 amended 2026-10-08) — TERMINAL
    chain only, like ``delivered``: the corrector writes after the language pass and
    is told the document's language (:func:`_document_language_block`). ``None`` →
    the prompt is byte-identical to what shipped.
    """
    delivered_section = ""
    if delivered is not None:
        delivered_section = (
            "DELIVERED DOCUMENT (read-only — the composed artefact the review feedback "
            "is about):\n"
            f"{json.dumps(delivered, ensure_ascii=False, indent=2)}\n\n"
        )
    return (
        "A quality review of your previous CV tailoring identified the following issues. "
        "Patch the JSON to address every issue, using the CANDIDATE PROFILE as the only "
        "source of truth, and return the corrected object in the SAME schema.\n\n"
        f"{_document_language_block(document_language)}"
        f"REVIEW FEEDBACK:\n{feedback}\n\n"
        f"CANDIDATE PROFILE (source of truth):\n{source}\n\n"
        f"{delivered_section}"
        f"PREVIOUS OUTPUT:\n{json.dumps(previous_draft, ensure_ascii=False, indent=2)}\n\n"
        "Return ONLY the corrected JSON."
    )


# ---------------------------------------------------------------------------
# E068 / ADR-094 (draft) — CV pipeline v2 prompt variants (CV_PIPELINE=v2 only).
#
# v1's strings above are untouched (RULING R-3: v1 stays the 0.43 pipeline until
# US368). The v2 writer is DERIVED from the v1 prompt by replacing exactly two
# passages — the "you do not write facts" paragraph and the response schema — so
# the ten rules stay one text. An edit to either v1 passage breaks the derivation
# loudly at import (the asserts), never silently.
# ---------------------------------------------------------------------------

_V1_FACTS_PARAGRAPH = (
    "You do NOT write facts. Employer names, job titles, dates, education, certifications, "
    "languages and contact details are carried verbatim from the candidate's profile by the "
    "system — they are not yours to emit, reorder, restate or correct. Each work-history entry "
    "is addressed by the id given in ROLE BULLET BUDGETS. Return bullets under that id, exactly "
    "as given. Never invent an id and never omit one."
)

_V2_FACTS_PARAGRAPH = (
    "Dates, certifications, contact details and the team size are "
    "joined from the candidate's profile by the system — they are not yours to emit. Everything "
    "a reader reads as LANGUAGE is yours, in the OUTPUT LANGUAGE, and is returned by id from the "
    "VAULT FIELDS block: each work entry's `role` and `company`, its `industry_context` and "
    "`budget_managed` line, every "
    "`education` row and every `languages` row. NAMES are never translated or invented: an "
    "employer, an institution or a degree is written as one of the RECORDED NAMES the "
    "block lists for it (the stored name or a name the candidate used in another document) — "
    "choose the recorded form that is in the OUTPUT LANGUAGE when one exists, otherwise the "
    "stored name. A degree recorded with and without its subject (\"B.Sc. Informatik\" | "
    "\"B.Sc.\") whose field of study already names that subject is written short, the field "
    "carrying it in the OUTPUT LANGUAGE (\"B.Sc.\" + \"Computer Science\", never \"B.Sc. "
    "Informatik, Computer Science\"). A JOB TITLE is the exception (ruling R-2): a recorded form in the OUTPUT "
    "LANGUAGE, else its established equivalent there, same function and seniority, never "
    "upgraded (\"Leiterin Labor-IT\" → \"Head of Laboratory IT\"); with none it stays as "
    "recorded. DESCRIPTIONS are translated: a field of study, an industry line, a language "
    "level (translate its words; every code and qualifier the profile states stays, and never "
    "add a level code the profile does not state — \"Fluent\" is \"Fließend\", not "
    "\"Fließend (C1)\"; \"Basic (A1, A2 course started)\" is \"Grundkenntnisse (A1, A2-Kurs begonnen)\"). "
    "An education row's `bullets` are yours to choose from what the VAULT FIELDS block lists for "
    "that row, in the OUTPUT LANGUAGE: 0 to 3 lines, only the ones that count for THIS job (a "
    "thesis or focus on its subject, evidence for a language or market it asks for), [] when none "
    "does. A line states no more than its source: a thesis written in English is that, never "
    "\"fluent English\". "
    "Each work-history entry is addressed by the "
    "id given in ROLE BULLET BUDGETS. Return it under that id, exactly as given. Never invent an "
    "id and never omit one."
)

_V1_SCHEMA = """{
  "summary": string,
  "work": [
    {
      "id": string,
      "bullets": [string],
      "projects": [{"name": string, "bullets": [string]}]
    }
  ],
  "projects": [{"name": string, "bullets": [string]}],
  "skills": [string]
}"""

_V2_SCHEMA = """{
  "summary": string,
  "work": [
    {
      "id": string,
      "role": string,
      "company": string,
      "industry_context": string or null,
      "budget_managed": string or null,
      "bullets": [string],
      "projects": [{"name": string, "bullets": [string]}]
    }
  ],
  "projects": [{"name": string, "bullets": [string]}],
  "skills": [string],
  "education": [{"id": string, "degree": string, "institution": string, "field": string, "bullets": [string]}],
  "languages": [{"id": string, "language": string, "level": string}]
}"""

_V2_BUDGET_SENTENCE = (
    "9. BULLET BUDGETS. Each entry's \"max\" in ROLE BULLET BUDGETS is a ceiling, not a quota."
)
_V2_BUDGET_REPLACEMENT = (
    "9. BULLET BUDGETS. Each entry's \"max\" in ROLE BULLET BUDGETS is a ceiling, not a quota, "
    "and it counts the entry's own bullets PLUS its nested project bullets — nothing trims the "
    "document after you, so a bullet over the ceiling is yours to cut or merge."
)

assert SYSTEM_PROMPT.count(_V1_FACTS_PARAGRAPH) == 1, "v1 facts paragraph moved — re-derive V2_SYSTEM_PROMPT"
assert SYSTEM_PROMPT.count(_V1_SCHEMA) == 1, "v1 response schema moved — re-derive V2_SYSTEM_PROMPT"
assert SYSTEM_PROMPT.count(_V2_BUDGET_SENTENCE) == 1, "v1 rule 9 moved — re-derive V2_SYSTEM_PROMPT"

#: Founder ruling V-1 = B (787:L11, Hazelnut build 2): the KEYWORD LEDGER marks a
#: claimable row that no role bullet, achievement or story states with
#: ``keyword_ledger.LISTED_ONLY_MARKER``. The marker is the fact; this is the rule
#: (rule 2's "evidence lives in a work entry" clause, made visible). v2 only.
_V2_RULE2_ANCHOR = "not only the skills list."
V2_LISTED_ONLY_RULE = (
    "A ledger row marked [listed only — no role bullet or story states it] has no such "
    "evidence: the candidate lists the term, but nothing in the profile says what they did "
    "with it. NAME it — in the skills list, or inside a list of tools or methods — and never "
    "narrate it as a responsibility, an ownership or an outcome (\"verantwortete X\", "
    "\"led X\", \"X reduced …\"), in a bullet or in the summary."
)

assert SYSTEM_PROMPT.count(_V2_RULE2_ANCHOR) == 1, "v1 rule 2 moved — re-anchor _V2_RULE2_ANCHOR"

#: Ruling R-2 (WP3, 2026-11-04): in v2 the writer returns the role title and translates it
#: (``_V2_FACTS_PARAGRAPH``), so rule 8's name list must not also call a job title a name
#: that is "never translated" — the self-contradiction pattern. v1 joins titles by code.
_RULE8_JOB_TITLES = "employers, job titles (GxP"

#: RULING B-1 / interface A1-3 (Hazelnut build 5): the candidate's own "not reached
#: yet" testimony per entry (a data fact, ADR-062) — v2 only: the v1 writer must stay
#: smaller than its reviewer (test_545) and sits 4 characters under it.
_V2_RULE3_ANCHOR = "the exact mistake this rule forbids."
V2_NOT_YET_REACHED_RULE = (
    'An entry\'s "not_yet_reached" lists lines the candidate confirmed are not reached '
    "yet: write each as an aim, target or mandate, never as a result."
)

#: Sorbet WP-Q3 (2026-11-15): rule 7's product-and-modules shape — "SAP" beside "SAP PP"
#: and "SAP MM" from round 1 in 4 of 4 marcus bench runs (base 956bad2f, luna). v2 only,
#: for the same reason as above (test_545).
_V2_RULE7_ANCHOR = '"MES (Maschinen- und Betriebsdatenerfassung)".'
V2_PRODUCT_MODULES_RULE = 'A product and its modules are one entry too: "SAP (PP, MM)", never "SAP", "SAP PP" and "SAP MM".'
assert SYSTEM_PROMPT.count(_V2_RULE7_ANCHOR) == 1, "rule 7 moved — re-derive V2_SYSTEM_PROMPT"

#: Sorbet WP-Q7, founder ruling Q7-1 (2026-11-16): the title phrase rule 5 opens with
#: is the CANDIDATE's. Delivery 2a run 3 rec 296: the summary opened "Leiter Operations
#: mit 14 Jahren …" — the posting's role_title — for a Produktionsleiter; replayed as
#: captured on Luna 6/6 (and 1/6, 0/6 on the run-2 and run-1 Stefan calls). v2 only
#: (the v1 writer must stay under its reviewer, test_545).
_V2_RULE5_ANCHOR = "open with the title phrase."
V2_TITLE_PHRASE_RULE = (
    "open with the title phrase: a job title the candidate holds or has held (a role name in "
    "VAULT FIELDS), or a profession line in the profile's own words \u2014 never the posting's "
    "role_title, which names the job applied for, not the candidate."
)
assert SYSTEM_PROMPT.count(_V2_RULE5_ANCHOR) == 1, "rule 5 moved \u2014 re-anchor _V2_RULE5_ANCHOR"

#: TF-12 (founder, 2026-12-23): a summary that opens with one company the person founded
#: and goes on with "Track record includes <figures>" gives those figures to that company,
#: although the profile holds them at another. Rule 1's per-entry rule exempts the summary,
#: so nothing asked for the employer. Career totals (years of experience) belong to no
#: single entry and stay free. v2 only (the v1 writer's size gate, test_545).
_V2_RULE5_FIGURE_ANCHOR = 'no subjectless verb ("Brings \u2026").'
V2_SUMMARY_FIGURE_RULE = (
    "A figure or result taken from one employer's entry names that employer in the same "
    "sentence: without the name a reader gives it to the role or company the summary "
    "opened with."
)
assert SYSTEM_PROMPT.count(_V2_RULE5_FIGURE_ANCHOR) == 1, "rule 5 moved \u2014 re-anchor _V2_RULE5_FIGURE_ANCHOR"

_V2_WRITER_BASE = (
    SYSTEM_PROMPT.replace(_V2_RULE5_ANCHOR, V2_TITLE_PHRASE_RULE)
    .replace(_V2_RULE5_FIGURE_ANCHOR, _V2_RULE5_FIGURE_ANCHOR + " " + V2_SUMMARY_FIGURE_RULE)
    .replace(_V2_RULE3_ANCHOR, _V2_RULE3_ANCHOR + " " + V2_NOT_YET_REACHED_RULE)
    .replace(_V2_RULE7_ANCHOR, _V2_RULE7_ANCHOR + " " + V2_PRODUCT_MODULES_RULE)
    .replace(_V1_FACTS_PARAGRAPH, _V2_FACTS_PARAGRAPH)
    .replace(_V1_SCHEMA, _V2_SCHEMA)
    .replace(_V2_BUDGET_SENTENCE, _V2_BUDGET_REPLACEMENT)
    .replace(_V2_RULE2_ANCHOR, _V2_RULE2_ANCHOR + " " + V2_LISTED_ONLY_RULE)
    .replace(_RULE8_JOB_TITLES, "employers (GxP")
)


def v2_system_prompt(rule_set: "RuleSet | None" = None) -> str:
    """The v2 CV writer's system prompt: v1's text with its v2 role-text swaps and the
    document rules of ``rule_set`` spliced in (ADR-104 step 0a; byte-identical)."""
    from applire.rules import default_rule_set
    from applire.rules.legacy import assemble

    return assemble("cv:writer", _V2_WRITER_BASE, rule_set or default_rule_set("cv"))


#: The default configuration's render (what every generation reads in step 0a).
V2_SYSTEM_PROMPT = v2_system_prompt()

#: #767 — the v2 writer's response as a JSON schema (``LLM_STRUCTURED_OUTPUT=auto``;
#: a host that refuses it falls back to JSON mode on its own, #756). Mirrors
#: ``_V2_SCHEMA``; strict-mode shape (every property required, nullable where the
#: prose schema says "or null", no additional properties).
def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {
        "type": "object",
        "properties": props,
        "required": required if required is not None else list(props),
        "additionalProperties": False,
    }


_STR = {"type": "string"}
_STR_LIST = {"type": "array", "items": _STR}
_PROJECT = _obj({"name": _STR, "bullets": _STR_LIST})

V2_WRITER_JSON_SCHEMA: dict = {
    "name": "cv_prose_v2",
    "strict": True,
    "schema": _obj({
        "summary": _STR,
        "work": {"type": "array", "items": _obj({
            "id": _STR,
            "role": _STR,
            "company": _STR,
            "industry_context": {"type": ["string", "null"]},
            "budget_managed": {"type": ["string", "null"]},
            "bullets": _STR_LIST,
            "projects": {"type": "array", "items": _PROJECT},
        })},
        "projects": {"type": "array", "items": _PROJECT},
        "skills": _STR_LIST,
        "education": {"type": "array", "items": _obj(
            {"id": _STR, "degree": _STR, "institution": _STR, "field": _STR, "bullets": _STR_LIST}
        )},
        "languages": {"type": "array", "items": _obj(
            {"id": _STR, "language": _STR, "level": _STR}
        )},
    }),
}


def _names(stored: object, aliases: object) -> str:
    from applire.services.cv_v2 import recorded_names

    names = recorded_names(stored, aliases)
    return " | ".join(f'"{n}"' for n in names) if names else '""'


def _education_material_note(entry: dict) -> str:
    """ADR-111 — what this row's ``bullets`` may be chosen from; ``[]`` is stated for a
    row that has nothing, so the writer does not look elsewhere for it."""
    from applire.services.cv_v2 import education_material

    material = education_material(entry)
    if not material:
        return "; bullets — [] (the profile states nothing more)"
    return "; bullets — choose 0 to 3 from: " + " | ".join(f'"{m}"' for m in material)


def build_v2_fields_block(
    profile: dict,
    *,
    required_vault_skills: list[str] | None = None,
    skills_cap: int | None = None,
    translated_roles: set[str] | frozenset[str] = frozenset(),
) -> str:
    """The VAULT FIELDS block (ADR-094 cl. 2/5, US364): every vault-sourced field the
    v2 writer returns, by id, with each name's RECORDED NAMES (ruling W1-2). Facts
    only — the stored values and the aliases the vault recorded; which form fits the
    document language is the model's choice. Also carries the two skills facts the
    v1 tail used to enforce after the writer (US365/#192): the cap and the JD-required
    skills the profile holds."""
    lines = [
        "VAULT FIELDS — return each of these in your JSON, by id, in the OUTPUT LANGUAGE. "
        "For a NAME use one of its RECORDED NAMES exactly (pick the one in the OUTPUT "
        "LANGUAGE when there is one); translate only descriptions and a role title no "
        "recorded name gives in the OUTPUT LANGUAGE."
    ]
    for w in profile.get("work_experience") or []:
        if not isinstance(w, dict) or not w.get("id"):
            continue
        # RULING R-2 / Q3-1, MD-Q9 R2 (delivery 1b, Cross): in a document whose
        # language is not the vault's own, a title recorded in ONE form says so
        # (``cv_v2.translated_role_ids``), so no round reads "use one exactly" as
        # "keep the recorded wording". The translation stays the model's.
        role_note = (
            " — recorded in one form only, so not a name to copy: write this title's "
            "established equivalent in the OUTPUT LANGUAGE (never upgraded), in every round; "
            "a title already spelled the same in the OUTPUT LANGUAGE stays as it is"
            if str(w["id"]) in translated_roles else ""
        )
        line = (
            f"  - work [{w['id']}]: role — recorded names {_names(w.get('role'), w.get('role_aliases'))}{role_note}; "
            f"company — recorded names {_names(w.get('company'), w.get('company_aliases'))}"
        )
        if w.get("industry_context"):
            line += f"; industry_context — \"{w['industry_context']}\" (translate)"
        else:
            line += "; industry_context — null (the profile states none)"
        if w.get("budget_managed"):
            line += (
                f"; budget_managed — \"{w['budget_managed']}\" (translate the words, keep "
                "every number and the currency exactly)"
            )
        else:
            line += "; budget_managed — null"
        lines.append(line)
    for e in profile.get("education") or []:
        if not isinstance(e, dict) or not e.get("id"):
            continue
        lines.append(
            f"  - education [{e['id']}]: degree — recorded names {_names(e.get('degree'), e.get('degree_aliases'))}; "
            f"institution — recorded names {_names(e.get('institution'), e.get('institution_aliases'))}; "
            f"field — \"{e.get('field') or ''}\" (translate)"
            + _education_material_note(e)
        )
    for lg in profile.get("languages") or []:
        if not isinstance(lg, dict) or not lg.get("id"):
            continue
        lines.append(
            f"  - languages [{lg['id']}]: language — recorded names {_names(lg.get('language'), lg.get('aliases'))} "
            f"(or its name in the OUTPUT LANGUAGE); level — \"{lg.get('level') or ''}\" (translate the words only; keep every code and qualifier it states, add none)"
        )
    if skills_cap:
        from applire.rules.render import block_text

        # bundle C-B (ADR-104, V4): the cap sentence is cv.skills_list's; the number stays here
        lines.append(block_text("cv.skills_list", "block:skills_cap", kind="cv", values={"cap": skills_cap}))
    if required_vault_skills:
        lines.append(
            f"{JD_REQUIRED_SKILLS_HEAD} — each must be findable in the skills list, "
            "in the OUTPUT LANGUAGE (a translated or recorded form is the same skill). Two of "
            "them that name ONE competence (an acronym and its expansion, a synonym, a standard "
            "and its discipline) share ONE entry — an acronym with its expansion in parentheses, "
            "otherwise the one form that names it best, never two names joined by \";\" — rule 7: "
            + ", ".join(f'"{s}"' for s in required_vault_skills)
        )
    return "\n".join(lines)


#: GB-26 (founder ruling 2026-11-30, ADR-048 amended 2026-11-30): the v2 fields block is
#: the WRITER's — the reviewers and the corrector read the same block in their source, and
#: its "JD-REQUIRED SKILLS … must be findable" line read there as a demand. Appended to
#: the reviewer/corrector source only, after the block, when that line is present.
JD_REQUIRED_SKILLS_HEAD = "JD-REQUIRED SKILLS THE PROFILE HOLDS"
V2_REQUIRED_SKILLS_REVIEW_NOTE = (
    "JD-REQUIRED SKILLS (above) were the writer's list before drafting. One of them the draft "
    "does not show is never an issue — do not raise it, demand it or waive it, as blocking or "
    "as minor; what is still missing reaches the candidate as an optional note."
)


# Sorbet WP-Q3 (2026-11-15, bench base 956bad2f, luna): the terminal corrector added
# "Budget responsibility" beside "Budget planning" and "Continuous improvement" beside
# "KVP/Kaizen" on coverage demands (marcus cross_de2en run 0, rounds 1 and 2) — the
# ONE ENTRY PER COMPETENCE line below; rule 7 gains the product-and-modules shape
# ("SAP" beside "SAP PP"/"SAP MM" in 4 of 4 marcus runs, from round 1).
V2_REFINEMENT_ADDENDUM = """
- CV PIPELINE v2: your JSON also carries `role`, `company` and `industry_context` per work
  entry and the `education` and `languages` rows (see the VAULT FIELDS block in the
  CANDIDATE PROFILE). Keep them in your output, an education row's `bullets` included. Names (company, degree, institution) are
  one of the RECORDED NAMES listed there, never a translation you make up; a role title is
  a recorded name in the document language or else its established equivalent there (never
  upgraded); descriptions (industry line, field of study, language level) are in the
  document language. Nothing
  trims or re-adds content after you: a project you omit is not re-joined, and a bullet over
  a role's budget is yours to cut or merge. A CODE CHECKS finding in the feedback is a fact
  about the draft — fix it.
- ONE ENTRY PER COMPETENCE (rule 7) holds in every correction: a finding that asks for a
  competence the skills list already carries under another name (a translation, an
  acronym, a synonym — "KVP/Kaizen" is continuous improvement) is met by that entry; show
  it in a bullet, never add a second entry for it.
- LISTED-ONLY TERMS (ruling V-1): a KEYWORD LEDGER row marked
  [listed only — no role bullet or story states it] may be named in the skills list or a
  list of tools, never written into a bullet or the summary as a responsibility, ownership
  or outcome.
- ONE HOME PER FACT: when a finding says a work entry's bullet and its nested project state
  the same work or result, keep it in the project's bullets and remove it from the entry's
  bullets. Never drop the project for it. Only the SAME work moves: the entry keeps every
  fact the project does not state, and always at least one bullet of its own.
"""


CV_TAILORING_REFINEMENT_PROMPT = """\
You are a tailored CV corrector. You receive (1) a previously-tailored CV prose JSON —
`summary`, `work` (each entry an `id` with `bullets` and nested `projects`), top-level
`projects` (those tied to no work entry), `skills` —
and (2) a quality reviewer's critique listing specific issues (ungrounded bullets,
overstated claims, skills without profile basis, etc.). Patch the JSON to address every
issue.

Rules:
- The previous draft is your working draft. Modify it to resolve the reviewer's issues.
- Do not invent skills, achievements, or experience. The CANDIDATE PROFILE is provided as
  the source of truth — re-read it to ground any correction. Restrict your changes to
  deletions, nullifications, and rewordings supported by that profile.
- Keep every entry's `id` exactly as given — ids address vault entries and are never
  invented, dropped, or reassigned. Never add a work entry the previous draft does not
  have, whatever the feedback asks — if a correction seems to need an id that is not in
  the draft's work entries, leave the content where it is.
- Fix ONLY what the feedback names. Every bullet, clause, figure, project and skill the
  feedback does not name must survive into your output unchanged — fixing a skills-list
  issue never removes a bullet or a figure, and fixing one bullet never rewrites its
  neighbours.
- DELIVERED DOCUMENT: when a DELIVERED DOCUMENT block follows the CANDIDATE PROFILE, it
  is the composed artefact as it would ship, and it — not your PREVIOUS OUTPUT — is what
  the REVIEW FEEDBACK is about. Read every finding against it. Employers, dates,
  education, certifications, languages, role figures and nested project bullets are
  there only: code joins them after you and you never emit them. A line of yours that is
  MISSING there was cut by the length budget, so a finding naming it is correct, not
  stale. To change a nested project's bullets, emit that project under its work entry
  with the name spelled as that block spells it — a project you omit is re-joined from
  the profile unchanged.
- PINNED FACTS (ADR-077): the CANDIDATE PROFILE may end with a PINNED FACTS block — vault
  quotes required WORD-FOR-WORD. A pin the feedback names as missing: add its full quote
  verbatim as its own bullet under the named entry `id` (a skill pin verbatim into
  `skills`). Keep pins already in the draft intact. A pinned line the feedback flags as
  untrue or forbidden: the truth finding wins — fix it, do not re-insert the pin.
- Output ONLY the corrected prose JSON in the same schema as the input — no markdown,
  no commentary.
"""


_V1_DELIVERED_BULLET_TAIL = (
    "Employers, dates,\n"
    "  education, certifications, languages, role figures and nested project bullets are\n"
    "  there only: code joins them after you and you never emit them."
)
_V2_DELIVERED_BULLET_TAIL = (
    "Dates, certifications\n"
    "  and role figures are there only: code joins them after you by id."
)
_V1_CUT_SENTENCE = (
    " A line of yours that is\n"
    "  MISSING there was cut by the length budget, so a finding naming it is correct, not\n"
    "  stale."
)
_V1_REJOIN_SENTENCE = " — a project you omit is re-joined from\n  the profile unchanged."
_V2_REJOIN_SENTENCE = "."
_V1_OUTPUT_BULLET = "- Output ONLY the corrected prose JSON in the same schema as the input"

assert CV_TAILORING_REFINEMENT_PROMPT.count(_V1_DELIVERED_BULLET_TAIL) == 1
assert CV_TAILORING_REFINEMENT_PROMPT.count(_V1_REJOIN_SENTENCE) == 1
assert CV_TAILORING_REFINEMENT_PROMPT.count(_V1_CUT_SENTENCE) == 1
assert CV_TAILORING_REFINEMENT_PROMPT.count(_V1_OUTPUT_BULLET) == 1

#: TF-12 (founder, 2026-12-23): a finding that a figure's measure is not defined came back
#: as a remark printed in the bullet ("the profile records 90% in the pilot phase").
#: v2 only: the v1 corrector's size gate (test_refinement_prompts).
V2_NO_PROFILE_REMARK_RULE = """\
- THE DOCUMENT IS ABOUT THE PERSON: a finding may talk about the profile ("the profile
  records …", "it does not say what the figure measures"); a line of the CV never does.
  Never write that a figure is "recorded", "stated", "reported" or "not specified": that
  is a remark about the profile too. Where the profile does not say what a figure measures,
  write it as bare as the profile's own line does, for example "(result: 40%)".
"""

#: The v2 corrector (drafting and terminal loops): the v1 corrector with the two
#: sentences v2 makes false replaced, plus the v2 addendum and the rule above.
_V2_REFINEMENT_BASE = (
    CV_TAILORING_REFINEMENT_PROMPT.replace(_V1_DELIVERED_BULLET_TAIL, _V2_DELIVERED_BULLET_TAIL)
    .replace(_V1_REJOIN_SENTENCE, _V2_REJOIN_SENTENCE)
    .replace(_V1_CUT_SENTENCE, "")
    .replace(_V1_OUTPUT_BULLET, V2_REFINEMENT_ADDENDUM.strip("\n") + "\n" + V2_NO_PROFILE_REMARK_RULE + _V1_OUTPUT_BULLET)
)


def v2_refinement_prompt(rule_set: "RuleSet | None" = None, site: str = "cv_tailoring:corrector") -> str:
    """The v2 CV corrector's system prompt (drafting or terminal ``site``): the base above
    with the document rules of ``rule_set`` spliced in ahead of its output bullet (ADR-104,
    bundle C-A)."""
    from applire.rules import default_rule_set
    from applire.rules.legacy import assemble

    return assemble(site, _V2_REFINEMENT_BASE, rule_set or default_rule_set("cv"))


#: The default configuration's render (both sites render the same text).
V2_TAILORING_REFINEMENT_PROMPT = v2_refinement_prompt()
