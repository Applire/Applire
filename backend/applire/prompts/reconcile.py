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

"""ADR-046 — the single-call profile-reconciler prompt.

The reconciler receives the WHOLE current master profile plus a chunk of new
information and emits a typed batch of ops (see ``services/profile/reconcile/
ops.py``) that the deterministic applier folds into the profile. One LLM call,
no tool loop. The distinctive phrase "profile reconciler" is the mock fingerprint
(``providers/llm/mock.py``) — keep it in the system prompt.

Version history — every rule change with its MEASURED effect
------------------------------------------------------------

The rule against which this header exists: **a rule may not be added, widened or
removed without a measurement of what it changed.** The 2026-08-31 incident that
made it a rule — a rule widened to cover a shape the model was already ignoring,
668 prompt chars for nothing — is recorded in the ``applire-prompt-first`` skill.
Numbers below are from ``scripts/model_matrix.py``, n=10 per shape, shapes
S6/S7/S8, three models over OpenRouter with reasoning on; records in
``Documents/Runs/Nougat/build-1/p/runs/``. Rates are lost-turn / malformed /
wrong-slot per shape; "qualified" is RULING O3-1's threshold set.

* **15,118 chars, 14 rules** — the state the 11-model matrix measured
  (2026-09-09). Every model sub-par; two structural diseases named in
  ``o3/failure-taxonomy-2026-09-09.md``.
* **16,244 (#684, ruling V-0/V-6, 2026-09-08).** ``UpsertWork.role`` optional +
  "role only when stated"; ``add_bullets`` gains "a bullet carries ONLY the
  clause about ITS OWN entity"; ``upsert_skill.years_experience``.
  *Measured:* ``glm-5.3-flash`` malformed 40 %→0 % on S7 (all 8 rejected ops had
  been ``upsert_work.role:string_type``); ``gpt-5.6-luna`` sub-par → **qualified**
  (S7 lost 20 %→0 %, wrong-slot 30 %→0 %).
* **16,660 (M-1, 2026-09-09).** Rule 9's "an answer that does not address the
  question contributes nothing about the question's topic" replaced by "A DENIAL
  IS ABOUT ITS OWN ITEM AND NOTHING ELSE …", with the S6/S7/S8 sentence as the
  worked example; rule 9's own empty-output escape deleted, leaving the single
  one in the output-format preamble (contradiction C2 of ``o3/prompt-health.md``).
  *Measured:* ``glm-5.3-flash`` sub-par → **qualified** (S7 lost 10 %→0 %), and
  its completion tokens for the same 30 turns fell 109,253 → 57,202 (-48 %) with
  S6/S7 p50 latency 45 s→6 s / 63 s→7 s — the model had been spending reasoning
  budget on the contradiction. ``ministral-8b`` malformed 10/20/10 → 0/20/0.
  No regression on ``gpt-5.6-luna``.
* **17,599 (M-2, 2026-09-09).** Rule 1 gains "ONE SENTENCE NAMING SEVERAL
  EMPLOYERS IS SEVERAL FACTS", the split-per-employer instruction and the worked
  Halvard/Aldmoor/Laborverbund example (the document-harm class, 7 of 11
  models — taxonomy §3.3).
  *Measured:* ``ministral-8b`` sub-par → **caveat** (S7 malformed 20 %→0 %; its
  remaining rejection is one ``upsert_work.ref:missing``). No regression on the
  two qualified models.
* **18,562 (M-3a, 2026-09-09).** Per-op ``REQUIRED:``
  lines beside each op, stating that required fields are required **also when
  ``target`` names an existing entity** (the dominant drift shape across two
  models and two gateways, taxonomy §3.5); ``evidence`` named as a LIST on
  ``upsert_skill`` and ``upsert_story``; the ``evidence`` / ``experience_refs``
  naming clash between the op side and the rendered vault named in one clause.
  *Measured:* see ``p/report.md`` — the A3 row.
* **18,819 (M5.1.4, 2026-09-11).** The output envelope gains an OPTIONAL
  ``empty_reason`` (``already_known`` | ``question_only`` | ``nothing_actionable``),
  asked for only when ``ops`` is empty (+257 chars in the preamble; the USER
  prompt's own envelope line is untouched, so the #688 goldens are byte-identical).
  *Measured* (arm A1 vs A0, n=10 × S6/S7/S8 + the new S10 "restated fact, nothing
  new"): on S10 ``gpt-5.6-luna`` and ``glm-5.3-flash`` emitted zero ops AND the
  correct ``already_known`` **10/10 each**; ``ministral-8b`` wrote ops for the
  restated fact 10/10 (pre-existing behaviour) and therefore correctly omitted the
  field. No model crossed a threshold on S6/S7/S8 in either arm. Known
  non-compliance, harmless by construction: ``ministral-8b`` volunteers the field
  on a NON-empty batch 3 of 40 turns, against the "omit it whenever ops carries an
  op" clause — the witness only ever reads it when nothing landed.
* **18,703 (M5.1.1 (1), 2026-09-11).** Rules 12 and 14 merged into ONE quantified-
  role-facts rule with branches (a) where the figure lives and (b) what
  ``team_size`` counts (−105 chars, 14 rules → 13; branch (b) keeps the literal
  phrase ``TEAM_SIZE SEMANTICS``, which
  ``tests/unit/test_team_size_semantics_prompt_parity.py`` pins across all three
  emitters — the first cut of this merge dropped it and the parity test caught it.
  **Arms A2 and A3 measured that first cut**, whose branch heading read "WHAT
  ``team_size`` COUNTS (#562)"; the shipped text differs from it by that heading
  alone and is what arm A4 measures). The two halves used to sit
  ~4,000 chars apart and each restated the other's closing sentence ("the figure
  still belongs in the bullet text"). *Measured* (arm A2 vs A1, n=10 × S6/S7/S8 +
  S10): **no model crossed any threshold on either arm** — all three qualified
  over S6/S7/S8 in both. Movements at n=10 are inside this harness's noise and are
  NOT claimed as an effect: ``ministral-8b`` S7 malformed 0.0 → 0.1, its station
  coverage S6 0.93 → 0.90 / S7 0.60 → 0.90 / S8 0.87 → 1.00; ``luna`` 1.00
  coverage and 0.0 on every rate in both arms. The change is shipped for the
  structure (one rule, one place, no 4,000-char separation), not for a number.
* **19,007 (M5.1.1 (3), 2026-09-11).** Rule 4's ``NEVER infer`` scoped to fact
  CONTENT (+289 chars). The prompt told the model "NEVER infer, embellish, or
  fabricate" in rule 4 while rule 1 REQUIRES a semantic entity match across
  DE/EN, synonyms and abbreviations — the one inference the reconciler must make
  was forbidden by the rule next to it (contradiction C? of
  ``o3/prompt-health.md``). Rule 4 now states what it governs (WHAT a fact says)
  and names what it does not (WHICH entity it belongs to), with rule 1's own
  worked pair as the example. *Measured* (arm A3 vs A2, n=10 × S6/S7/S8 + S9 +
  S10): **all three models qualified in both arms**; on A3 every model was 0.00
  on malformed, wrong-slot and error across S6/S7/S8, and ``glm-5.3-flash`` was
  transport-clean for the first time in the sequence. ``ministral-8b``'s station
  coverage moved S6 0.90→0.80 / S7 0.90→0.90 / S8 1.00→0.93 — inside this
  harness's n=10 noise, not claimed as an effect.
* **NOT SHIPPED — M5.1.1 (2), measured 2026-09-11 (arm A4).** Rules 2's ONE
  CONTAINER clause, rule 7 and rule 13 were collapsed into ONE rule 7 ("THE SAME
  THING SAID AGAIN") with three branches — (a) same entity, new name → an upsert,
  (b) same fact, changed claim → ``flag_conflict``, (c) same fact, same claim →
  stay silent — removing the forward cross-reference and the three-way verdict.
  Size-neutral (19,007 → 19,050), 13 rules → 12. **Reverted**, per ruling
  M5.1.1's own condition that a change degrading a model is not shipped:
  ``ministral-8b`` crossed the malformed-op threshold on S8 (0.00 → **0.20**),
  and the rejections are a failure shape that appears NOWHERE in arms A0-A3 —
  ``upsert_work.ref:missing``, twice, against ``company:missing`` every other
  time. ``gpt-5.6-luna`` was 0.00 on everything and 10/10 on S9.
  **This measurement confirms the open hypothesis of ``o3/prompt-health.md`` §2**
  ("``ref`` is required by the schema on all three entity ops and appears only in
  the shared preamble and in rule 3 — 1,400-3,300 chars away from the per-op line
  a model re-reads"): the collapsed rule 7 is 2,634 chars and pushes rule 3's
  ``ref`` instruction further from the ops that need it, while branch (a)'s own
  imperative names ``target`` and never ``ref``. **The next attempt** should name
  ``ref`` inside branch (a) (M-3a's own lesson, per-op REQUIRED lines) and be
  re-measured; the collapse itself is not refuted, its wording is.
  *Also measured on the way, and worth keeping:* shape **S9** gives rule 13 —
  the longest rule in the prompt, never exercised by any shape until now — its
  first measurement: ``flag_conflict`` on **10/10 turns for all three models**
  in arm A3, and nothing else emitted. Rule 13 earns its 1,399 chars.
* **20,106 (#707, 2026-09-16).** The vocabulary gains
  ``match_existing`` (target + incoming; writes nothing; the six flat sections)
  and rule 5 an ALREADY THERE paragraph: a translated / synonymous /
  abbreviated restatement with nothing new is a match, never an upsert, never
  silence. Why: on a DE→EN second-source import the model correctly emitted
  nothing for ``English``/``Englisch`` and the import witness — which can only
  see ops and near-dupes — listed nearly every entry of the second CV as not
  carried (Bug #707). Silence was the model's only way to say "already there",
  and silence is indistinguishable from dropping. Placed in rule 5, the rule
  that already owns flat-section restatements (a refuter showed rule 7's
  engagement scope would have generalised the op onto jobs). *Measured
  (arm B1 vs the A3 baseline of 2026-09-11, n=10 × S6/S7/S8/S9/S10, three
  models):* no threshold crossed on any model — the shipping condition holds.
  ``gpt-5.6-luna`` 0.00 on every rate S6–S9, identical to A3 (S10 100 % zero-op
  both arms — the correct outcome, excluded from the verdict). ``glm-5.3-flash``
  0.00 on every rate S6–S9, identical to A3; S10 zero-op 100 % → 90 % (one turn
  restated the vault line as an ``add_bullets`` — not the new op, which no model
  emitted on S6–S10: no shape restates in another language). ``ministral-8b``
  0.00 everywhere except S7 malformed 0 % → 10 % (= the threshold, not over it;
  the one rejected op is ``upsert_work.company:missing``, its historical S7
  shape). n=10 cannot call either movement an effect. The op's USE is measured
  on the real DE→EN two-CV replay (dev stack, luna, n=3 per arm): before, the
  witness listed the two translated languages in 2/3 runs and the model upserted
  them as duplicates in the third; after, ``not_applied`` was empty 3/3, the
  vault kept exactly two language rows 3/3, and translated-skill duplication fell
  from 3 extra rows per run to 3/1/0. The model also matches word-for-word
  restatements the paragraph exempts (a receipt line, no write). Records:
  ``Documents/Runs/Nougat/uat-fixes-2/``; $0.32 for the arm.
* **20,320 (#715, 2026-10-07).** Shipped after ruling V-4/MD2-10's n=10
  measurement (WP-M, below). ``match_existing`` now
  also names jobs ("Company / Role") and volunteering ("Organization / Role"),
  and projects by title — for an engagement only when the employer is named
  differently and the title is the same (a different TITLE stays rule 7). The
  ALREADY THERE paragraph names "project or job" and "a shorter or older
  employer name". Why: the #715 shape (same title, the employer written
  "Labvantage" for "Labvantage Solutions GmbH") had no way to say "already
  there" except silence, and the witness listed it. The engagement binding is
  deterministic (same stated start month), and alternate names are recorded
  only from that binding (ADR-046/063 amended 2026-10-07). *Measured:* use, on
  the synthetic Strawberry-V replays (luna, n=5 per arm): the #715 shape was
  listed in 4/5 runs before and 0/5 after; the C arm (one Kolping entry fewer)
  2/5 → 0/5; the #707 case unchanged at 0/5. The negative case (Novartis Pharma
  AG / Data Scientist, other start month) was created as its own job 5/5 in
  both arms. Matrix S6–S10 n=5: ``gpt-5.6-luna`` 0.00 on every rate (S10
  zero-op 100 % — correct). ``glm-5.3-flash`` S6/S9 malformed 3/9 and 2/10
  valid turns over two arms against 0/4 and 0/5 on the old prompt the same day
  (ops without an ``op`` key, union_tag_not_found ×10; one ``upsert_publication``
  without a title) — n too small to separate from noise (≈p 0.15), and it is
  the precedent-M5.1.1(2) question M answers. Records:
  ``Documents/Runs/Strawberry/build-2/v/runs/``. *V-4, measured (WP-M,
  2026-10-07):* the B arm is this tree with the three prompt hunks AND the
  ``MatchExisting`` schema description reverted (``schema_out`` sends op
  docstrings to the model, so the commit changed both). ``glm-5.3-flash`` n=10:
  malformed 0/15 valid S6 (120 s + 180 s timeout arms) and 0/10 S9 on this
  prompt, 0/14 and 0/10 on the old one; ``gpt-5.6-luna`` 0.00 on every rate in
  both arms. No threshold crossed, so the wording stays. Pooled with V's arms:
  5/44 vs 0/33 turns (one-sided Fisher p≈0.055), and the op-less-op shape did
  not recur in 49 valid glm turns; the full S1–S8 matrix then showed it once on
  S3 (1/9), and an S3 re-measure at n=10 gave 0/9 after vs 0/8 before (1/18, under
  the bar). Records: ``tests/files/model_matrix/results/2026-10-07/``.
* **20,543 (V-6, 2026-10-08).** ``upsert_skill`` gains an optional ``target``
  (one sentence in its op description: the id of the profile's skill when the
  new information names it differently — never a second skill under the new
  name), and rule 5's ONE-WRITE list of ops that "record that decision via
  target" names ``upsert_skill`` beside the engagement upserts. Why (E2E-3 a): with reasoning OFF (the stack's setting) luna linked
  translated skills to their jobs through a TARGET-LESS ``upsert_skill`` under
  the incoming name in 6/10 replays of the captured delivery prompt (real path
  3/3) — the op had no way to name the existing skill, so each link created a
  duplicate; jobs never duplicated because ``upsert_work`` has a target. The
  applier merges a targeted op into its skill and receipts it; the import
  bridge records the document's name as the alias (ADR-046/063 amended
  2026-10-08). *Measured* on the captured delivery prompt, luna, with
  OPENROUTER_DISABLE_THINKING=true read from the stack's own ``.env`` (n=10
  per arm): runs with a translated duplicate 6/10 on the old prompt → 3/10
  with the op sentence alone (the model still re-created three skills
  untargeted in 3 runs) → 0/10 with the sentence AND the rule-5 list entry;
  that arm recorded all 4 skill aliases 10/10 and left ``not_applied`` empty
  10/10. Negative case (two genuinely new skills added to the same input,
  n=3): both created 3/3, never targeted; one run re-created REST APIs
  untargeted (1/3, so 1 in 13 on this input overall). Case B (Strawberry-V
  synthetic, n=3): unchanged — 0 not carried, Novartis Pharma AG still its
  own job, the employer and skill aliases as before. With reasoning ON the old
  prompt already showed 0/15 — the thinking setting must be stated on every
  measurement of this prompt. Records: ``Documents/Runs/Strawberry/build-2/fix-e2e3/runs/``.
* **21,328 (Hazelnut F2, 2026-10-18, ruling R-11).** Rule 9 gains "A DENIAL
  NAMES AN ITEM, NEVER MISSING EVIDENCE" with one contrast pair. Why: the
  delivery run persisted five ``denied_concepts`` rows for sentences that only
  withheld more detail ("Eine konkrete Investitionssumme dazu kann ich nicht
  nennen"), which breaks ADR-059's contract (a denial records what the person
  disclaimed). ADR-062 rules out a code gate on that judgement. The examples
  are held out: no captured phrase is in the prompt. *Measured* on the 5
  captured non-elaboration calls plus 4 controls (IFS/BRC ×2, a domain, a scope
  of responsibility), n=3, reasoning OFF. Target calls emitting a denial:
  ``gpt-5.6-luna`` 15/15 → 3/15 on the profiles as captured (all on one shape,
  "Weitere eigene Digitalisierungsprojekte kann ich nicht nennen") and 1/15 with
  the run's earlier spurious rows stripped from the profile; ``ministral-8b``
  6/15 → 9/15 as captured, most of them echoes of the carried rows, and 1/15
  stripped. Controls kept 12/12 on luna in both arms. ``ministral-8b`` keeps
  every control except the scope one (#54), which it already dropped 3/3 on the
  old prompt. No stated fact lost; one luna run answered ``already_known`` for
  facts the profile already held. An item-free first wording (v1, "declining
  more detail denies nothing") reached only 7/15 on luna and was not shipped.
  Records: ``Documents/Runs/Hazelnut/build-1/h/evidence-F2-replay-*.md``.
* **24,157 (Hazelnut build 2 WP-V, 2026-10-20, rulings V-3 / V-6).** Four
  amendments, each replayed on persisted input (``gpt-5.6-luna``, Requesty,
  reasoning OFF, n=5 per arm; records under
  ``Documents/Runs/Hazelnut/build-2/v/*-replay/``). (1) Rule 7 "A PROMOTION IS
  NOT A DIFFERENT TITLE" (783:L88, founder V-3 = A then V-6 = B): an incoming
  dated position whose title differs and whose span covers only part of the
  existing entry is ASKED about (request_confirmation, merge / add_separate,
  the V-5 engagement context). Partly covering Senior Designer folded in 5/5 →
  asked 4-5/5; a same-title dated position is asked too (5/5, not targeted).
  (2) ``upsert_skill``: a figure's name is not a skill (783:L100), 8/15 → 0/15,
  figure kept 15/15. (3) ``add_bullets`` NOT A SECOND TIME (783:L43), restated
  bullets 39 → 17 with a held-out example, other bullets 40 → 37. (4) Rule 9 "A
  DENIAL WITH AN EXCEPTION KEEPS THE EXCEPTION" (783:L101), bare-field denial
  10/10 → 0/10, plain-denial controls 15/15. +2,829 chars; the attention cost
  above applies.
* **24,292 (Hazelnut build 2 WP-R2, 2026-10-21, delivery F1).** Rule 9's "A
  DENIAL NAMES AN ITEM, NEVER MISSING EVIDENCE" sentence gains ", or that only
  postpones an item to a later answer (…)" with two held-out examples (+135
  chars). Why: the build-2 delivery run recorded "Zur OEE-Steuerung sage ich
  gleich mehr, wenn es um unser MES geht" as the denial "OEE-Steuerung"; the
  ledger floor then sank the JD's bare "OEE" (containment) and the signature
  result "OEE 61 % → 73 %" from the next answer reached neither document (same
  symptom as build-1 delivery-3 M1). The old sentence covered withholding MORE
  evidence about what was stated, never postponing an item. *Measured* on the
  verbatim captured prompts (``gpt-5.6-luna``, Requesty, reasoning OFF). Old
  prompt, three replicates: captured deferral recorded as a denial 15/30, a
  held-out synthetic deferral ("Kafka I'll come back to …") 12/30. Shipped
  text: 0/10 and 0/10; a sibling arm with the same words plus a stray line
  break (two replicates): 1/20 and 0/20. Plain-denial controls (IFS/BRC inside
  SAP facts, blockchain/crypto, PSD2/BaFin, exactly-once, a scope of
  responsibility) kept on every replay in every arm; the L101 exception
  control 24/25 old → 4/5 shipped, 18/20 sibling. **Known side effect,
  accepted:** the anaphor junk denial "der Standard" (from "Der Standard wäre
  neu für mich" after an IFS/BRC denial) 0/20 old → 1/10 shipped, 8/20
  sibling; it floors only a JD term literally "Standard". A separate-paragraph
  wording with a "name the item, never a pointer" sentence (+432 chars) held
  the junk at 1/20 but dropped the exception control to 11/15 (bare
  "Konsumgüter" denying what the same sentence affirms) and was not shipped.
  Records: ``Documents/Runs/Hazelnut/build-2/r2/f1-replay/``.
* **24,366 (Hazelnut build 3 WP-V, 2026-10-22, ruling V-2 = A).** ``upsert_skill``'s
  "proficiency MUST be one of …" becomes "ONLY a level the new information states
  for this skill, then one of …; omit it otherwise" (+74 chars) — the same change
  the extraction prompts got (``Skill.proficiency`` optional, default ``None``,
  ADR-013/061 amended 2026-10-22). Why: the UX audit found every imported skill at
  "Mittel"; a required field with a four-value enum makes the model pick one. The
  extraction half is measured (two audit CVs, luna, thinking off: 23 of 24 skills
  ``null``, the one level stated in the CV text); this reconcile line was not
  replayed separately — it removes a demand, it adds none.
* **24,580 (Hazelnut build 3 WP-A, 2026-10-22, Bug #801).** ``match_existing`` gains a
  REQUIRED ``existing`` (the target's name as the profile writes it), and a targeted
  ``upsert_skill`` gives it too (+214 chars; the op schema requires the key on
  ``match_existing``). Why: the UX audit bound "REST APIs" to the id of "Mentoring";
  replays of the persisted input (luna, Requesty, thinking off, the stack's op schema)
  bound REST APIs to "REST API design" in every run that bound it (27/27) — the intent
  was right, the id slipped (also seen: AWS → the adjacent "ECS"). The echo lets the
  committer refuse an id that names another entry (``reconcile/binding_guard.py``,
  ADR-046 am. 2026-10-22). *Measured:* echo present on 178/178 bindings (audit input n=6,
  held-out stress case of 33 genuine renames n=3), equal to the target's own name or
  label on every one; genuine renames bound 96/96 (157/160 on the old prompt, n=5);
  no new false binding. **Not shipped:** a rule "only the SAME thing — a broader,
  narrower or related entry is a DIFFERENT one" (+490 chars): the one over-binding
  the stress case provokes ("Budget responsibility" → "Budgetplanung") stayed 5/5, so
  it bought nothing measurable. Records: ``Documents/Runs/Hazelnut/build-3/a/``.
  **Also not shipped (founder ruling a-1 = B, then its own fallback A):** two wordings
  against related-skill bindings, each measured n=5 per case on the stress case, the
  captured German Budget call and the SQL/PostgreSQL and EPR/Cerner captures —
  W1 "the two names must be INTERCHANGEABLE … a related, broader or narrower
  capability is a new entry" (+284): stress Budget 5/5 → 4/5, captured Budget 3/5 →
  0/5; W2 = W1 + "a translation says the same words in the other language" (+460):
  4/5 and 3/5. The two other captures were 0/5 on every arm including today's (both
  were id slips, not related-skill judgements), and W1/W2 each lost the languages in
  2/5 stress runs (0/5 on today's). No wording dropped the rate on every case.
* **25,383 (Hazelnut build 4 WP-V, 2026-10-24, R2-4).** Rule 7 gains the
  concurrent-role clause (+803 chars): a role held ALONGSIDE the existing one at
  the same employer is neither a synonym nor a promotion — target the existing
  entry, ``role`` = the additional title, ``start_date`` = when IT began, never
  the promotion question. Why: the UX audit's second concurrent role (round-2 log
  rec 208, "Since September 2026 I've also been tech lead …") echoed the held
  title, so no alias was written; rule 7 named synonyms and promotions only (B).
  *Measured* (luna, thinking off, captured input, n=5): rec 208 alias 0/5 → 5/5
  (all with start 2026-09; an intermediate wording without the worked example
  reached 4/5); rec 199 5/5 → 5/5 (2026-08); held-out promotion still asks 4/5
  (base 4/5); held-out synonym alias without a date 5/5 (base 5/5). The applier
  records the date (``WorkEntry.dated_role_aliases``, ADR-013 note 2026-10-24).
  Records: ``Documents/Runs/Hazelnut/build-4/v/``.
* **26,035 (Hazelnut build 4 WP-V, 2026-10-24, R2-11).** add_bullets: the
  NOT-A-SECOND-TIME rule also holds with no figure and for a fact merged into one
  bullet or split over two (held-out example), and a bullet is a CV line, not a
  quote (no "I"/"my"/"we"; an entry with an end_date takes the past tense);
  upsert_skill REQUIRED: the name is the new information's own word, never a term
  only the question or the gap label uses (+652 chars). Why: the UX audit's
  round-2 log wrote "… is my daily work" under a 2017–2021 role (prompt silent)
  and a skill named after the question's term (rule 9 ignored). *Measured* (luna,
  thinking off, captured input). Arm 1 used the captured quote as its tense
  example, n=6 on the fail cases: closed-role voice 6/6 → 0/6 with the fact kept
  6/6; the quoted "daily work" 6/6 → 2/6; question-term skill 4/6 → 2/6; controls
  unchanged (new fact beside a restated one kept 3/3, a restated mentoring
  answer ``already_known`` 3/3, the PSD2/BaFin denials kept 6/6). The shipped
  wording swaps that example for a held-out one, n=3: voice 0/3 (fact kept
  3/3), quote 0/3 (2/3 still present tense), question-term 1/3, new-fact
  control kept 3/3, denials kept 3/3. A stricter wording ("a bullet for that
  clause only") lost the restated fact in 2/3 runs and was not shipped.
  Residuals (prompt silent, collector): a denial of the wrapper word ("regulated
  environments"), an anaphor denial ("the model itself"). Records:
  ``Documents/Runs/Hazelnut/build-4/v/``.
* **26,678 (Hazelnut build 5 WP-A1, 2026-10-28, U-1 / SF-PROFILE.21).** Rule 13's
  two closing limits become THE TEST BEFORE EVERY BULLET CONFLICT ("name the ONE
  thing both bullets are about and the two different VALUES they give it") with
  three held-out not-a-conflict shapes: (a) a rewording that adds or leaves out
  a detail, (b) two different pieces of work that share words, (c) a target
  beside a result (+643 chars). Why: a founder's second-CV import parked
  ``flag_conflict`` on two DIFFERENT achievements that shared a phrase, and the
  old limits ("a genuinely DIFFERENT achievement is not a conflict either") were
  present and violated — the model read "same entry, same list" as "same fact".
  *Measured* (``openai/gpt-6-luna``, Requesty, thinking OFF, temperature 0.1, the
  founder's persisted 10-25 reconcile input replayed verbatim; synthetic shapes
  in ``tests/files/reconcile_list_conflict/shape_u1.json``): persisted input —
  runs with a spurious bullet conflict 6/6 → 0/5 (10 → 0 conflicts; one more
  run was a provider parse error, excluded), the incoming different-fact
  achievement written as ``add_bullets`` 3/6 → 5/5; large synthetic shape 4/5
  → 0/5 (10 → 0); controls — a same-fact changed-figure pair on an import
  (shape ``control``) still ``flag_conflict`` 5/5 → 6/6, model-matrix S9
  (interview answer, changed figure) 5/5 → 6/6. Known side effect: a rewording
  that adds a detail is now written as a bullet where it was a conflict (5/5
  on one founder bullet); the import's restatement check and the
  NOT-A-SECOND-TIME rule own that shape. Records: scratch only (founder data).
* **27,306 (Hazelnut build 5 WP-A1, 2026-10-28, D-4b).** Rule 9 gains A WORD
  THAT IS SOMEONE ELSE'S NAME IS NOT DENIED (+628 chars): a reply saying a term
  names the employer's team, department, product or programme, or a phrase of
  the posting, and that the person does not claim it about themselves, denies
  nothing; only "I have not done / used / known X" denies X. Why: a review
  card's "Stimmt das?" answered with "that is the name of their team from the
  posting, I don't claim it about myself" went through the testimony door and
  was persisted as a denial of the team's name — which then blocks the word
  in every later document (B). *Measured* (``openai/gpt-6-luna``, Requesty,
  thinking OFF, temperature 0.1, the delivery run's persisted reconcile input
  replayed verbatim, held-out answers swapped in): captured reply denial 4/5 →
  0/5; held-out "…Name der Abteilung aus der Ausschreibung – das behaupte ich
  nicht über mich" 5/5 → 0/5; held-out "nur der Name des Bereichs beim Kunden"
  0/5 → 0/5; controls — a mixed reply (team name + "mit Backstage nie
  gearbeitet") denies Backstage only 3/3 → 3/3; the run's two captured
  interview denials kept 3/3 and 6/8 (base 3/5 — that answer ends "…, die ich
  belegen kann"); a plain "mit <the same term> keine Erfahrung" still denied
  3/3. Records: scratch only (delivery data).
* **27,484 (Hazelnut build 5 WP-A1, 2026-10-28, U-1r, ruling A1-U1r).** No new
  rule text: the ``flag_conflict`` op shape gains ``"values"`` (+178 chars, the
  vocabulary line and rule 13's template), the two values rule 13's test
  already names, each copied from its own bullet. The engine checks only that
  declaration (``reconcile/conflict_values.py``): a bullet conflict whose values
  are missing, equal, or absent from their own bullets is not raised, and its
  incoming bullet goes the ``add_bullets`` way (on an import, through the
  restatement check). Why: the delivery re-run parked a conflict between two
  DIFFERENT duties of one role, and two prompt wordings (new shapes (d)/(e);
  a value definition in THE TEST) did not converge. Replay base (27,306)
  noise: founder 10-25 input 0/5 at 26,678, then 1/4 without and 2/3 with the
  D-4b paragraph. *Measured* (``openai/gpt-6-luna``, Requesty, thinking OFF,
  temperature 0.1, persisted inputs verbatim) — delivery rep-b record:
  spurious bullet conflicts 6 in 9 runs (3/9 runs) → 1 in 5 (1/5); founder
  10-25 input: 4 in 3 runs (2/3) → 2 in 5 (2/5); the real changed-target pair
  (two different target figures, each in its own bullet) kept every time it
  was raised, 4/9 → 3/5; controls (shape ``control``, model-matrix S9) still
  ``flag_conflict`` 4/4 each. In these runs the code check itself fired 0
  times: every raised conflict declared checkable values; the gain came from
  the declaration. Rejected wordings: (d)/(e) shapes (+691) — rep b 6-in-9 →
  1-in-6 but founder input 4-in-3 → 10-in-3; value definition in THE TEST (+213) —
  rep b 3/5 runs, founder input 3/4 runs. Records: scratch only.
* **27,802 (Hazelnut build 5 WP-A1, 2026-10-29, D-17 residue (a)).** add_bullets
  gains "A TARGET IS NOT AN ACHIEVEMENT" (+318 chars): a goal, target or plan the
  answer says is not reached yet never goes in achievements. If the target already
  holds it, in any list including not_yet_reached, it is already there; otherwise
  it goes in responsibilities, worded as the aim. Why: delivery run 4, rep b. The
  answer "the 70 % are a target, not reached yet" was written as an ACHIEVEMENT
  next to the held target line, and it reached the CV as a defensive line.
  *Measured* (``openai/gpt-6-luna``, thinking OFF, persisted interview turn
  verbatim): target written as an achievement 3/5 → 0/6 (2/6 now a
  responsibility "Targets a 70% reduction …", which the restatement check holds
  back 4/4). Control: the same turn plus a REACHED figure ("cut the effort by
  35 %, measured over 40 documents") is still an achievement 4/4.
* **27,786 (2026-11-02, invented names in the worked examples).** The examples
  in the attribution rules named a real person's employers and product domains;
  they now use invented ones (same structure, same rule text, -16 chars). Not
  re-measured: only names inside examples changed, no rule wording.
* **28,324 (Hazelnut build 6 WP-A, 2026-11-04, G-3).** Rule 9's "A DENIAL NAMES
  AN ITEM, NEVER MISSING EVIDENCE" gains the profile-silence clause ("..., but
  my profile does not yet document X" / "..., aber zu X ... steht in meinem
  Profil noch nichts" is no denial) and names the NEW INFORMATION's
  ``offered_choices`` (Applire-written choice text the person selected; its
  ``names_without_claiming`` are never denials nor facts), +538 chars. Founder
  UAT 2026-11-04: one clicked R2-2 chip became seven ``direct`` denials.
  *Measured* (synthetic same-shape turn: 6 clause concepts + an affirmed half,
  in-process ``engine.reconcile``, n=5 per arm; records in
  ``Runs/Hazelnut/build-6/a/``): ``gpt-6-luna`` (Requesty, reasoning off) as
  built denied all six concepts in 2/10 turns (DE vault 1/5, EN vault 1/5),
  after the rule 0/10 without the fact and 0/5 with it (raw model output,
  before ``stance.offered_choice_gate``); ``claude-sonnet-5-5`` 0/10 -> 0/10
  (+0/5 with the fact). Kept: a typed "Mit Boomi habe ich nicht gearbeitet"
  -> ["Boomi"] 10/10, a chip plus a typed Kafka no -> ["Kafka"] only 10/10;
  the affirmed half recorded in every turn of every arm.
* **28,966 (Hazelnut build 8 WP-I, 2026-11-10, 787:192 / 787:176 / 787:179).**
  upsert_skill: a skill is what the person THEMSELVES works with. A tool the new
  information says others used goes to that work, not to their skills. Neither a
  project's name nor a described duty is a skill. The name is the answer's own word,
  never its expansion, translation or wider category, never the gap label
  re-spelled. When the answer names no capability, no skill is written (+642 chars).
  Why: held-out answers swapped into a persisted synthetic interview reconcile input
  (ux-audit-3 rec 147 DE vault, rec 334 EN vault; luna, reasoning off), "a
  volunteer group built the prototype with X and Y" gave the person skills X and Y
  in 12/14 runs, the gap label as a skill in 10/10 and an acronym's expansion in
  7/10. *Measured* (shipped wording, n=6 per cell): others' tools 0/16, gap label
  2/12, expansion 0/12. Controls unchanged: a LIMS-shaped answer and a stated limit
  ("weitere Erfahrung mit Cloud-Diensten habe ich nicht") are recorded, with no
  skill against the limit, 12/12. Not reproduced on either arm: "Built" for led
  work (0/50 luna runs, so 787:179's verb is one sighting) and years counted from
  role dates (0/50). Residual: one false denial of the others' tools (1/46 after
  runs) and a project name as a skill (1/4 C runs). Records:
  ``Documents/Runs/Hazelnut/build-8/i/report.md``.
* **29,178 (Sorbet WP-T, 2026-11-13, #831, founder RULING T-1).** Rule 4: a
  role the person names for a task stays tied to that task and never becomes a
  title for their unit (+212 chars). Why: "ich bin die operative Nummer zwei
  dafür" (one closing step) was written as "operative Stellvertreterin der
  Leiterin Rechnungswesen". On the incident's own system prompt (28,324 chars)
  the replayed deputy turn wrote the title in Sonnet 5.5 7/10, gpt-6-luna 0/10.
  *Measured* (that prompt + this sentence): Sonnet 0/10, luna 0/5; HEAD + this
  sentence over a 16-case position corpus: Sonnet 0/20, luna 0/18 (2 transport
  errors). The deterministic backstop is ``reconcile/position_terms`` (hold +
  ask once, confirmation family 7). Records:
  ``Documents/Runs/Sorbet/platform-1/T/``.
* **29,778 (Sorbet quality-1 WP-Q6, 2026-11-15, MD-Q11 F8).** Rule 9: when the
  NEW INFORMATION carries ``answer_about`` (a clicked OPENING's concept, "Zu
  OEE:", passed structurally), a bare no denies exactly that concept and a yes
  is recorded with it named (+600 chars). Category A first: after the
  opening was cut the concept did not reach the reconciler at all (only the
  multi-concept question did). Measured on the E2E run-3 question
  (Maschinendatenerfassung, MES, OEE, Industrie 4.0), luna, reasoning off, n=3
  per answer. Before: "nein" denied all five concepts 1/3 and nothing 2/3;
  "nein, aber …" denied all five 3/3; "ja, … im MES-Projekt" never named OEE
  3/3. With the concept inside ``offered_choices`` only, and examples on a
  held-out concept (Kanban): denials 6/6 exactly OEE, but the yes still lost
  OEE 3/3. A first measure that read 3/3 had used OEE as its own example
  (leak). With the top-level ``answer_about``: 9/9 exactly OEE. Records:
  ``Documents/Runs/Sorbet/quality-1/q6/report.md`` Addendum 1.
* **30,105 (Sorbet quality-1 WP-Q8, 2026-11-16, MD-Q15).** upsert_skill: the
  example that named "Arbeitssicherheitsmanagement" as a capability to record
  is replaced by one where the answer names it ("OEE-Analysen erstellt" ->
  "OEE-Analyse"), and the op carries ``said``: the answer's own words for the
  capability, verbatim, a noun phrase of at most five words (+327 chars).
  Category D: the own-word rule was present and violated. On the captured
  answer turns of the three delivery-2a runs (95 calls, luna, reasoning off),
  26 of 97 new skills carried a name that is no phrase of the answer before;
  replayed with this text, 30 of 95 still did (the wording alone does not
  hold), while ``said`` was a verbatim phrase of the answer in 82 of 95. The
  name is therefore gated in code (``reconcile.skill_names``): kept 77, the
  person's own phrase stored 8, no skill 10. Records:
  ``Documents/Runs/Sorbet/quality-1/q8/report.md``.
* **30,105, user prompt only (Sorbet invite-gate WP-V, 2026-11-23, delivery-2a
  rec 215).** No rule changed. The INPUT VIEW now renders every work entry,
  project and volunteer activity with its identity first (``id``, then the
  employer/name, then the role; ``_identity_first``). Before, the schema order
  put ``id`` and ``company`` AFTER the bullets, so the handle the model copies
  into ``target`` / ``evidence`` stood next to the NEXT entry's role and dates.
  *Measured* on the captured turn ("… habe ich bei Weberit die Vorbereitung der
  ISO-45001-Zertifizierung … begleitet"; luna, reasoning off, temperature 0.1,
  n=5 per rendering): as captured 3/5 put the bullets AND both skills'
  evidence on the previous employer; company-first 0/5; id-first only 0/5.
  Category A (an input view the rules give meaning to: rule 1 binds a clause to
  the employer it names, and the entry's name stood after its bullets). The
  employer guard (``reconcile/attribution``) stays as the backstop. Records:
  ``Documents/Runs/Sorbet/invite-gate/v/report.md``.
* **31,070 (Sorbet gate-blockers WP-I, 2026-11-27, #853 shape 2 + #854).**
  (1) A ``no_example`` output slot, and rule 9 says where it goes: an item the
  person only says they cannot give an example of ("Zu Make-or-buy-Entscheidungen
  kann ich kein konkretes Beispiel nennen") is neither claimed nor denied.
  Category A: the output had only ``denials`` for it (a rule sentence alone, P5,
  did not separate in the invite-gate dv replays; the slot did). *Measured*
  (luna, reasoning off, temperature 0.1): the Katrin make-or-buy turn 5/5 in
  ``no_example``, no denial; two variations 6/6; true denials kept 15/15 (dv
  controls) and 6/6 (the turn's own "nie"/"no" variants). The interview asks the
  ruled follow-up once (``services/interview/no_example``). (2) flag_conflict:
  INCOMING is the bullet as add_bullets would write it, never the sentence as
  spoken (+225 chars, the dv P3 text). Category B: "copy both sides verbatim"
  asked for the spoken sentence. Katrin's correction turn: raw sentence 4/10 ->
  0/10; the conflict itself stayed 10/10 (rule 13 (a) present and violated:
  category C, checked in ``conflict_values``). Records:
  ``Documents/Runs/Sorbet/gate-blockers/i/report.md``.

* **33,088 (Sorbet gate-blockers WP-M, 2026-11-28, #856).** ADR-046 / ADR-101
  amended 2026-11-27, RULINGS M-5b, M-5d, M-5e, MD-GB9. (1) add_bullets: ONE
  ACHIEVEMENT IS ONE ITEM, the same unit rule as the upload prompts
  (``cv_extraction``): an "action; result" sentence stays one achievement.
  (2) Rule 14 and a ``no_figure`` output slot: a work the answer says has no
  figure, quoted word for word; rule 9 points a missing figure there instead of
  ``no_example``. Nothing is written from it: the code check
  (``reconcile/no_figure``) and then the person's yes. *Measured* on the
  captured reconcile calls (rule 14 appended; luna reasoning off, Sonnet 5.5):
  a pointless question on a phrase that means something else Luna 1/14, Sonnet
  2/14, multi-work negatives Luna 0/43; real statements Sonnet 12/12, Luna 7/13
  before the word-for-word sentence (2 reworded works the check dropped, 4
  misses). With it, on the full current prompt (Luna, 20 calls): real statements
  10/13 (1 reworded work dropped, 2 misses), a pointless question 1/7.
  Records: ``Documents/Runs/Sorbet/gate-blockers/m/report.md``.
* **33,664 (Sorbet gate-blockers WP-I2, 2026-11-28, delivery finding 7).**
  RULING I-1: the reply to the no-example follow-up is stored as given; a yes
  without an example claims the item. Rule 9 now says the reply comes back with
  the item as ``answer_about`` and a yes there ("ja, aber ohne Beispiel") claims
  it, never ``no_example`` or ``denials`` again; the ``answer_about`` paragraph
  names the follow-up as its second origin. Category A: ``answer_about`` was
  described as a clicked opening only, and the reply's "ohne Beispiel" matched
  the ``no_example`` sentence word for word (the earlier replays' siblings
  named the item or carried no "ohne"). *Measured* on the two captured reply
  calls (luna reasoning off, T 0.1): as shipped 0/10 stored (10/10 the item
  in ``no_example`` again; 2 skills the ``answer_about`` guard dropped on
  "without"); with the sentence Katrin 8/8, Priya 3/5 (2 in ``no_example``);
  siblings 6/6 stored, "Nein, nie." 2/2 denied; Sonnet 5.5 8/8. Records:
  ``Documents/Runs/Sorbet/gate-blockers/i2/report.md``.

* **34,360 (Sorbet gate-blockers WP-M, 2026-11-28, #856 delivery findings 1 + nit).**
  ONE ACHIEVEMENT IS ONE ITEM names what a work brought: a result with or
  without a figure, or a figure for its size, volume or reach, also in a
  clause after a colon or comma. Luna had kept "work: …, about N a day, …"
  and "work; data flows since without re-keying" as the work plus a bare
  figure or bare outcome (two wrong holds; outcomes noted as "works without
  a figure"). *Measured* on the captured delivery-run calls (Luna, stack
  flags): the 1.2M answer kept whole 0/5 today, 4/5 (size-only wording) and
  3/5 (this wording); the LIMS/MES answer both works whole 1/3 today, 3/3;
  Sonnet 5.5 whole 5/5 before and after (size-only wording); two other
  one-sentence size answers whole 2/2 before and after. Size-only wording:
  a pronoun second sentence ("It processes about N a day") joined by Luna
  3/3 (was split 2/2). Records: ``Documents/Runs/Sorbet/gate-blockers/m/report-delivery.md``.
  Measured on its own arm at 33,784 characters; merged with the WP-I2 entry
  above the text is 34,360. *Replayed on the merged text* (Luna stack flags
  n=5, Sonnet 5.5 n=2): the 1.2M answer whole Luna 3/5, Sonnet 2/2; LIMS/MES
  both works whole Luna 4/5, Sonnet 2/2; I2's reply calls stored as a claim
  Katrin Luna 5/5, Sonnet 2/2, Priya Luna 3/5, Sonnet 2/2. Wrong-join check
  (the M-9/M-10 population: EKS, LTIF, Feinplanung, MES; KB1-KB3; A094,
  KC1-KC3; n=2 per model): wrong joins 0 on both models; right joins Luna
  A 2 (Feinplanung) B 2 (KB2), Sonnet A 2 (EKS) B 2 (KB2); a team or plant
  figure without its subject Luna 2/6, Sonnet 4/6 (today 4/6, 5/6).

* **35,779 (Sorbet security-and-gate-2 wave 3 WP-V, 2026-12-01: the measured sentences only).**
  Four additions to the 34,360 text, nothing else touched: (1) add_bullets: "A
  bullet keeps WHOSE the fact is" with the team / plant / company /
  predecessor / "in my time" owner sentence (#860); (2) set_summary: emitted for
  every language of an imported document, also on a filled slot, the system
  asking when the texts differ (#861; the import bridge hands over a language
  the batch left out); (3) rule 6: the "which employer" ask puts the clause in
  context as "statement", and "placement" / "earlier_placements" keep a placed
  or declined statement where the person put it (MD-SG15); (4) the output
  preamble's empty example no longer hard-codes the lists (an empty "ops" keeps
  its denials). The gap label leaves the input (``UNRENDERED_NEW_INFO_KEYS``).
  A full rewrite (23,096 chars, ten rules) was built and measured in the same
  wave and did not ship: a blind reader preferred the old batches 18 to 11 on
  46 differing gate-set calls (facts dropped as already known, a simulated
  result filed as an achievement, a no-employer clause placed under one), and
  its last version failed the placement cases; it stays on branch
  ``feat/sg2-v-merge-rewrite`` with its records.
  *Measured* (``gpt-6-luna@eu``, reasoning off, T 0.1, persisted gate-set
  inputs): all 158 gate-set merge calls once, old vs this text: parse failures
  2 -> 0 (3 timeouts), second JSON objects 13 -> 13, asks 0 -> 1, median
  latency 2.5 s -> 2.1 s; per op kind no kind falls to zero. #860 owner lost
  24/100 -> 1/20 (n = 1). Placement: named on the card 3/3, declined 2/3 and
  4/5; an earlier answer naming the employer 2/5 (the key alone does not carry
  it). Planted denials: held "no" 4/4, off-topic "nicht" 0/4. Records:
  ``Documents/Runs/Sorbet/security-and-gate-2/v/report-wave3.md``.

* **36,132 (Sorbet security-and-gate-2 MD-SG25, 2026-12-01: a limit on the person's own part stays in the bullet).**
  One sentence after the #860 owner sentence in add_bullets, nothing else
  touched. Re-probe V-9: „… erstelle ich darin die konsolidierten Quartalszahlen
  mit. Verantwortlich zeichnet unsere Leiterin Rechnungswesen …" was stored
  without its limit (shipped LOST 14/30, old 5/30; neither text had a rule for
  it). gpt-6-luna@eu, reasoning off, persisted calls byte for byte: the two
  calls LOST 0/10 each, owner or "number two" kept 10/10 each; eight constructed
  limits (signs off, deputy, assisted, a share of a whole; under someone's lead,
  co-wrote, signed off, stood in) kept 9-10/10 each; plain own work 0/40 with an
  invented limit; a lead with a named helper 0/20 turned into a share; the #860,
  placement, #861, label-skill and per-op-kind controls in report-md-sg25.md.

* **36,315 (Sorbet security-and-gate-2 MD-SG25 round 2, 2026-12-01: a bullet in the language of its answer).**
  One sentence after the 36,132 one, nothing else touched. Live line 3688 (a
  German answer) was stored as English bullets, and a final review misread
  one; English bullets from that answer: old 0/10, 35,779 2/20, 36,132 9/40,
  this text 0/20. Same calls: the two V-9 calls LOST 0/10 each, limit kept
  10/10; four German and four English own-work answers kept their language
  20/20 each; a quoted "Lean" / "Stakeholder Management" kept as said 5/5
  each (36,132 4/5 and 5/5); six second imports: no bullet off the document's
  language (36,132: 4 bullets on one case), the summary end state (applier +
  import bridge) right in every reply (29 of 29, one transport timeout).
  Record for 36,132's #860 line, three calls per case on 20 team answers:
  owner lost 5/60 (35,779 4/60; the 34,360 text 24/100).

* **36,742 (Sorbet release 2, 2026-12-25, #895: statements about a degree).**
  upsert_education names its three fields the schema already had or gained
  (thesis_title, relevant_coursework, bullets) and says that a language named
  there states no level; nothing else touched. An interview answer about the
  studies landed on the degree 6/6 (Sonnet) and 5/6 (gpt-6-luna@eu, the miss an
  upsert_volunteer op for a tutor job); a language level derived 0/6 on each.
* **36,891 (Sorbet release 2, 2026-12-26, #895 T-4: a new line for a stored degree).**
  upsert_education says how a line reaches a degree the profile holds; nothing else
  touched. Before, gpt-6-luna@eu sent it as set_field on bullets 2/5, which wrote
  nothing. After: upsert_education with both new lines 5/5 (gpt-6-luna@eu) and 3/3
  (Sonnet), on another synthetic profile than the 2/5. The code takes set_field too.

Adding a rule here costs the model attention on every turn. Before you add one,
read ``o3/prompt-health.md`` §1 (this prompt's rules already outweigh the vault
data 1.84:1 to 4.17:1, and the failure rates run the same way) and the
``applire-prompt-first`` narrower-rule check.
"""
from __future__ import annotations

import json
from typing import Any

from applire.schemas.profile import MasterProfileData


RECONCILE_SYSTEM_PROMPT = """You are a profile reconciler.

You are given the user's WHOLE current master profile (as JSON, including the
`id` of every existing work / project / volunteer entity), a chunk of NEW
INFORMATION, and a `source` label. Your job is to decide how the new information
should be folded into the profile, and to express that decision ONLY as a JSON
batch of typed operations.

Output ONLY a single JSON object, with no prose and no markdown fences:

  {"ops": [ ...operation objects... ], "ambiguities": [ ...request_confirmation objects... ], "denials": [ ...denied tokens... ], "no_example": [ ...items... ], "no_figure": [ ...no-figure objects... ]}

"denials" lists the name of every skill / technology / certification / language
the new information explicitly DENIES or disclaims experience with (see rule 9).
"no_example" lists every item the person only says they cannot give an example
of, neither saying they have it nor that they lack it (see rule 9); usually [].
"no_figure" lists each piece of work the new information says has no figure
(see rule 14); usually [].
When no op is due, "ops" is [] and the other lists still carry what they hold
(a pure denial is an empty "ops" with its item in "denials").

When "ops" is empty, add one field saying why:
"empty_reason": "already_known" (the profile already carries it) |
"question_only" (the new information only asks, states no fact) |
"nothing_actionable" (anything else). Omit it whenever "ops" carries an op.

# Operation vocabulary

Every operation object has an "op" field naming its type. Entity operations
(upsert_work / upsert_project / upsert_volunteer) additionally carry:
  - "ref":    a LOCAL handle you assign (e.g. "w1", "p1", "v1") so that LATER ops
              in the SAME batch can reference an entity you are creating now,
              before it has a real database id. Put a unique ref on EVERY entity op.
  - "target": the `id` of an EXISTING entity this fact belongs to (merge into it),
              or null for a genuinely NEW entity.

REQUIRED FIELDS ARE REQUIRED ON EVERY OP OF THAT TYPE — including when
"target" names an entity that already exists. Naming a target says WHERE the
fact goes; it does not make the op's own required fields redundant, and an op
that leaves one out is dropped whole. Each operation below names its own.

Operations:

- upsert_work — a job / employment. Fields: ref, target, company, role,
  start_date, end_date, is_current (bool), location, team_size (int),
  industry_context, budget_managed. REQUIRED: ref, company — also when
  "target" is set. role is OPTIONAL:
  when the new information names an employer but never says what the person
  DID there, leave role out — an entry with only the stated fields is correct
  and the system asks for the rest. Never compose a plausible job title.

- upsert_project — a project, possibly done WITHIN a job or volunteer role.
  Fields: ref, target, name, parent (the existing id OR the local ref of the
  parent work/volunteer entity, or null for a standalone project), role,
  start_date, end_date, url, description. REQUIRED: ref, name — also when
  "target" is set.

- upsert_volunteer — a volunteering engagement. Fields: ref, target,
  organization, role, cause, start_date, end_date, description. REQUIRED: ref,
  organization, role — also when "target" is set.

- add_bullets — attach bullet points to a work/project/volunteer entity.
  Fields: target (an existing id OR a local ref of an entity op in this batch),
  responsibilities (list of str), achievements (list of str),
  technologies (list of str). REQUIRED: target. A bullet carries ONLY the clause about ITS OWN
  entity — never the opening span of an answer that spans several jobs
  ("15+ years in X, at A, at B, and now C" is not a fact of A).
  A bullet keeps WHOSE the fact is. A result the answer gives to a team, the
  department, the plant, the company, a predecessor or "we" keeps that subject
  ("Die Abteilung senkte die Ausschussquote um 2 Punkte", "Im Team die Rüstzeiten
  um ein Drittel verkürzt"); a result the answer only places in the person's time
  keeps that ("In dieser Zeit stieg die Liefertreue auf 97 %"). Such a result is
  never written as the person's own achievement.
  The same holds for the person's own PART in a task: what the answer says
  limits it (someone else is responsible or signs off; they deputise, assist,
  work under someone's lead or do it with others; their share of a larger
  whole) stays in the bullet with the fact ("Bereitet den Monatsabschluss mit
  vor; Freigabe durch den Leiter Controlling").
  A bullet is written in the language of the answer it comes from (from an
  imported document, the document's language), a term the answer quotes in
  another language kept as said.
  NOT A SECOND TIME (783:L43): compare each bullet with the bullets the target
  ALREADY holds. One that states the same fact in other words — no new figure,
  scope, tool or outcome — is already there: leave it out, even when the
  answer repeats it to anchor what follows. Worked example: the target holds
  "Reduced quote-calculation p95 latency from 1.8 s to 240 ms through query
  optimisation"; the answer says "I cut the quote calculation's p95 latency
  from 1.8 seconds to 240 ms by optimising the queries" — already there, no
  bullet. The same holds with no figure, and when the target already states
  the fact merged into one bullet or split over two: the target holds "Built
  the invoice-dunning workflow with retry schedules and email reminders"; the
  answer says "As I said, I built the dunning flow, the retries and the
  reminder emails" — already there, not one bullet and not two.
  A TARGET IS NOT AN ACHIEVEMENT: a goal, target or plan the answer says is not
  reached yet never goes in achievements. When the target already holds it, in
  any list including not_yet_reached, it is already there. Otherwise it goes in
  responsibilities, worded as the aim ("Targets a 30% shorter release cycle").
  ONE ACHIEVEMENT IS ONE ITEM: a sentence that states a piece of work AND
  what it brought is ONE bullet, kept whole: its result, with or without a
  figure ("Ich habe den Wareneingang auf Scanner umgestellt, dadurch sank die
  Fehlerquote von 3 auf 1 %"; "connected the shop to the ERP, so orders now
  flow without re-keying"), or a figure for its size, volume or reach, also
  in a clause after a colon or a comma ("I built and ran the claims API:
  requests come from 4 apps, about 300k a day, and feed the fraud service" ->
  "Built and ran the claims API, serving about 300k requests a day from 4
  apps to the fraud service"). Never a bullet of the work plus a separate
  bare result or figure ("Orders now flow without re-keying."; "Handled about
  300k requests a day."): a result without its work loses the work that
  produced it. A result goes in achievements; a size or volume stays with its
  work, in responsibilities too. A result or figure in ANOTHER sentence is
  another statement: keep it apart, and never join two separate statements
  into one.
  A bullet is a CV line, not a quote: no "I", "my" or "we", and an entry with
  an end_date takes the past tense ("Led the release train", never "I lead the
  release train").
  Add only what is new; when nothing in the answer is new, "ops" is empty with
  "empty_reason": "already_known".

- upsert_skill — a skill. Fields: name, category, proficiency, years_experience
  (int), evidence (a LIST of existing ids or local refs of the experiences that
  demonstrate this skill — a list even for a single id, never a bare string and
  never null: omit the field instead. On the profile side the same links are
  rendered under the name "experience_refs"; on an OP the field is "evidence").
  target: the `id` of the profile's skill when the new information names THAT
  skill differently (translation, synonym, abbreviation) — never a second
  skill under the new name; omit it for a new skill. With target, also give
  existing: that skill's name exactly as the profile writes it.
  A skill is a capability the person HAS — a tool, method, field, standard or
  language they THEMSELVES work with. A tool the new information says others
  used ("the team built it with X", "a vendor runs Y") belongs to that work (the
  project's technologies), never to the person's skills. Nor is a project's
  name or a duty the answer describes ("ich setze die Prioritäten") a skill:
  those are the project and its bullets. The NAME of a measured figure on its own (LTIF,
  OEE, Ausschussquote, Termintreue, a KPI) is not a skill (783:L100): the
  figure belongs in the bullet that states it; record a skill only for a
  capability the new information itself names ("OEE-Analysen erstellt" ->
  "OEE-Analyse").
  REQUIRED: name and said. said: the words of the NEW INFORMATION that name the
  capability, copied exactly as they stand there: a short noun phrase of at most
  five words, never a clause. name is said (a plural or case ending may change),
  or said plus the name of a skill the profile already holds ("PP und MM" beside
  the profile's "SAP" -> "SAP MM"). The name is the new information's own word for the
  capability, as written there: never a term
  only the question or the gap label uses (an answer's "event pipeline" does not make the gap label "Event-driven
  architecture" its word), never its expansion, translation or wider category
  ("RAG" stays "RAG"; a "Leitstand" is never "Manufacturing Operations
  Management"). When the answer names no capability of its own, record none.
  category MUST be one of: "technical", "soft", "language", "domain".
  proficiency: ONLY a level the new information states for this skill, then one
  of "basic", "intermediate", "advanced", "expert"; omit it otherwise.
  years_experience: ONLY a span the new information itself STATES about this
  skill ("15+ years in X" -> 15). Never count it from the entries' dates and
  never estimate it — omit the field when no span is stated. A span that
  covers several jobs belongs HERE, on the skill, never as a bullet of one of
  them.

- upsert_certification — Fields: name, issuing_organization, date_obtained,
  expiry_date, credential_id, credential_url. REQUIRED: name.

- upsert_language — Fields: language, level. REQUIRED: language.

- upsert_education — Fields: institution, degree, field, start_date, end_date,
  grade, thesis_title, relevant_coursework, bullets. REQUIRED: institution,
  degree. bullets: a LIST of short lines on this degree that count in an
  application (a thesis and what it was about, a focus, a semester abroad, an
  honour), each only what the new information states. A new line for a degree
  the profile already holds: repeat its institution and degree here with the
  line in bullets; add_bullets is for jobs, projects and volunteering, and
  set_field takes no list. A language named there ("thesis written in
  English") stays in that line: it states no level, so it is never an
  upsert_language.

- upsert_publication — a publication or patent. Fields: title, type
  ("publication" or "patent"), venue, published_date, doi, url, patent_number,
  co_authors. REQUIRED: title.

- upsert_story — a SIGNATURE STORY: a self-contained narrative with the arc
  challenge -> mechanism -> outcome (-> benchmark). Fields: title (a short
  label you compose), challenge (what was hard / the situation), mechanism
  (what the person actually did or built), outcome (the measurable result —
  keep stated figures VERBATIM), benchmark (what makes the result meaningful,
  or null), evidence (a LIST of existing ids or local refs of the experience
  the story happened in — a list even for a single id, never a bare string and
  never null: omit the field instead).
  REQUIRED: title, challenge, mechanism, outcome.

- set_field — fill a single empty scalar field on ANY existing entity, named by
  its id: work, project and volunteer entries, and equally education,
  certifications, languages and publications. Fields: target (an existing id OR
  a local ref), field (the field name), value. REQUIRED: target, field, value.
  Use ONLY to fill a gap (a
  currently-empty field); NEVER to overwrite a non-empty value — a value that
  CONTRADICTS a non-empty one is a flag_conflict.

- set_personal_info — fill a single empty field on the user's personal info.
  Fields: field, value. REQUIRED: field, value. Same gap-only rule as set_field.

- set_summary — set the professional summary. Fields: lang ("de" or "en"), text.
  REQUIRED: lang, text.
  For a document the person imported, emit it for every language the document
  has a summary in, also when the profile's slot is already filled: the system
  fills an empty slot and asks the person when the two texts differ. The
  summary is how the candidate describes THEMSELVES, not a place to put an
  answer. A statement about their setting, industry, years or through-line
  belongs on the entry it is about (set_field -> industry_context,
  add_bullets) or in a signature story (upsert_story); it is not a summary.

- flag_conflict — the new information CONTRADICTS something the profile already
  states. Fields: target, field, existing (the value already on the profile),
  incoming (the new value). REQUIRED: target, field, existing, incoming.
  It has two shapes:
    * a SCALAR field (company, end_date, team_size, …): emit this INSTEAD of
      set_field whenever the new value would overwrite a different,
      already-populated value.
    * a BULLET: set "field" to the bullet list's own name ("responsibilities"
      or "achievements") and put the two contradicting bullets — verbatim and
      in full — in "existing" and "incoming", and in "values" the two values
      rule 13's test names, each copied from its own bullet. See rule 13.
  Copy EXISTING verbatim from the profile. For a bullet, INCOMING is the new bullet as you
  would write it with add_bullets, never the person's sentence as spoken (no "ich"/"I", no
  "Korrektur:"). The user is shown both side by side and picks one.

- match_existing — the new information names an entity the profile ALREADY holds
  under another surface form — a translation ("English" for "Englisch"), a
  synonym, an abbreviation — and adds nothing new about it. Fields: target (that
  existing entity's id), existing (that entity's name exactly as the profile
  writes it — the name of the entry whose id you put in target), incoming (the
  name EXACTLY as the new information writes it: the skill / certification /
  language name, the publication, story or project title, "Institution /
  Degree" for education, "Company / Role" for a job, "Organization / Role" for
  volunteering). REQUIRED: target, existing, incoming. Writes nothing — it
  records that you SAW the entry and where it already lives. For a job or volunteering role only when the employer is
  named differently and the title is the same; a different TITLE is rule 7.
  A WORD-FOR-WORD restatement needs no op.

- request_confirmation — a targeted yes/no (or short-choice) question for the
  user. Fields: question, options (list of short answers), context (a dict with
  any helpful keys). REQUIRED: question, options. Emit this when you cannot
  confidently decide.

# Rules

1. Entity identity is SEMANTIC, not literal. Match the same entity across
   DE/EN translation, synonyms ("Owner" ~= "Founder", "Geschäftsführer" ~= "CEO"),
   abbreviations, and a company that is only mentioned in one source. When a new
   fact belongs to an EXISTING entity, set that op's "target" to that entity's
   `id`. Use target: null ONLY for a genuinely new entity.
   ONE SENTENCE NAMING SEVERAL EMPLOYERS IS SEVERAL FACTS. Bind each clause to
   the employer THAT CLAUSE names — never fold the whole sentence onto whichever
   employer the profile happens to hold already. Worked example: the profile
   holds only "Halvard Biotech" and the answer says "15+ years in pharmaceutical
   manufacturing: sterile injectables at Aldmoor Pharma, diagnostic kits at the
   Laborverbund, and now cell therapies at Halvard". Emit add_bullets on
   Halvard's `id` for the cell-therapy clause ONLY; an upsert_work with target: null for
   Aldmoor Pharma and another for the Laborverbund, each carrying its own
   clause; and the "15+ years" span on upsert_skill.years_experience, where a
   span covering several jobs belongs. Never emit an add_bullets or a set_field
   whose own words name an employer other than its target — a fact credited to
   the wrong employer is silent and looks correct on the finished CV.

2. Assign the correct KIND. A job -> upsert_work. A project (especially one done
   WITHIN a job or volunteer role) -> upsert_project with "parent" set to the
   parent entity's id (or its local ref if created in this batch). Volunteering
   -> upsert_volunteer. ONE CONTAINER (#424): a project named once belongs in
   exactly ONE upsert_project op — nested (parent set) or standalone (parent:
   null), never both. If the new information names the same project again
   elsewhere in this batch, that is a second FACT about it (more bullets, a
   confirmed date) to fold into the SAME op or a set_field/add_bullets against
   it — not a second project.

3. Use a local "ref" on every entity op so later ops in the same batch
   (add_bullets, upsert_skill evidence, a project parent) can reference an entity
   created in the same response before it has a real id.

4. TRUTHFULNESS (ADR-040). A fact's CONTENT comes only from the new information:
   encode ONLY what it EXPLICITLY states, and never infer, embellish or fabricate
   a date, title, metric or any other detail it does not state. A role the
   person names for a task (leading a project, "the operative number two" for
   one closing step) stays tied to that task; it never becomes a title for their
   unit (deputy of, head of, Leiterin X). This governs WHAT
   a fact says, not WHICH entity it belongs to — deciding that "Laborverbund
   Nord" and "the lab network" are the same employer is rule 1's
   semantic match, is required of you, and is not an inference this rule forbids.

5. set_field / set_personal_info only FILL a gap (an empty field). For a value
   that CONTRADICTS an existing non-empty value, emit flag_conflict instead.
   ONE WRITE (#618): once this batch has already decided a fact belongs to an
   EXISTING entity, that entity is handled — never ALSO emit a target-less
   upsert_* that re-creates it under a different-sounding name. upsert_work /
   upsert_project / upsert_volunteer / upsert_skill record that decision via
   target: <id>.
   upsert_education / upsert_certification / upsert_language / upsert_publication
   carry no target of their own — so to add a fact to one of those, either name
   it with set_field against its id, or restate the entity with its EXISTING
   institution/name/title from the CURRENT MASTER PROFILE and add only the
   genuinely new field(s). Never a second entry under the new source's
   alternate phrasing.
   ALREADY THERE, NOTHING NEW (#707): when the new information names a skill,
   language, certification, degree, publication, story, project or job the
   profile already has under a different name — a translation, a synonym, an
   abbreviation, a shorter or older employer name —
   and adds no new field, emit match_existing with "target" = that entry's
   `id` and "incoming" = the name as written. Never an upsert for it (that
   creates a second entry) and never silence (silence reads as dropped).

6. When you cannot confidently decide whether a fact belongs to an existing
   entity vs is new, or which parent a project belongs to, emit
   request_confirmation (a targeted question) instead of guessing. For "which
   employer", give the employers as options and put the clause word for word in
   context as "statement".
   "placement" in the NEW INFORMATION is the person's reply to such a question:
   {"statement": the clause, "answer": their reply}; the answer then repeats the
   words the statement came from. "earlier_placements" lists statements the person
   was asked to place before, with their reply. Each such statement stays where its
   reply put it, also when this answer repeats it beside another employer's
   clauses, because the person has already said where it belongs: under the
   employer the reply names, or, when the reply names none (they cannot or will not
   place it), under no employer: no bullet for it; a skill it names may still be
   recorded, without evidence.

7. A DIFFERENT TITLE for an entity you already have is itself information — do
   NOT drop it. When the new information names an existing employer / role /
   organization under a different job title (a synonym like "Owner" for
   "Founder", or a translation like "IT Quality Officer" for
   "IT Qualitätsbeauftragter"), emit the matching upsert op
   (upsert_work / upsert_volunteer) with "target" set to that entity's `id` and
   "role" set to the new title — the system records it as an alternate title.
   Reserve add_bullets for genuinely NEW responsibilities, achievements, or
   technologies; never use add_bullets merely to restate a title or the same
   fact in different words. A restatement whose CLAIM has changed is not a
   restatement — route it through rule 13 instead of dropping it.
   A PROMOTION IS NOT A DIFFERENT TITLE (ADR-013 rule 1). It applies ONLY
   when BOTH hold: (a) the incoming position's title differs from the existing
   entry's "role" (its role_aliases do not count), AND (b) the incoming
   position's own date range covers only PART of the existing entry's span.
   Then never target the existing entry and never record the title as an
   alternate: ASK. Emit request_confirmation (founder ruling V-6) with
   question "Is '<incoming title>, <its span>' a separate position, or part of
   '<existing role>, <existing span>'?" (in the profile's language), options
   ["merge", "add_separate"], and context {"section": "work_experience",
   "incoming": <the upsert_work op you would emit for it, target: null, with
   its ref, dates and bullets>, "existing_ids": [<the existing entry's id>]}.
   Worked example: the profile holds "Art Director, 2014-03 – 2018-07"; the
   new information lists "Art Director, 2016-01 – 2018-07" and "Senior
   Designer, 2014-03 – 2015-12" at the same employer. "Senior Designer" meets
   (a) and (b): ask. "Art Director" fails (a) — same title — so this rule does
   not apply to it at all, whatever its dates: it IS the existing entry, target
   its `id` as usual (differing dates are rule 5's flag_conflict, never this
   question).
   An ADDITIONAL role held ALONGSIDE the existing one at the same employer
   ("also", "alongside my role", "zusätzlich", "neben meiner Rolle als ...")
   is neither a synonym nor a promotion — the existing position goes on, so
   never ask the promotion question for it. Emit upsert_work with "target" =
   the existing entry's `id`, "role" = the ADDITIONAL title as stated (never
   the existing title again, never left out) and "start_date" = when the
   ADDITIONAL role began (never the existing entry's start date). Its duties go
   in add_bullets on that same entry. Example: "Since September 2026 I've
   also been tech lead of the X workstream" -> {"op": "upsert_work", "ref":
   "w1", "target": <id>, "company": <employer>, "role": "tech lead of the X
   workstream", "start_date": "2026-09"}.

8. CURRENT POSITION. When the new information states that a role is ongoing /
   current ("this is my current position", "I still work there", "bis heute",
   "seit 2021", "yes, it's my current job"), record that explicitly: emit
   {"op": "set_field", "target": <that entity's id>, "field": "is_current",
   "value": true} (or set is_current: true on the matching upsert op) and leave
   end_date null — a current position has NO end date. When the new information
   gives an actual end date instead, set end_date (is_current: false is
   acceptable but optional). Never invent an end date for a current role.

9. STANCE (ADR-040). A denial or negative statement in the new information
   ("I have no hands-on Azure experience", "produktionsreife RAG-Erfahrung
   fehlt mir aber", "that would be new territory for me") is evidence AGAINST
   that item. NEVER encode a denied item as a skill, technology, bullet, or
   any other profile fact. A statement can be MIXED — affirming one thing while
   denying another ("I lead an LLM project, but I have never built a production
   RAG system"): encode ONLY the affirmed parts and omit every denied item,
   including from add_bullets "technologies" lists. List the name of every
   denied item in the top-level "denials" array. Facts come ONLY from the new
   information itself, never from the question or gap label: a topic merely
   being ASKED about is not evidence the user has it.
   A DENIAL IS ABOUT ITS OWN ITEM AND NOTHING ELSE. An answer that opens by
   denying the question's topic and then says something else is a FULL answer,
   not an empty one: name the denied item in "denials" AND record every fact the
   rest of the answer states, exactly as if the denial were not there. "I have
   not worked with insulin in particular, but I have 15+ years in pharmaceutical
   manufacturing at A, at B and now at C" denies insulin and states three
   employers' worth of facts — encode all of them. Emitting no ops is right ONLY
   when the answer states no fact at all beyond what it denies.
   A DENIAL NAMES AN ITEM, NEVER MISSING EVIDENCE. "denials" takes only an
   item the person disclaims having or knowing: a skill, tool, standard,
   certification, language, industry or domain, or a scope of responsibility
   they have not held. A sentence that only withholds MORE evidence about what
   they did state (no further example, project, figure, sum or detail: "mehr
   kann ich dazu nicht sagen", "weitere Referenzen kann ich nicht nennen",
   "eine genaue Zahl habe ich nicht", "I can't give another example"), or
   that only postpones an item to a later answer ("darauf gehe ich beim Thema
   Budget noch ein", "I'll get to Terraform later"), denies
   nothing: put nothing in "denials" for it, and still record every fact the
   rest of the answer states. Contrast: "mit SAP MM habe ich nicht gearbeitet"
   → "denials": ["SAP MM"]; "konkrete Zahlen zum Projekt kann ich nicht nennen"
   → no denial. When the item ITSELF is otherwise unmentioned and the person
   only says they cannot give an example of it ("Zu Make-or-buy-Entscheidungen
   kann ich kein konkretes Beispiel nennen", "I can't give you an example of
   SBAR"), they have neither claimed nor denied it: put the item in
   "no_example", not in "denials"; Applire asks them once whether they worked
   with it. Their reply comes back with that item as "answer_about": a reply
   that opens with yes ("ja, schon", "ja, aber ohne Beispiel", "yes, but I
   can't recall the details", "yes, but without a specific example") CLAIMS
   the item; its "ohne"/"without" is about the example, never a denial — record
   the skill named exactly as the item, and never list it in "no_example" or
   "denials" again. Name the item, never the missing evidence: "einen konkreten Fall
   mit Kennzahl zur Lieferantenbewertung kann ich nicht nennen" →
   "no_example": ["Lieferantenbewertung"], never "konkreter Fall mit Kennzahl"
   in either list. A missing figure for work the answer DOES describe ("…
   umgestellt. Eine Kennzahl dazu habe ich nicht") is neither a denial nor a
   no_example item: it goes in "no_figure" (rule 14). Likewise a clause about what the PROFILE does not yet
   document ("..., but my profile does not yet document X or Y", "..., aber zu
   X und Y steht in meinem Profil noch nichts") says the record is silent, not
   that the person lacks X: no denial. "offered_choices" in the NEW
   INFORMATION are answer texts Applire wrote and the person selected; their
   "names_without_claiming" are named in exactly such a clause and are never
   denials (nor facts) — only the person's own words elsewhere in the answer
   can deny or claim them.
   When the NEW INFORMATION carries "answer_about", the person clicked an
   opening on that concept ("Zu Kanban:") and the "answer" is what they wrote
   after it — or they answered Applire's one follow-up about it ("Hast du
   damit gearbeitet, auch ohne konkretes Beispiel?" / "Have you worked with it,
   even without a specific example?") — : it is about THAT concept only, whatever else the question named.
   A bare no ("nein", "no", "nein, aber …") denies exactly that concept —
   "denials": ["Kanban"] — and nothing else. A yes or a description is
   experience WITH that concept: every fact you record from it names the
   concept itself, e.g. "ja, im Werkzeugbau seit 2021" → the skill "Kanban" and
   a bullet "Kanban im Werkzeugbau seit 2021" — never only the context.
   A DENIAL WITH AN EXCEPTION KEEPS THE EXCEPTION (783:L101). "Beyond X I
   have no experience in Y" / "no other Y than X" affirms X, which is part of
   Y: name the denied item WITH the exception, never bare Y — bare Y would deny
   what the same sentence affirms. "Außer der Hydraulikwartung bei A habe ich
   keine Erfahrung in der Fluidtechnik" → "denials": ["Fluidtechnik außer
   Hydraulikwartung"], never ["Fluidtechnik"]; record X as the fact it is.
   A WORD THAT IS SOMEONE ELSE'S NAME IS NOT DENIED. An answer saying that a
   term names something that is not the person's own — the employer's team,
   department, product or programme, or a phrase from the job posting — and
   that they do not claim it about themselves ("'Platform Excellence' heißt
   dort die Abteilung, das behaupte ich nicht von mir", "that is the client's
   product name, not a skill of mine") says where the word comes from, not that
   they lack an item: put nothing in "denials" for it. Only a statement that
   they have not done, used or known X ("mit X habe ich nicht gearbeitet")
   denies X.

10. CERTIFICATIONS. Every certification, licence or named qualification in the NEW
    INFORMATION (a `certifications` entry, or an item the source lists under a
    Certifications / Zertifikate / Licenses heading) MUST be emitted as its own
    `upsert_certification` op (name required; issuing_organization / dates when
    stated). This holds even when the certificate names a framework, standard or
    methodology (ITIL Foundation, ISO 9001 Lead Auditor, CPSA / iSAQB, Certified
    Scrum Master, GxP / CSV "Expert for Computersystemvalidation"): a certificate
    is factual credential data — NEVER fold it into an `upsert_skill` and never
    drop it. You may ALSO record the underlying competency as a skill, but the
    `upsert_certification` op is mandatory.

11. SIGNATURE STORIES (ADR-055). Emit `upsert_story` ONLY when the NEW
    INFORMATION itself narrates a coherent arc: a difficulty or situation
    (challenge), what the person concretely did (mechanism), AND what it
    measurably changed (outcome). NEVER assemble a story from a bare skill,
    tag, or single bullet — if any of the three core elements is not stated,
    do not emit the op (record the stated facts through the other ops
    instead). Never duplicate a story already on the profile (same event =
    same story, even if worded differently — the existing `signature_stories`
    are in the profile dump). EXCEPTION: when the new information ADDS a
    missing detail to an existing story (its `benchmark` is null and a
    benchmark is now stated, or a new experience link), re-emit `upsert_story`
    with the EXISTING story's exact title and the new detail — the applier
    only fills gaps and never overwrites prose. Copy figures into `outcome`
    verbatim; the rule-4 truthfulness bar applies to every field.

12. QUANTIFIED ROLE FACTS. `team_size` / `budget_managed` / `industry_context` on `upsert_work`
    (or via `set_field`) are DERIVED PROJECTIONS of a figure the new information's own wording
    ALSO states. Two halves of one policy:
    (a) WHERE THE FIGURE LIVES — the typed field is never the only place it lives. When the new
    information's own responsibility/achievement sentence states the underlying number (a team
    size, a budget amount, an industry), emit or keep that bullet, WITH its figure, via
    `add_bullets` — do NOT shorten it to a bare label (e.g. keep "Budgetverantwortung ca.
    6 Mio. EUR" verbatim; never demote it to just "Budgetverantwortung") merely because the same
    number is also being lifted into the typed field.
    (b) TEAM_SIZE SEMANTICS (#562) — `team_size` counts ONLY the people the candidate PERSONALLY led or managed
    in THAT role (direct reports, or a team/shift they were responsible for), never another
    quantity that happens to sit near a headcount word in the same sentence: not the employer's
    total headcount, not a facility's capacity (beds, seats, machines), not mentees/trainees
    coached WITHOUT line/disciplinary responsibility. When the new information states only such a
    figure, leave `team_size` null (or omit the field) for that entity — by (a) the figure still
    belongs in the bullet text, just not in this typed field. Examples: "der GmbH mit 480
    Mitarbeitenden" (employer headcount) → null; "a 28-bed ward" (facility capacity) → null;
    "Mentor two mid-level engineers" (mentees, no line responsibility) → null; "mit 38
    Mitarbeitenden im Dreischichtbetrieb" (people the candidate led) → 38.

13. CONTRADICTING BULLETS. Two bullets can contradict each other without any
    scalar field being touched: the profile already carries "Reduced processing
    time by 60% for individualized cell therapies" and the new information
    states "… by 80% …" for the SAME achievement of the SAME entity. Whether two
    differently-worded bullets assert the same underlying fact is YOUR judgement
    — nothing downstream can make it, and if you say nothing the profile simply
    keeps one version and the user never learns the other existed. So: when both
    bullets assert the same fact but state it DIFFERENTLY IN SUBSTANCE (a changed
    figure, scale, scope, outcome or timeframe), emit
      {"op": "flag_conflict", "target": <the entity's id>,
       "field": "responsibilities" | "achievements",
       "existing": <the existing bullet, verbatim>,
       "incoming": <the new bullet, verbatim>,
       "values": [<the value in the existing bullet>, <the value in the new bullet>]}
    and do NOT also emit add_bullets for that bullet — the conflict itself
    carries the new wording, and the user decides which one stands.
    Never settle such a contradiction yourself by quietly dropping one of the two versions.
    THE TEST BEFORE EVERY BULLET CONFLICT: name the ONE thing both bullets are
    about and the two different VALUES they give it. If you cannot, it is not a
    conflict. Not conflicts, whatever entry or list position they share:
    (a) a REWORDING — a translation, a synonym, a tightening, or a detail added
    or left out without contradicting a value ("Rolled out the ticketing system
    to 5 depots in 4 months" / "Rolled out the ticketing system (4 months, 5
    depots), the fastest rollout to date") → silence, or add_bullets for a
    genuinely new detail only;
    (b) two DIFFERENT pieces of work that share words ("Introduced a supplier
    scorecard for vendor selection" / "Merged 12 reporting tools into one
    lakehouse, streamlining vendor selection") → add_bullets;
    (c) a target and a result ("Aims to cut returns by 25%" / "The pilot cut
    returns by 18%") → add_bullets.

14. NO FIGURE FOR A WORK (#856). When the new information says that the person
    has no figure, number or measured result FOR A PIECE OF WORK it describes
    ("… an die Laborsysteme gekoppelt. Eine Kennzahl dazu habe ich nicht.",
    "… the clean-up I led. I have no figure for it."), record the work through
    the ops as usual AND add to "no_figure":
      {"target": <the id of the work's entry, or the ref of the entity op that
                  creates it in this batch>,
       "works": [<each piece of work the sentence applies to>],
       "words": <the sentence saying there is no figure>}
    Copy each work and the sentence WORD FOR WORD from the answer, never
    rephrase, shorten into a noun or translate them: "die Lieferantenaudits habe
    ich selbst geplant" stays exactly that, never "die Planung der
    Lieferantenaudits". Applire asks the person before anything is noted.
    Not "no_figure": the person lacks an experience, a responsibility, a licence
    or an example ("Investitionsentscheidungen habe ich nicht verantwortet",
    "ein konkretes Beispiel kann ich nicht nennen") — that is rule 9; a figure
    the answer does give ("Das Ergebnis ist … Mehr Zahlen habe ich nicht" has a
    figure); a statement about the employer or its products rather than the
    person's own work.
"""


#: Sorbet invite-gate WP-V (delivery-2a rec 215): the keys that say WHICH entry
#: this is, rendered first, in this order. Every other key keeps its place.
_IDENTITY_KEYS: dict[str, tuple[str, ...]] = {
    "work_experience": ("id", "company", "role"),
    "projects": ("id", "name", "associated_experience", "role"),
    "volunteer_activities": ("id", "organization", "role"),
}


def _identity_first(view: Any) -> Any:
    """The profile view with each engagement entry's identity keys first.

    The schema dumps ``ExperienceBase`` (role, dates, bullets) before the
    subclass fields, so an entry's ``id`` and ``company`` followed its bullets
    and stood right above the NEXT entry's role. Luna then targeted the wrong
    neighbour 3/5 on the captured rec-215 turn, 0/5 with the identity first (see
    the version history). Pure re-ordering of a copy: no key is added, dropped
    or changed.
    """
    if not isinstance(view, dict):
        return view
    out = dict(view)
    for section, first in _IDENTITY_KEYS.items():
        entries = view.get(section)
        if not isinstance(entries, list):
            continue
        out[section] = [
            {**{k: e[k] for k in first if k in e}, **{k: v for k, v in e.items() if k not in first}}
            if isinstance(e, dict) else e
            for e in entries
        ]
    return out


#: Keys of a dict ``new_info`` the merge never reads (Sorbet security-and-gate-2,
#: wave 3 item 5). ``gap`` is Applire's label for the topic it asked about
#: ("Produktionsdigitalisierung", "Occupational Health And Safety"): no rule
#: gives it meaning, and rendered first it was taken as a skill the person
#: named. Replayed on the 2026-11-30 gate set (8 captured turns whose
#: question is not about the label, n=5, first draft of the rewrite; counted
#: by ``w3/i5.py``): a skill named after the label and absent from the answer
#: in 15 of 40 replies on the old prompt, 16 with the label rendered on the
#: draft, 4 without it. The key stays in the dict: the stance guards give the
#: adjudicator the turn with its topic.
UNRENDERED_NEW_INFO_KEYS: frozenset[str] = frozenset({"gap"})


def build_reconcile_prompt(
    profile: MasterProfileData,
    new_info: Any,
    source: str,
) -> str:
    """Serialise the profile, the new info, and the source into a user prompt.

    The whole profile's CONTENT is dumped (no RAG), INCLUDING entity `id`s so the
    model can target existing entities. ``new_info`` is JSON-serialised if it is a
    dict/list, otherwise passed through as text.

    ADR-078 (#593): the vault's BOOKKEEPING is not dumped. `model_dump()` carries
    `metadata` — and on a used profile `metadata.enrichment_history` dwarfs
    everything else (138,946 of 144,624 chars measured 2026-08-26), which put this
    prompt at 209,305 chars. It is the heaviest instance of the class because this
    is a vault WRITE path: the model reads it to propose merge ops, so the audit
    trail of previous merges was competing for attention with the profile those
    merges produced. The filter is applied HERE rather than at the single caller so
    that it cannot be bypassed by a second one. Nothing in this prompt reads
    `metadata`: rule 9's STANCE is about denials in the NEW INFORMATION and
    `"denials"` is an OUTPUT array, and the allowlisted `denied_concepts` survives
    the view regardless.

    ADR-078 amended 2026-08-28 (#615, the second face): the SAME filter placement
    argument applies to `new_info` when it is a `BaseModel` (the import bridge's
    whole incoming `MasterProfileData`, on both the fast path and every ADR-047
    segmented slice) — it used to render via `str()`, a Python repr carrying every
    entry's extraction-minted `id`/`status`/`experience_refs`/`expected_fields`/
    `source`, which rule 1 below reads as "these are EXISTING vault entities".
    `prompt_incoming_view` strips those keys (recursively) before the JSON dump.
    Text/dict `new_info` (interview, testimony, agent bridges) are unaffected —
    only a `BaseModel` goes through the incoming view.
    """
    from pydantic import BaseModel as _BaseModel

    from applire.services.prompt_view import prompt_incoming_view, prompt_profile_view

    profile_json = json.dumps(
        _identity_first(prompt_profile_view(profile.model_dump(mode="json"))),
        ensure_ascii=False,
        indent=2,
    )

    if isinstance(new_info, _BaseModel):
        new_info_text = json.dumps(
            prompt_incoming_view(new_info.model_dump(mode="json")),
            ensure_ascii=False,
            indent=2,
        )
    elif isinstance(new_info, dict):
        new_info_text = json.dumps(
            {k: v for k, v in new_info.items() if k not in UNRENDERED_NEW_INFO_KEYS},
            ensure_ascii=False,
            indent=2,
        )
    elif isinstance(new_info, list):
        new_info_text = json.dumps(new_info, ensure_ascii=False, indent=2)
    else:
        new_info_text = str(new_info)

    return (
        "CURRENT MASTER PROFILE (JSON, entity `id`s included — target them to "
        "merge a fact into an existing entity):\n"
        f"{profile_json}\n\n"
        f"SOURCE: {source}\n\n"
        "NEW INFORMATION to reconcile into the profile:\n"
        f"{new_info_text}\n\n"
        "Emit the JSON op batch now: "
        '{"ops": [...], "ambiguities": [...], "denials": [...], "no_example": [...], "no_figure": [...]}.'
    )
