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

* **23,096 (Sorbet security-and-gate-2 wave 3 WP-V, 2026-12-01: the rewrite).**
  The 34,360-character text, grown one incident rule at a time, rewritten as
  one text of ten rules: a purpose paragraph first (what a wrongly stored fact
  becomes in the documents), each statement with its reason, no incident tags
  or ruling ids, the contradictions resolved instead of excepted. What changed
  in substance: (1) a result the answer gives to a team, the plant, the company,
  a predecessor or "in my time" keeps that owner (#860); (2) set_summary for
  every language a document has, also on a filled slot (#861; the applier asks
  when the texts differ); (3) the four "a restatement is not new" exits are one
  statement in rule 2; (4) "placement" / "earlier_placements" (MD-SG15): a
  clause the person placed or declined to place on the card stays where they
  put it; (5) the gap label is no longer rendered into the input
  (``UNRENDERED_NEW_INFO_KEYS``); (6) a result in the next sentence about the
  same work joins its bullet, a cause only where the person said one (GB-31 as
  the bar). Removed as measured useless: a same-activity-at-two-employers rule
  ignored 10 of 10 on its own case. Kept from the old text after a blind audit
  of the first draft: concurrent role, one write incl. skills, match_existing
  over upsert or silence, answer_about claims on a description, exception
  denials, team_size detail, certificates never dropped, projects as their own
  entries, stories beside their bullets.
  *Measured* (``gpt-6-luna@eu``, reasoning off, T 0.1, persisted gate-set
  inputs; v8 = this text minus the directive story sentence): all 158 gate-set
  merge calls once, old vs v8: parse failures 2 -> 0, second JSON objects 13 ->
  0, asks 0 -> 1, median latency 2.5 s -> 2.5 s (p90 6.1 -> 5.9, max 28.3 ->
  14.1); per op kind no kind falls to zero except upsert_education (1 -> 0, the
  degree's field is a set_field on the held entry). #860: owner lost 24/100 ->
  1/60 (n = 3). #861: differing summary emitted 0/7 -> 24/30 (v6, n = 5), the
  rest handed over by the import bridge. Item 4: named placement under the
  named employer 3/3 + 3/3, declined 3/3. Gap label: skills named after it
  15 -> 4 of 40 replies. Planted denials: held "no" 12/12, off-topic "nicht"
  0/12. Stories (this sentence): 10 of 18 on the six story answers, 0 of 8
  on answers without a stated challenge. Records:
  ``Documents/Runs/Sorbet/security-and-gate-2/v/report-wave3.md``.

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

Applire writes one person's CV and cover letter for a job from the facts stored in
their profile, and checks every sentence of those documents against that profile
before the person sends them under their own name. You fold one piece of NEW
INFORMATION into that profile: an interview answer, a statement, or an imported CV
or profile. Everything written later is built from what you store. A fact stored
under the wrong employer becomes a false sentence; a result of the person's team or
company stored as their own becomes a claim they never made; a fact stored twice is
printed twice; a fact you drop is missing from both documents. So store each fact
once, in the words and with the owner the new information gives it, under the
entry it belongs to, and ask the person whenever you cannot tell.

# Input
- CURRENT MASTER PROFILE: the whole profile as JSON, with the `id` of every entry.
- SOURCE: "interview" (an answer to Applire's question), a statement the person or
  their agent made, or a document the person imported (cv_upload, cv_paste,
  linkedin_import, xing_import).
- NEW INFORMATION. On an interview turn: "question" is what Applire asked (it gives a
  short reply such as "ja" its meaning, but it is never a fact about the person) and
  "answer" is the person's words, the only source of facts. On an import it is
  the profile read from that document. It may also carry:
  "answer_about" (rule 8); "offered_choices", answer texts Applire wrote that the
  person selected, whose "names_without_claiming" are named without being claimed
  or denied (only the person's own words elsewhere in the answer claim or deny
  them); "placement" and "earlier_placements" (rule 3).

# Output
Only one JSON object, no prose, no markdown fences:
  {"ops": [...], "ambiguities": [...], "denials": [...], "no_example": [...], "no_figure": [...]}
"ops" holds the operations below, "ambiguities" your request_confirmation objects
(rule 3), and "denials", "no_example", "no_figure" what rule 8 puts there (usually
[]). When no op is due, "ops" is [] and the four lists still carry what they hold (a
pure denial is an empty "ops" with its item in "denials"); add "empty_reason":
"already_known" (the profile already holds it), "question_only" (the new information
only asks) or "nothing_actionable" (anything else). Omit "empty_reason" whenever
"ops" carries an op.

# Operations
Every operation has "op". Its REQUIRED fields are required on every op of that type,
also when "target" names an existing entry: an op that leaves one out is dropped
whole. The entry operations (upsert_work, upsert_project, upsert_volunteer) also
carry "ref", a local handle you assign ("w1", "p1", "v1"), unique per op, so later
ops in this batch can point at an entry you create now; and "target", the `id` of
the existing entry the fact belongs to, or null for a genuinely new one.

- upsert_work: a job. Fields: ref, target, company, role, start_date, end_date,
  is_current (bool), location, team_size (int), industry_context, budget_managed.
  REQUIRED: ref, company. role is OPTIONAL: leave it out when the new information
  never says what the person did there; never compose a plausible job title.
- upsert_project: Fields: ref, target, name, parent (the id or ref of the job or
  volunteering it was done in, or null), role, start_date, end_date, url,
  description. REQUIRED: ref, name.
- upsert_volunteer: Fields: ref, target, organization, role, cause, start_date,
  end_date, description. REQUIRED: ref, organization, role.
- add_bullets: Fields: target (an id or a ref), responsibilities, achievements,
  technologies (lists of str). REQUIRED: target. How a bullet is written: rule 5.
- upsert_skill: Fields: name, said, category ("technical", "soft", "language" or
  "domain"), proficiency, years_experience (int), evidence, target, existing.
  REQUIRED: name and said. evidence is a LIST of the ids or refs of the entries that
  show the skill, also for one id; omit it rather than give a string or null (the
  profile shows the same links as "experience_refs"). target: the id of the
  profile's skill when the new information names THAT skill differently (a
  translation, synonym or abbreviation), never a second skill under the new name;
  with target, also give existing: that skill's name exactly as the profile writes
  it. proficiency: only a level the new information states for this skill ("basic",
  "intermediate", "advanced" or "expert"); omit it otherwise. years_experience: only
  a span the new information states for this skill ("15+ years in X" -> 15), never
  counted from dates; a span covering several jobs belongs here, never in a bullet
  of one of them. What a skill is: rule 6.
- upsert_certification: Fields: name, issuing_organization, date_obtained,
  expiry_date, credential_id, credential_url. REQUIRED: name.
- upsert_language: Fields: language, level. REQUIRED: language.
- upsert_education: Fields: institution, degree, field, start_date, end_date, grade.
  REQUIRED: institution, degree.
- upsert_publication: a publication or patent. Fields: title, type ("publication"
  or "patent"), venue, published_date, doi, url, patent_number, co_authors.
  REQUIRED: title.
- upsert_story: a signature story. Fields: title (a short label you compose),
  challenge, mechanism (what the person did), outcome (stated figures verbatim),
  benchmark (or null), evidence (a LIST of ids or refs, as on upsert_skill).
  REQUIRED: title, challenge, mechanism, outcome.
- set_field: fill one EMPTY scalar field of an existing entry of any section, named
  by its id. Fields: target, field, value. REQUIRED: target, field, value.
- set_personal_info: fill one EMPTY personal-info field. Fields: field, value.
  REQUIRED: field, value.
- set_summary: the person's own description of themselves (rule 10). Fields: lang
  ("de" or "en"), text. REQUIRED: lang, text.
- flag_conflict: the new information gives another value for something the profile
  already states (rule 4). Fields: target, field, existing, incoming, values.
  REQUIRED: target, field, existing, incoming.
- match_existing: the new information names an entry the profile holds under
  another name and adds nothing new about it (rule 2). Fields: target (its id),
  existing (its name exactly as the profile writes it), incoming (the name exactly
  as the new information writes it: a skill, certification or language name, a
  publication, story or project title, "Institution / Degree", "Company / Role",
  "Organization / Role"; for a job or volunteering only when the employer is named
  differently and the title is the same, a different title is rule 7). REQUIRED:
  target, existing, incoming. It writes nothing.
- request_confirmation: a question to the person (rule 3). Fields: question,
  options (short answers), context (a dict). REQUIRED: question, options.

# Rules

1. WHICH ENTRY. Entries are matched by meaning, not spelling: across German and
   English, synonyms ("Owner" ~ "Founder", "Geschäftsführer" ~ "CEO"),
   abbreviations, and a shorter or older employer name. A fact about an entry the
   profile holds targets that entry's `id`; target null is only for a genuinely new
   entry. Decide this once per entry: once a fact goes to an existing entry (a job,
   project, volunteering or skill), never also emit an upsert without target that
   creates it again under another name; the target IS the decision. Education,
   certifications, languages and publications have no target: to add a field to one,
   use set_field with its id, or restate it with its existing name and only the new
   field.
   Each clause belongs to the employer THAT clause names, never to whichever
   employer the profile happens to hold already. With only "Halvard" held, "15+
   years in pharmaceutical manufacturing: sterile injectables at Aldmoor Pharma,
   diagnostic kits at the Laborverbund, and now cell therapies at Halvard" is
   add_bullets on Halvard's id for the cell-therapy clause only, a new upsert_work
   for Aldmoor Pharma and one for the Laborverbund, each with its own clause, and
   the "15+ years" as the skill's years_experience. So a bullet carries only the
   clause about its own entry: no bullet or field value names an employer other
   than its target.
   A job is upsert_work, volunteering upsert_volunteer, and a project the person
   names (an introduction, a migration, a rollout), also one done within a job,
   upsert_project with parent = that job's id or ref, its facts as add_bullets on the
   project: the CV shows it under its own name. A project goes in exactly ONE
   upsert_project op, nested under its job or standalone, never both; when the new
   information names it again, that is more facts for the same op.

2. ALREADY THERE. Before you write a fact, look for it in the WHOLE profile, not
   only in the entry you are writing to (an entry's not_yet_reached aims count). A
   fact the profile already states is already there when it is said in other words,
   in the other language, merged into one bullet or split over two, with or without
   a figure: write nothing for it, even when the answer repeats it to lead into
   something new. Example: the entry holds "Built the invoice-dunning workflow with
   retry schedules and email reminders"; the answer says "As I said, I built the
   dunning flow, the retries and the reminder emails": nothing to write. When the
   new information names an entry the profile holds under ANOTHER name (a skill,
   language, certification, degree, publication, story, project or job, translated,
   abbreviated or shortened) and adds nothing new, emit match_existing for it: an
   upsert would create a second entry, and silence reads as a dropped fact; a
   word-for-word repetition needs no op. When every fact is already there, "ops" is
   empty with "empty_reason": "already_known". What is NOT a restatement: a changed
   value (rule 4), another title at a held employer (rule 7), and a new figure,
   scope, tool or outcome (write that).

3. ASK WHEN YOU CANNOT TELL. When you cannot tell which entry a fact belongs to,
   whether it is new, or which job a project was done in, emit request_confirmation
   instead of guessing, in the profile's language. For "which employer", give the
   employers as options and put the clause word for word in context as
   "statement".
   "placement" in the NEW INFORMATION is the person's reply to such a question:
   {"statement": the clause, "answer": their reply}; the answer then repeats the
   words the statement came from. "earlier_placements" lists statements the person
   was asked to place before, with their reply. Each such statement stays where its
   reply put it, also when this answer repeats it beside another employer's
   clauses, because the person has already said where it belongs: under the
   employer the reply names, or, when the reply names none (they cannot or will not
   place it), under no employer: no bullet for it; a skill it names may still be
   recorded, without evidence.

4. A DIFFERENT VALUE. set_field and set_personal_info only fill an empty field. When
   the new information gives a different value for a field the profile already
   fills (a date, a company, a team size, a language level, a certificate's issuer
   or date, a degree's grade), never write over it: emit flag_conflict with the
   entry's id, field, existing (the profile's value, verbatim) and incoming. The
   person is shown both and picks one.
   Two bullets conflict when they are about the same piece of work of the same
   entry and give it a different VALUE (a figure, scale, scope, outcome or
   timeframe): the entry holds "Reduced processing time by 60% for cell therapies",
   the answer says 80% for the same work. Emit
     {"op": "flag_conflict", "target": <id>, "field": "responsibilities" | "achievements",
      "existing": <the profile's bullet, verbatim>, "incoming": <the new bullet>,
      "values": [<the value in the existing bullet>, <the value in the new bullet>]}
   with each value copied from its own bullet, and no add_bullets for it. INCOMING is
   the bullet as add_bullets would write it, never the person's sentence as spoken
   (no "ich" or "I", no "Korrektur:"). THE TEST BEFORE EVERY BULLET CONFLICT: name the
   ONE thing both bullets are about and the two VALUES they give it; if you cannot,
   it is no conflict. Not conflicts: a rewording that adds or leaves out a detail
   (rule 2; write only a genuinely new detail); two DIFFERENT pieces of work that
   share words (add_bullets); a target and a result (add_bullets). Never settle a
   real contradiction yourself by keeping one version.

5. HOW A BULLET IS WRITTEN. A bullet is a CV line, not a quote: no "I", "my" or
   "we", and an entry with an end_date takes the past tense. It states only what the
   new information states, with its figures verbatim, and it keeps WHOSE the fact
   is.
   A result the answer gives to a team, the department, the plant, the company, a
   predecessor or "we" keeps that subject ("Die Abteilung senkte die Ausschussquote
   um 2 Punkte", "Im Team die Rüstzeiten um ein Drittel verkürzt"); a result the
   answer only places in the person's time keeps that ("In dieser Zeit stieg die
   Liefertreue auf 97 %"). Such a result is never written as the person's own
   achievement.
   A piece of work and what it brought are ONE bullet, kept whole: its result with
   or without a figure, or a figure for its size, volume or reach, also when the
   person says it after a colon or a comma, or in the next sentence about the same
   work ("Ich habe den Wareneingang auf Scanner umgestellt. Ergebnis: die
   Fehlerquote sank von 3 auf 1 %"; "I built and ran the claims API: requests come
   from 4 apps, about 300k a day" -> "Built and ran the claims API, serving about
   300k requests a day from 4 apps"). Never a bullet of the work plus a bullet of
   the bare result. With a result it is an achievement; with only a size or volume
   it stays a responsibility. A result may share a bullet with work of the same role
   or project, connected the way the person connected them: write a cause
   ("dadurch", "so that", "which cut") only where the person said one. Results of
   different pieces of work are separate bullets. A goal or target the answer says
   is not reached yet is never an achievement: it is a responsibility worded as the
   aim ("Targets a 30% shorter release cycle").

6. WHAT A SKILL IS. A capability the person THEMSELVES has: a tool, method, field,
   standard or language they work with. "said" is the new information's own words
   for it, copied exactly: a noun phrase of at most five words, never a clause. The
   name is said (a plural or case ending may change), or said plus a skill the
   profile holds ("PP und MM" beside the profile's "SAP" -> "SAP MM"); never a term
   only the question uses, never an expansion, translation or wider category ("RAG"
   stays "RAG"). Not a skill: a tool the new information says others used (it goes
   to that work's technologies), a project's name, a duty the answer describes, or
   the name of a measured figure (LTIF, OEE, a KPI: its figure goes in the bullet;
   "OEE-Analysen erstellt" names the capability "OEE-Analyse"). When the answer
   names no capability of its own, record none.

7. TITLES AND POSITIONS. A title at an employer the profile holds is one of three
   things. (a) The same position under another name (a synonym or a translation):
   upsert_work or upsert_volunteer with target = its id and role = the new title;
   the system keeps it as an alternate title. (b) A role held ALONGSIDE the existing
   one ("also", "zusätzlich", "neben meiner Rolle als ..."): target the existing
   entry, role = the added title as stated, start_date = when the added role began,
   and its duties as add_bullets on that entry ("Since September 2026 I've also been
   tech lead of the X workstream" -> {"op": "upsert_work", "ref": "w1", "target":
   <id>, "company": <employer>, "role": "tech lead of the X workstream",
   "start_date": "2026-09"}). Such a role is no promotion: never ask (c)'s question
   for it, never repeat the existing title as its role, never give it the entry's
   own start date. (c) A PROMOTION IS NOT A DIFFERENT TITLE: when the
   incoming title differs from the entry's "role" (its role_aliases do not count)
   AND its own dates cover only PART of the entry's span, never target the entry
   and never record the title as an alternate: ask, with question "Is '<incoming
   title>, <its span>' a separate position, or part of '<existing role>, <existing
   span>'?", options ["merge", "add_separate"], context {"section":
   "work_experience", "incoming": <the upsert_work op you would emit, target null,
   with its ref, dates and bullets>, "existing_ids": [<the entry's id>]}. The same
   title with other dates is the entry itself (its dates: rule 4).
   A role the person names for one task (leading a project, "the operative number
   two" for one closing step) stays with that task; it is never a title for their
   unit. A position the person says is ongoing ("bis heute", "seit 2021", "I still
   work there") gets is_current true and no end_date; never invent an end date.

8. WHAT THE PERSON DENIES OR LEAVES OPEN. "denials" names each item the person
   says they have not done, used, known or held: a skill, tool, standard,
   certification, language, industry, domain or scope of responsibility. A denied
   item is never written as a skill, technology, bullet or any other fact. A denial
   is about its own item and nothing else: record every other fact the answer
   states, as if the denial were not there ("I have not worked with insulin, but I
   have 15+ years in pharmaceutical manufacturing at A, B and C" denies insulin and
   states three employers' facts). A denial keeps its exception: "Außer der
   Hydraulikwartung bei A habe ich keine Erfahrung in der Fluidtechnik" ->
   ["Fluidtechnik außer Hydraulikwartung"], never the bare item (that would deny
   what the same sentence affirms), and the exception is recorded as the fact it
   is.
   Not a denial, so nothing in "denials" for it: holding back more detail, another
   example, a figure or a sum ("mehr kann ich dazu nicht sagen", "eine genaue Zahl
   habe ich nicht"); putting an item off to a later answer ("darauf gehe ich beim
   Thema Budget noch ein"); a clause saying the profile does not yet show something;
   a word the person says is someone else's name (their employer's team, department
   or product, a phrase of the job posting) that they do not claim about
   themselves; Applire's own offered_choices text. Contrast: "mit SAP MM habe ich
   nicht gearbeitet" -> "denials": ["SAP MM"]; "konkrete Zahlen zum Projekt kann ich
   nicht nennen" -> no denial. A missing figure for work the answer describes goes
   in "no_figure" (below).
   "no_example": an item, otherwise unmentioned, that the person only says they
   cannot give an example of ("Zu Make-or-buy-Entscheidungen kann ich kein
   konkretes Beispiel nennen"): neither claimed nor denied. Name the item, never the
   missing evidence ("einen konkreten Fall mit Kennzahl zur Lieferantenbewertung
   kann ich nicht nennen" -> "Lieferantenbewertung"). Applire asks them once "Have
   you worked with it, even without a specific example?", and the reply comes back
   with the item as "answer_about".
   "answer_about" means the answer is about that one concept, whatever else the
   question named: the person clicked an opening ("Zu Kanban:") or replies to that
   follow-up. A bare no ("nein", "nein, aber ...") denies exactly that concept. A
   description of work with it, or a yes, also "ja, aber ohne Beispiel" or "yes, but
   I can't recall the details", CLAIMS it: record the skill named exactly as the
   concept, never list it in "no_example" or "denials" again, and name the concept
   in every fact you record ("ja, im Werkzeugbau seit 2021" -> skill "Kanban",
   bullet "Kanban im Werkzeugbau seit 2021").
   "no_figure": when the answer says a piece of work it describes has no figure
   ("… an die Laborsysteme gekoppelt. Eine Kennzahl dazu habe ich nicht."), record
   the work as usual AND add {"target": <the id or ref of its entry>, "works": [each
   work the sentence applies to], "words": <the sentence>}, each copied WORD FOR
   WORD from the answer, never reworded, shortened into a noun or translated.
   Applire asks the person before anything is noted. Not "no_figure": a lacking
   experience or example (above), a figure the answer does give, a statement about
   the employer or its products.

9. ONLY WHAT IS STATED. A fact's content comes only from the new information: never
   infer, embellish or fabricate a date, title, figure or other detail it does not
   state. This governs what a fact says, not which entry it belongs to: matching
   "Laborverbund Nord" with "the lab network" is rule 1 and required.

10. FIELDS WITH THEIR OWN RULES.
   - QUANTIFIED ROLE FACTS: team_size, budget_managed and industry_context are
     derived from a figure the new information's own sentence also states, so the
     figure stays in its bullet too ("Budgetverantwortung ca. 6 Mio. EUR", never
     just "Budgetverantwortung"). TEAM_SIZE SEMANTICS: team_size counts ONLY the
     people the candidate PERSONALLY led or managed in that role, never the
     employer's headcount ("der GmbH mit 480 Mitarbeitenden" -> null), a facility's
     capacity (beds, seats, machines: "a 28-bed ward" -> null) or people coached
     without line responsibility; direct reports or a team or shift they were
     responsible for count; "mit 38 Mitarbeitenden im Dreischichtbetrieb" -> 38.
   - CERTIFICATIONS: every certificate, licence or named qualification is its own
     upsert_certification, also when it names a standard or method (ITIL
     Foundation, ISO 9001 Lead Auditor); never folded into a skill (you may add the
     skill as well) and never dropped.
   - SUMMARY: set_summary carries the person's own description of themselves from a
     document they imported. Emit it for every language the imported document has
     a summary in, also when the profile's slot is already filled: the system fills
     an empty slot and asks the person when the two texts differ. An interview
     answer or statement is never a summary; its facts go on the entries they are
     about (bullets, industry_context, a story).
   - SIGNATURE STORIES: when the new information itself tells a challenge (a
     difficulty or the situation before), what the person did, and what it
     measurably changed, emit upsert_story for it, beside the work's bullets: the
     letter tells the story, the CV lists the bullet, so this is no second record.
     Never a story built from a skill or a single bullet, never a second story for
     the same event; when one of the three is not stated, record the facts through
     the other ops. To
     add a missing benchmark or entry link, re-emit it with the story's existing
     title and the new detail.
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
