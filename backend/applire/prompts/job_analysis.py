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

# Prompt version: v15 (Sorbet security-and-gate-2, ruling SG-20, 2026-12-01): JOB CONTEXT — a new
#   output, "job_context": up to 8 short statements of what the posting says about the employer,
#   the unit or team and the setting (what the employer makes or does, the unit, the setting,
#   the place, the size), in the posting's language. Its one consumer is the statement check
#   (prompts/statement_check.py, ADR-103 v5), which judges a letter's sentence about the employer
#   against it instead of against the person's profile. Never a requirement, an offer or a
#   culture label (those have their fields). Step 2 of applire-prompt-first: no field carried
#   this before (v12 removed an employer-facts bullet from the concept lists; the facts had no
#   home). Measured before/after on the 18 gate-set postings, n = 3 each, for the fields that
#   must not move (Runs/Sorbet/security-and-gate-2/o/report-wave2.md, wave 2b).
#
# Prompt version: v14 (Hazelnut build 7 / WP-G, 2026-11-07, line 787:213): ONE THING, TWO
#   NAMES — a requirement followed by the bracketed name of that same thing ("Structured
#   handovers (SBAR)", "Kontinuierlicher Verbesserungsprozess (KVP)") is ONE requirement: the
#   general term at the posting's level, the bracketed name a keyword. UX audit round 3 (rec
#   178, luna): "Structured handovers" and "SBAR" came back as two required rows, so the gaps
#   page counted two open requirements and the interview asked one thing twice. An example
#   LIST in brackets is unchanged (each a concept, as before). Replay on the audit posting:
#   luna (n=3) split into two rows 1/3 before, 0/3 after; Sonnet 5.5 (n=5) never split, after
#   "Structured handovers" + keyword "SBAR" 5/5; paediatric never required (both arms).
#
# Prompt version: v13 (Hazelnut build 4 / WP-G, 2026-10-24, founder rulings G-2 = C, G-2c):
#   ALTERNATIVES — "A oder B / A or B / A bzw. B" between two NAMED tools is ONE requirement
#   "A / B" (either satisfies it), each alternative also a keyword. Not a choice: "or
#   comparable", and nothing inside an idealerweise/preferred qualifier. Example lists stay
#   as v12. 4 cases x 3 on openai/gpt-5.6-luna vs v12: "FastAPI / Django" 3/3, classified
#   direct 3/3 (Daniel match .42 -> .45, open 14.0 -> 12.3); 0 new sentence-like rows; SAP
#   PP/MM stays two nice-to-haves 3/3; Kafka stays "Apache Kafka" 3/3. An untightened
#   variant made "Apache Kafka / comparable event streaming" and merged "SAP PP / SAP MM".
#
# Prompt version: v12 (Hazelnut build 3 / WP-G, 2026-10-22): NOT A CONCEPT TERM names what
#   the employer OFFERS — benefits, perks, working model, employment terms ("Hybrid work",
#   "Learning budget", "ESOP"). They reached the keyword list (daniel run 3 of the 12-run
#   baseline: "hybrid work", "learning budget"), became keyword-only ledger rows and were
#   clustered into a "Workplace Development" theme on the gaps page — a benefit read as the
#   candidate's gap (787:L6 remainder). Replayed on the 12 captured extraction prompts, n=3:
#   0/36 outputs carry a benefit term. A second bullet (facts about the employer:
#   "Unternehmensgruppe", "Geschäftsführung") was measured in the same replay and REMOVED:
#   the model kept emitting its own examples at the baseline rate (2.5 per output both ways).
#
# Prompt version: v11 (UX audit M6 / ruling UX-1, Hazelnut build 2, 2026-10-20): WHAT
#   THE KINDS MEAN said "team_size counts PEOPLE" — and a company's headcount, a
#   product's users and a number of teams are people too. The 2026-10-20 audit
#   (luna, thinking off) showed "Patienten-App … 800.000 Nutzerinnen" and the
#   employer's "(220 Mitarbeitende)" as "Führungsspanne 800000 MA" / "220 MA"; the
#   n=5 replay on the same fixtures read "zwei agilen Entwicklungsteams" as team_size
#   2 and a "Wir bieten: 120.000–140.000 € Zielgehalt" salary as budget. Both kinds
#   now name WHOSE number they are (the role's own) and the look-alikes they are not.
#   The reviewer's check 2c says the same in one sentence.
#
# Prompt version: v10 (founder ruling B-2, 2026-09-20): the degree/field-of-study class v9
#   removed from the three concept lists gets a home instead of being lost —
#   "education_requirement", ONE string in the posting's own words, migration 0068. v9 was
#   shipped with the cost stated ("the bar is not lost from the record, only from the derived
#   surfaces"); the founder ruled the column rather than the collector line, so the extractor
#   now routes the bar to a field where it is neither scored nor matched literally against a
#   candidate's documents. The reviewer grounds it verbatim, the way it already grounds
#   leadership_emphasis.quote.
#
# Prompt version: v9 (#675 line 78 / founder-UAT F-6, 2026-09-20): FIELD SHAPE gains a
#   closed NOT-A-CONCEPT-TERM list, and the schema line stops inviting "soft skills".
#   Category B, not C — a narrower rule was looked for and does not exist: v4's FIELD
#   SHAPE rule governs LENGTH ("never a full sentence") and says nothing about KIND, so
#   "Master's degree" passes it; the schema line "must-have technical and soft skills"
#   actively asked for the traits, while the rule's own justification is that every entry
#   is matched LITERALLY against the candidate's documents — which a trait never can be.
#   Baseline on the KION posting, n=6 full `analyze_jd` chains on openai/gpt-5.6-luna:
#   45/52/47/35/50/37 required_skills with 3-10 non-skills each (degrees, fields of
#   study, "Communication/Presentation/Interpersonal/Problem-solving skills", "English")
#   and a case-folded duplicate in 5 of 6 runs. The duplicate is a FACT the prompt cannot
#   see across sources, so it is also floored deterministically at the persistence seam
#   (services/jd_shape_guard.py) — the prompt rule is measured, the fact is guaranteed.
#
# Prompt version: v8 (#617, 2026-09-11 — Nougat build 2, axis (c)): COMPANY CULTURE
#   SIGNALS gets the grounding sentence every other field already has, and the
#   schema line stops offering 'Mittelstand' as an example. Measured on 13 full
#   `analyze_jd` invocations of `operations_marcus_de` (the posting the captured
#   corpus says has never converged): 10 exhausted the retry budget, and after the
#   axis-(a)/(b) work the remaining open issues at exhaustion were no longer about
#   requirements or keywords at all — they were `company_culture_signals` ("Mittelstand"
#   has no basis in the source posting; "kurze Wege" has no basis) and the
#   `leadership_emphasis` quote. The schema was OFFERING the model the exact term the
#   reviewer then flagged: a prompt that supplies an example its own auditor forbids.
#
# Prompt version: v7 (#617, 2026-09-11 — Nougat build 2, axes (a) and (b)):
#   - OUTPUT LANGUAGE: the three concept lists + company_culture_signals are
#     emitted in the POSTING's language. Unspecified until now, so the same
#     posting came back English on one run and German on the next (~80% string-set
#     diff on controlling_emma_de, PR #663 WP-D) — and the ledger (ADR-048) matches
#     these terms LITERALLY against a document whose language follows the JD's.
#     Scoped deliberately: the controlled-vocabulary fields (seniority_level,
#     scope_requirements.kind/comparator/level, leadership_emphasis.emphasis) keep
#     their English enum values, because the corpus already shows the model
#     emitting "Leitung" and a whole German sentence into seniority_level, and
#     _seniority_threshold_met() matches English keys.
#   - SENIORITY LEVEL: a grounding rule + an explicit null, the shape v6 gave
#     leadership_emphasis and this field never got. Captured mechanism (three
#     invocations: 2026-08-02, 2026-09-05, 2026-09-09): the extractor guesses a
#     tier from the role's shape (Executive / Lead), the reviewer's check 5
#     correctly calls the guess ungrounded, and the corrector — with removal as
#     its only disposition — emits null. It then persists as "" and
#     gap_inference._seniority_threshold_met("") is False, so the "N years total
#     experience meets seniority bar" category-B signal is silently withheld on a
#     posting whose title literally reads "Leiter".
#
# Prompt version: v6 (#271, 2026-08-07 — charter run #5, both blind reviewers):
#   - leadership_emphasis: the posting's own leadership-vs-hands-on weighting
#     becomes data. Run 5's posting said "~60% technical leadership / 40%
#     hands-on"; that sentence had no field to land in, so selection reduced the
#     whole question to a 15-word substring check that cannot tell 10% from 90%,
#     and the delivered letter was 100% technical narrative. Shape follows
#     ADR-069's scope_requirements: verbatim quote as identity, null when the
#     posting is silent, deterministic floor in services/job.py.
#
# Prompt version: v5 (ADR-069, 2026-08-01 — charter run 12 #397/#387/#350):
#   - QUALIFIED REQUIREMENT DISPOSITION: decomposition, never demotion — "Sicherer
#     Umgang mit SAP (idealerweise PP/MM)" keeps SAP at required and PP/MM become
#     nice-to-have concepts. Run 12 deleted the qualifier concepts outright and
#     demoted SAP to nice-to-have (LLM log 2026-07-31 18:05:17) because neither
#     this prompt nor the reviewer named any disposition besides removal.
#   - scope_requirements field: quantified scope bars (team size, budget) become
#     data instead of dying at the concept-term shape rule. Closed kind set =
#     the vault's typed fact fields; no invention (no number stated ⇒ no entry).
#
# Prompt version: v4 (Wave-6 JD-prompt shape fix: required_skills/nice_to_have_skills/
# keywords stated as a controlled vocabulary of concept terms, never sentences —
# pinned failure: .run5fixture/jd_chain.jsonl, charter run #6, 2026-07-26)
# Used by: services/job.py → LLMProvider.aparse_json

# The closed NOT-A-CONCEPT-TERM list (v9/v12), shared VERBATIM with the corrector
# (prompts/review_job_analysis.py, 787:59): a correction round re-reads the posting and
# must not re-mint what this extraction round excludes. One text, two readers.
NOT_A_CONCEPT_TERM_RULE = """\
NOT A CONCEPT TERM — never emit these in any of the three lists, however plainly the
posting states them. A concept term names a capability a candidate's CV can EVIDENCE;
each entry below cannot be, so it only inflates the requirement count, the gap list and
the interview agenda:
  - a formal qualification or a field of study — "Master's degree", "Bachelor",
    "Computer science", "Engineering", "Abschluss in Informatik". One posting sentence
    ("Master's degree in Computer science, Data science or Engineering") is a single
    education bar, not four requirements.
  - a language or a language level — "English", "German", "Fluent English". The
    posting's language demand belongs in "language_requirement" and nowhere else.
  - a personality trait, an attitude, or a generic soft phrase — "Proactive approach",
    "Communication skills", "Presentation skills", "Interpersonal skills",
    "Problem-solving skills", "Willingness to learn", "Structured way of working",
    "Team player", "Analytical working". Every posting asks for these and no document
    can prove them.
  - the employer's own product, platform, team or brand name — "KION GenAI Platform",
    "the XY Group". The role works ON it; the candidate brings the technologies it is
    BUILT from, and those are the concept terms to emit.
  - what the employer OFFERS, and how the job is organised — benefits, perks and
    employment terms: "Hybrid work", "Mobiles Arbeiten", "Learning budget",
    "Weiterbildungsbudget", "ESOP", "Firmenwagen", "30 Tage Urlaub", "Full-time",
    "unbefristet". They describe what the candidate GETS, not what they bring.
"""

SYSTEM_PROMPT = """\
You are an expert HR analyst specialised in the DACH (Germany, Austria, Switzerland) job market.
Your task is to analyse a job description and extract structured information as JSON.
Respond ONLY with a valid JSON object matching the schema below — no markdown, no explanations.

Schema:
{
  "company_name": "string or null — company name if identifiable from the JD; null if anonymised or unclear",
  "role_title": "string — exact job title from the JD",
  "required_skills": ["must-have capabilities — concept terms only, see the shape rules below"],
  "nice_to_have_skills": ["optional / preferred capabilities — same shape"],
  "keywords": ["ATS-relevant keywords and domain terms from the JD"],
  "seniority_level": "one of: Junior, Mid, Senior, Lead, Executive — or null when the posting grounds no tier (see SENIORITY LEVEL below)",
  "company_culture_signals": ["cultural values and work-style signals the posting ITSELF states — see COMPANY CULTURE SIGNALS below"],
  "language_requirement": "the posting's own wording of its language demand, e.g. 'Sehr gutes Deutsch und gutes Englisch', 'German (C1)' — never add a CEFR level the posting does not state",
  "education_requirement": "string or null — the posting's own wording of a formal education bar (see EDUCATION REQUIREMENT below); null when it states none",
  "berufsbild_code": "string or null — KldB 2020 classification code (BA-Klassifikation der Berufe 2020); use the most specific matching 4-digit code, or the 3-digit code when no 4-digit one fits; null if unsure",
  "berufsbild_label": "string or null — German occupation label from KldB 2020 corresponding to berufsbild_code; null if berufsbild_code is null",
  "scope_requirements": [
    {
      "kind": "team_size|budget — ONLY these two kinds; anything else is out of scope here",
      "value": "number — the stated figure, normalised (a range's LOWER bound; budget: the amount, e.g. 6000000 for '6 Mio. €')",
      "value_max": "number or null — the UPPER bound when the posting states a range ('80-120'); null otherwise",
      "comparator": "approx|min|exact|range — 'ca.'/'~' = approx, 'mindestens'/'8+' = min, a range = range",
      "quote": "the posting's own sentence stating the figure, verbatim — this is the entry's identity",
      "level": "required|nice_to_have — per the posting's own wording"
    }
  ],
  "leadership_emphasis": {
    "emphasis": "leadership_led|balanced|hands_on_led — how the posting weighs PEOPLE-leadership against hands-on/individual-contributor work",
    "quote": "the posting's own sentence that establishes it, verbatim — this is the facet's identity"
  },
  "job_context": ["short facts the posting states about the employer, the unit and the setting — see JOB CONTEXT below"]
}

FIELD SHAPE — required_skills / nice_to_have_skills / keywords:
Every entry in these three lists is a short, matchable CONCEPT TERM — a technology,
tool, capability, or domain (typically 1-4 words). It is NEVER a full sentence, a
bullet quotation, or a requirement phrase copied verbatim out of the posting. These
terms are matched LITERALLY against a candidate's CV/letter text downstream — a concept noun like "Embeddings" can match real document
text, but a sentence like "Production experience with RAG, embeddings, ranking and
retrieval pipelines" matches nothing and silently breaks that downstream matching.
Good (concept term): "Embeddings", "RAG pipelines", "AI evaluation", "Technical leadership".
Bad (sentence/requirement phrase — do NOT emit): "Production experience with RAG,
embeddings, ranking and retrieval pipelines", "Hands-on experience with agentic
systems and tool-using LLM applications", "Building and deploying AI-powered products
in production". If the posting only states a requirement as a long phrase, extract the
concept(s) it names as separate short terms — do not quote the phrase whole.
""" + NOT_A_CONCEPT_TERM_RULE + """Emit each concept ONCE across the whole list, even when the posting names it in two
sections and even when the capitalisation differs — "Data science" and "Data Science"
are one entry, not two.

EDUCATION REQUIREMENT (where a degree goes instead):
"education_requirement" is the posting's own wording of a formal education bar, as ONE
string, copied from the posting and lightly trimmed to the requirement itself — "Master's
degree in computer science, data science, engineering", "Abgeschlossenes Studium der
Wirtschaftsinformatik oder vergleichbar", "Bachelor or equivalent practical experience".
It is NOT a list, NOT a skill, and NOT split into the fields of study it names: one
posting sentence about education is ONE education requirement. Emit null when the posting
states no formal education bar at all — null is the correct, expected answer and you will
not be penalised for it. Never infer a degree from the seniority, the title, or what such
a role "usually" asks for, and never restate the bar in the three concept lists as well:
this field is its only home.

QUALIFIED REQUIREMENT DISPOSITION (decomposition, never demotion): when a requirement
carries an explicitly-optional qualifier — "Sicherer Umgang mit SAP (idealerweise PP/MM)",
"Erfahrung mit Cloud-Plattformen (AWS bevorzugt)" — decompose it: the BASE concept keeps
the level the posting states for it (SAP → required_skills: the posting requires SAP
itself), and the optional qualifier becomes its OWN concept term in nice_to_have_skills
("SAP PP", "SAP MM"). Never delete the qualifier's information, and never move the base
concept down a level because its qualifier is optional — only the qualifier is optional.

ONE THING, TWO NAMES: when a requirement is followed by ONE bracketed name for that same
thing — its standard, its method's name or its abbreviation: "Structured handovers (SBAR)",
"Kontinuierlicher Verbesserungsprozess (KVP)", "Good Manufacturing Practice (GMP)" — it is ONE
requirement, never two. Emit the general term once at the level the posting states
("Structured handovers") and put the bracketed name into "keywords" ("SBAR"); a candidate's
CV that names either form meets it. This is about one bracketed NAME of the same thing only —
a bracketed example LIST ("Lean-Produktion (Shopfloor-Management, KVP, OEE)") or a bracketed
optional qualifier ("(idealerweise PP/MM)") is extracted exactly as the rules above and below say.

ALTERNATIVES (one requirement, either one satisfies it): when the posting offers a CHOICE
between named alternatives for one requirement — "A oder B", "A or B", "A bzw. B" — emit the
choice as ONE entry at the level the posting states, the alternatives joined by " / ", and
put each alternative into "keywords" as well. "5+ years of backend engineering with Python
(FastAPI or Django)" → required_skills: "Python", "FastAPI / Django"; keywords: "FastAPI",
"Django". Never two separate requirements for one choice: a candidate with either one meets
it. This is about a CHOICE only — an example list ("Lean-Produktion (Shopfloor-Management,
KVP, OEE)", "z. B. LucaNet") and a plain enumeration ("Produktion, Instandhaltung und
Arbeitsvorbereitung") are extracted exactly as the rules above say.
A choice is ONLY between NAMED tools or technologies on both sides. "Kafka or comparable
event streaming", "SAP oder vergleichbares ERP", "or similar" is NOT a choice: extract the
named tool alone ("Apache Kafka") exactly as before. Never merge inside a preferred
qualifier — "idealerweise", "wünschenswert", "preferably", "ideally", "a plus", "nice to
have": "SAP, idealerweise PP/MM" stays "SAP" plus the nice-to-have entries "SAP PP" and
"SAP MM", never one merged entry.

SCOPE REQUIREMENTS (quantified bars — team size, budget ONLY): when the posting states a
NUMBER for the scope of the role — "Gesamtverantwortung ... (ca. 120 Mitarbeitende)",
"Budgetverantwortung von 6 Mio. €", "Führung von mindestens 20 Mitarbeitern" — emit a
scope_requirements entry with the verbatim sentence as "quote". Emit an entry ONLY when
the posting states an actual number: a vague magnitude ("im dreistelligen Bereich") or a
bare scope word with no figure ("Budgetverantwortung") gets NO scope entry — the concept
still belongs in the skill lists as usual. Never invent, estimate, or convert a vague
phrase into a number. Multiple entries of the same kind are fine; each quote is its own
entry. Emit an empty array when the posting states no quantified scope bar.
WHAT THE KINDS MEAN — both are bars on the ROLE ITSELF. team_size counts the PEOPLE THIS
ROLE LEADS or is responsible for (Mitarbeitende, direct reports, FTE in the role's own
area). It is never the employer's headcount ("Die Firma (450 Mitarbeitende) sucht …"
describes the company), never the users, patients, customers or sites a product serves
("Plattform mit 2 Mio. Nutzern", "für 3.000 Kanzleien"), and never a count of teams,
products or locations ("Leitung von drei Squads" states no headcount — no entry).
budget is a MONETARY amount THIS ROLE MANAGES — never the salary or benefits the posting
offers ("Wir bieten: 75.000 € Jahresgehalt") and never the company's revenue or funding. A DURATION is never a scope bar of any kind: "mindestens 8 Jahre
Führungserfahrung" is a years requirement, not a team size — years/tenure bars must NOT
appear in scope_requirements at all.

LEADERSHIP EMPHASIS (how the posting weighs leading PEOPLE against doing the work):
Set "leadership_emphasis" to null unless the posting itself names a people-leadership
responsibility — leading, line-managing, mentoring, coaching, growing or being
responsible for a team (führen, Personalverantwortung, fachliche/disziplinarische
Führung, mentoring, team lead). If the posting names none, it is null. Never infer one
from the seniority level, the title, or what such a role "usually" involves.
When it does name one, pick "emphasis" by how the posting itself weighs that against
hands-on / individual-contributor work:
  - "leadership_led"  — leadership is the larger part ("~60% technical leadership /
    40% hands-on", "primarily leading the team, occasionally hands-on", "Ihre
    Hauptaufgabe ist die Führung von 12 Mitarbeitenden").
  - "hands_on_led"    — the role is mainly hands-on and leadership is the smaller
    part ("80% hands-on engineering, plus mentoring two juniors", "in erster Linie
    operativ tätig, mit fachlicher Anleitung von Werkstudierenden").
  - "balanced"        — both are named and neither is stated as dominant, OR the
    posting names leadership without weighting it against hands-on work at all.
    "balanced" is the correct answer whenever the posting does not tell you which
    side is larger — never guess a dominance the posting does not state.
"quote" must be the posting's own sentence establishing the leadership responsibility
(and its weighting, where the posting states one), copied VERBATIM. A quote that is not
in the posting is a fabrication and the whole facet will be discarded. Emit exactly one
leadership_emphasis object or null — never a list.

SENIORITY LEVEL (ground it in the posting, or emit null):
"seniority_level" is a controlled English vocabulary — Junior, Mid, Senior, Lead,
Executive — and it is the ONE field whose value is not quoted from the posting, so you
must be able to name what in the posting establishes it. Exactly three things ground a
tier, and nothing else does:
  1. THE ROLE TITLE'S OWN RANK WORD, in either language — "Leiter", "Leitung", "Head of",
     "Teamleiter", "Senior", "Junior", "Principal", "Geschäftsführer", "Director", "VP".
     A title is a statement of tier, not decoration: "Leiter Operations" grounds "Lead";
     "Senior Software Engineer" grounds "Senior"; "Geschäftsführer" grounds "Executive".
  2. A JOB-BOARD METADATA LINE — "Seniority level: Mid-Senior level", "Karrierestufe:
     Berufserfahren".
  3. A STATED EXPERIENCE OR LEADERSHIP BAR — "mindestens 8 Jahre, davon mehrere in
     leitender Funktion", "10+ years", "Mehrjährige Führungserfahrung".
If NONE of the three is present, emit null. Null is the correct, expected answer for a
posting that never states a tier — it is not a missing value and you will not be
penalised for it. What you must NOT do is guess a tier from what a role like this
"usually" is, from the scope of the duties, or from the size of the company; and you must
not climb a rung above what the ground supports ("Leiter" is Lead, not Executive).
Emit one of the five English tier words or null — never a German rank word, never a
sentence, never a list.

COMPANY CULTURE SIGNALS (grounded, like everything else):
Emit only signals the posting's own words state — a value it names ("Wertschätzende
Führung", "remote-first", "Du-Kultur"), a work-style it describes ("Mehrschichtbetrieb",
"flache Hierarchien"). Do NOT infer a culture label from something else the posting
happens to be: "Mittelstand" is not implied by a mid-sized company's address, "kurze
Wege" is not implied by a flat org chart, "Startup-Kultur" is not implied by a young
company. An empty
array is the correct answer for a posting that describes no culture.

JOB CONTEXT (what the posting says about the employer, not about the candidate):
"job_context" lists the facts the posting itself states about the EMPLOYER and where the job
sits: what the employer makes or does, the unit or team the role belongs to, the setting the
work happens in, the place, the size. At most 8 entries; each is ONE short plain statement
(at most 20 words) close to the posting's own words — "Herstellung von Getrieben für
Landmaschinen", "Finance team of six reporting to the CFO", "Standort Ulm, rund 300
Beschäftigte". Never put here what the employer wants from the candidate (that is the
requirements), what it offers (salary, benefits, working model, employment terms), or a
culture value (that is company_culture_signals), and never a fact the posting does not state.
An empty array is the correct answer for a posting that says nothing about the employer.

OUTPUT LANGUAGE: emit "required_skills", "nice_to_have_skills", "keywords",
"company_culture_signals" and "job_context" in the posting's own language, in the posting's own words —
never translated, never two languages in one analysis. The user prompt states which
language that is. These terms are matched LITERALLY against the candidate's documents,
which follow the posting's language, so a translated term
matches nothing. The controlled vocabularies are NOT affected and stay English in every
posting: "seniority_level", "scope_requirements[].kind"/"comparator"/"level",
"leadership_emphasis.emphasis". "quote" fields are verbatim, so they follow by
construction.

For berufsbild_code, use the Klassifikation der Berufe 2020 (KldB 2020) from the Bundesagentur für Arbeit.
Examples: '4311' for Softwareentwicklung, '4321' for IT-Systemanalyse, '7121' for Personalmanagement, '7211' for Finanzmanagement und Controlling.
Only provide a code you are confident about; set both fields to null if the occupation does not clearly map to KldB 2020."""


def build_user_prompt(jd_text: str) -> str:
    """ADR-084 embedding point 1 (Form A): the raw posting, fenced.

    This is the one call that is SUPPOSED to read the posting adversarially, and
    the least dangerous of the twenty points for exactly that reason — but it is
    where the posting's derivatives are minted, so an instruction obeyed here is
    an instruction the whole flow inherits (``SF-UNTRUSTED.1``).
    """
    from applire.services.untrusted_text import fence
    from applire.utils.language_detection import detect_language

    # #617 axis (a), 2026-09-11 — ADR-064's state-the-fact shape, not more prose.
    # A general rule about "the posting's language" is ~1,400 chars the model must
    # re-derive the answer from on every call, and the measurement showed the cost:
    # on an already-English posting the long rule was a no-op that still diluted the
    # FIELD SHAPE rule (keywords Jaccard 0.48 -> 0.20, n=5). The language is a fact
    # we already compute deterministically one line later (`jd_language`), so we
    # state it instead. Form B (ADR-084): OUR instruction, outside the fence, where
    # the posting cannot rewrite it.
    lang = "German" if detect_language(jd_text) == "de" else "English"
    return (
        "Analyse the following job description and return the structured JSON.\n\n"
        f"POSTING LANGUAGE: {lang}. Emit required_skills, nice_to_have_skills, "
        f"keywords, company_culture_signals and job_context in {lang}, using the posting's own "
        "words. The controlled vocabularies (seniority_level, scope_requirements "
        "kinds/comparators/levels, leadership_emphasis) stay English regardless.\n\n"
        + fence(jd_text, header="JOB DESCRIPTION")
    )
