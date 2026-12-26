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

"""The vault as a MODEL sees it — content, not bookkeeping (ADR-078, #593).

``MasterProfile.profile_json`` carries two different kinds of thing under one
key. Most of it is the candidate's **content**: work history, education,
skills, publications, signature stories — the material a document is written
from. A smaller part is the vault's **bookkeeping**:
``metadata.enrichment_history`` (the durable audit trail of every write),
``metadata.pending_conflicts`` / ``pending_confirmations`` (reconciler parks
awaiting a user choice), the completeness score, the creation stamps, and the
``_meta`` sidecar of candidate-marked N/A suppressions (#505). The bookkeeping
exists so the *system* can explain itself to the candidate. Nothing ever
decided that a model should see it — it rode along because the whole JSON was
serialised at the seam.

Measured on the dev profile 2026-08-26, after E055 gave every profile section a
structured editor writing a full old/new receipt per save: 138,946 of 144,624
chars were ``metadata.enrichment_history`` (91 records) against 5,391 chars of
actual content, and one CV generation logged nine calls at the LLM debug log's
200,000-char field cap. See ADR-078 for the full measurement table.

**This filter is not the sibling one.** ``reconcile.stance.exclude_unconfirmed``
(ADR-061 clause 3) removes unconfirmed *content* and is applied to the LLM
**and** to every deterministic pass, because an unconfirmed entry may back
neither. This one removes *bookkeeping* and is applied to **prompts only** —
the deterministic passes legitimately read ``metadata`` (the Keyword Ledger
builds its affirmation corpus from the enrichment trail,
``keyword_ledger._strip_denial_text``; the STATED LIMITS block is rendered from
``denied_concepts``). Applying either at the other's seam is a defect; both are
named at their call sites for that reason.

ADR-062 clause 1 classification: this computes a **fact** — which keys are
bookkeeping is settled by the data structure alone, with no prose read.
"""

from __future__ import annotations

from typing import Any

#: Keys under ``metadata`` a prompt MAY carry (ADR-078 clause 2 — an allowlist,
#: because the failure this exists to prevent is a *new* key silently riding in,
#: and only an allowlist fails in the safe direction).
#:
#: ADR-078 clause 3: a key may be added here ONLY with the prompt that reads it
#: named below. The classification is invisible in a diff and obvious here.
#:
#: * ``denied_concepts`` — the candidate's persisted denials (ADR-059). Read by
#:   ``prompts/review_cv_tailoring`` (check 6's grounding boundary: "text inside
#:   STATED LIMITS or any denial record NEVER grounds anything") and carried as
#:   the profile-side counterpart of the STATED LIMITS block both writers get.
PROMPT_FACING_METADATA_KEYS: frozenset[str] = frozenset({"denied_concepts"})

#: Keys under ``metadata`` that are bookkeeping and never reach a model.
#: Kept explicit rather than derived so that clause 6's totality test can prove
#: EVERY field of :class:`applire.schemas.profile.ProfileMetadata` has been
#: classified — a field added later belongs in one set or the other, and the
#: suite fails until somebody decides which.
PROMPT_EXCLUDED_METADATA_KEYS: frozenset[str] = frozenset(
    {
        "enrichment_history",
        "pending_conflicts",
        "pending_confirmations",
        # G-5: the answered CV-contradicts-a-denial questions' keys (bookkeeping).
        "denial_scope_answered",
        "completeness_score",
        "created_at",
        "created_via",
        "last_updated",
        "application_count",
        # G-5 (ADR-059 amended 2026-10-24): denials the candidate took back.
        # History for the profile view only; a prompt reading them would treat
        # a withdrawn limit as a live one.
        "withdrawn_denials",
        # Hazelnut build 5 (U-9, ADR-046 am.): kept-separate entry pairs and the
        # model's same-position verdicts — read by the health hub only.
        "separate_entry_pairs",
        "entry_identity_verdicts",
        # RULING B-1 — the goal/task-wording verdicts and the candidate's
        # answers; read by the health hub only. The stance a writer needs
        # reaches it as the entry's own ``not_yet_reached`` list.
        "aspiration_verdicts",
        "aspiration_answers",
        # ADR-111 — which education texts were read for a language hint and which
        # languages were asked about: bookkeeping.
        "language_hints_read",
        "language_hints_asked",
        # #856 — the no-figure records reach the writers through their own block
        # (``vault_evidence.render_no_figure_block``) and the placement judge
        # through ``figure_placement``, never through the dumped profile; the
        # answered-question keys are bookkeeping.
        "unquantified_works",
        "no_figure_answered",
        # GB-22 — the denial-check questions' answered keys and their history
        # records (the quote and the removed technologies restate the denied
        # item); read by the profile card's restore only, never by a prompt.
        "denial_check_answered",
        "denial_checks",
        # MD-SG15 — the person's replies to the merge's "which employer?" ask;
        # the merge reads them as its own ``earlier_placements`` input key
        # (``reconcile.placement``), never through the dumped profile.
        "placement_answers",
    }
)

#: Top-level keys dropped wholesale. ``_meta`` (#505) is the candidate's own
#: completeness-gap suppressions (``na_fields``) — bookkeeping by its own
#: docstring, never content, and ``extra="allow"`` means it can grow keys we
#: have never seen. Its readers (``services/profile/completeness``,
#: ``services/profile/health``) take it off the RAW JSON and are unaffected.
PROMPT_EXCLUDED_TOP_LEVEL_KEYS: frozenset[str] = frozenset(
    # ADR-110, the marker of ``names.for_document``'s view; ADR-112, the certificates to print
    {"_meta", "wordings_for_document", "certificates_for_document"}
)

#: `personal_info` keys no prompt view carries (#781, ruling F-2): the photo's
#: framing geometry. `PersonalInfo` omits it from a dump while unset, so only a
#: candidate who framed their photo ever had it to strip.
PROMPT_EXCLUDED_PERSONAL_INFO_KEYS: frozenset[str] = frozenset({"photo_crop"})


#: Keys stripped from EVERY level of an INCOMING (not-yet-vault) document view
#: (#615, ADR-078 amended 2026-08-28, second face). These are extraction-minted
#: identity/bookkeeping — a fresh ``id``, a merge ``status``, an ``experience_refs``/
#: ``evidence_refs`` back-link, an ``expected_fields`` completeness hint, a
#: ``source`` label — that mean something to the VAULT (rule 1 of
#: ``RECONCILE_SYSTEM_PROMPT``: "an id means an EXISTING entity") but nothing to
#: the document the incoming data came FROM. Rendering them alongside declared
#: CV content made the model read the incoming profile's own entries as
#: already-existing vault entities: no upsert, or gap-fill ops against the
#: incoming's own phantom ids that ``apply_ops`` cannot resolve (real-provider
#: replay, ``scratchpad/w1/replay_evidence.md``: 10/11 lossy with these keys
#: present, 0/5 with them stripped).
INCOMING_STRIPPED_KEYS: frozenset[str] = frozenset(
    {"id", "status", "experience_refs", "evidence_refs", "expected_fields", "source"}
)


def _is_empty_incoming_value(value: Any) -> bool:
    # Deliberately NOT `{}` — see `prompt_incoming_view`'s docstring: the
    # validated replay recipe this pins against keeps a bare empty dict (e.g.
    # `role_fact_projections: {}` on every incoming WorkEntry).
    return value is None or value == [] or value == ""


#: Provenance labels of a skill duration that NO source text states (ADR-061
#: clause 7). Computed from role dates or estimated by a model.
DERIVED_SPAN_SOURCES: frozenset[str] = frozenset({"computed", "llm_estimated"})


def _strip_incoming(value: Any) -> Any:
    if isinstance(value, dict):
        # #747 (ADR-061 cl. 7 / ADR-078 amended 2026-10-07): a DERIVED span
        # leaves the incoming view together with its label. The label alone was
        # stripped before (it is bookkeeping), which rendered skill
        # enrichment's computed ``years_experience: 8`` as a number the new
        # document STATES — the reconciler's own rule then carried it into
        # ``upsert_skill`` and the applier stamped it ``transcribed``. Replay
        # of the captured call (2026-09-19, n=5 per rendering): 5/5 laundered
        # as rendered, 0/5 with the derived span stripped.
        derived = value.get("source") in DERIVED_SPAN_SOURCES
        return {
            k: _strip_incoming(v)
            for k, v in value.items()
            if k not in INCOMING_STRIPPED_KEYS
            and not _is_empty_incoming_value(v)
            and not (derived and k == "years_experience")
        }
    if isinstance(value, list):
        return [_strip_incoming(v) for v in value]
    return value


def prompt_incoming_view(dump: Any) -> Any:
    """The incoming DOCUMENT's content, not the extraction's bookkeeping.

    #615, ADR-078 amended 2026-08-28 (the second face — ``prompt_profile_view``
    above is the first, for the CURRENT profile block of the same prompt).
    ``build_reconcile_prompt`` (``prompts/reconcile.py``) renders a
    ``pydantic.BaseModel`` ``new_info`` (a whole incoming ``MasterProfileData``,
    on both the fast import path and every ADR-047 segmented slice) through
    this function before ``json.dumps``-ing it into the NEW INFORMATION block.

    Composition: :func:`prompt_profile_view` first (drops ``_meta`` and every
    ``metadata`` key outside the prompt-facing allowlist — a no-op for a fresh
    extraction, which carries neither, but keeps this function correct for any
    future caller that hands it an already-persisted profile), THEN a
    recursive removal of :data:`INCOMING_STRIPPED_KEYS` plus empty values
    (``None``, ``[]``, ``""`` — see ``_is_empty_incoming_value`` for why a bare
    ``{}`` is deliberately excluded from that set) at every level.

    A dict/list/str ``new_info`` (the testimony/interview/agent bridges' free-
    text or ``{"answer": ...}`` shapes) never reaches this function —
    ``build_reconcile_prompt`` calls it ONLY for a ``BaseModel``.

    Byte-identity pin: ``tests/unit/test_615_...`` regenerates this recipe
    independently against the captured incoming extraction that produced the
    #615 loss and asserts equality — this is not a description, it is the
    exact rendering that measured 0/5 lossy real-provider replays.
    """
    return _strip_incoming(prompt_profile_view(dump))


#: The entity lists ``exclude_unconfirmed`` reduces to claimable entries — after it,
#: every entry left in them carries ``status: "confirmed"`` by construction.
CONFIRMED_ONLY_SECTIONS: tuple[str, ...] = ("skills", "languages", "certifications")


def _drop_confirmed_status(view: dict[str, Any]) -> dict[str, Any]:
    """A-10 (Hazelnut b3 fix round, ADR-078 amended 2026-10-23 cl. 4): drop a
    ``status`` that reads ``"confirmed"`` from the entries of
    :data:`CONFIRMED_ONLY_SECTIONS`. Any other status value is kept."""
    out = dict(view)
    for section in CONFIRMED_ONLY_SECTIONS:
        entries = out.get(section)
        if not isinstance(entries, list):
            continue
        out[section] = [
            {k: v for k, v in e.items() if not (k == "status" and v == "confirmed")}
            if isinstance(e, dict) else e
            for e in entries
        ]
    return out


def drop_skill_confirmations(profile_json: Any) -> Any:
    """A COPY of ``profile_json`` whose skills carry no ``confirmations`` (Sorbet
    WP-Q10). The prompt view and the coverage corpus both read it, so the posting
    label recorded with a confirmation never grounds a term or reaches a prompt."""
    if not isinstance(profile_json, dict):
        return profile_json
    skills = profile_json.get("skills")
    if not isinstance(skills, list) or not any(
        isinstance(e, dict) and "confirmations" in e for e in skills
    ):
        return profile_json
    return {**profile_json, "skills": [
        {k: v for k, v in e.items() if k != "confirmations"} if isinstance(e, dict) else e
        for e in skills
    ]}


def drop_confirmations_everywhere(value: Any) -> Any:
    """A COPY of *value* with every ``confirmations`` key removed at any depth
    (Sorbet WP-Q10). For the coverage corpus, which keeps the enrichment trail:
    a write's receipt restates the confirmed skill — posting label included —
    so dropping the key from ``skills`` alone leaves the label in the trail."""
    if isinstance(value, dict):
        return {k: drop_confirmations_everywhere(v) for k, v in value.items() if k != "confirmations"}
    if isinstance(value, list):
        return [drop_confirmations_everywhere(v) for v in value]
    return value


def prompt_profile_view(
    profile_json: Any,
    *,
    keep: frozenset[str] = PROMPT_FACING_METADATA_KEYS,
    derived_spans: str = "keep",
    entry_status: str = "keep",
    aims: str = "keep",
) -> Any:
    """Return a filtered COPY of ``profile_json`` for model consumption.

    ADR-078 clause 1: the single place that decides what bookkeeping a prompt
    may carry (ADR-066 — one logical operation, one implementation). The
    candidate's persisted profile is never touched.

    ``keep`` is the narrowing hook of clause 4: a chain that needs a STRICTER
    view declares it as an argument at its call site rather than growing a
    second implementation. ``prompts/gap_analysis`` passes ``frozenset()`` —
    it excludes ``metadata`` entirely, denials included, because a denial's own
    text token-matches *for* the skill it denies and would read as evidence of
    it (the F4 fix).

    ``derived_spans`` (#747, ADR-078 amended 2026-10-07, rulings T-1/T-1b) is
    a second clause-4 narrowing: ``"keep"`` (default) leaves skill durations
    as stored; ``"hedge"`` — the cover letter's renderings — replaces a
    ``computed`` span by ``years_experience_derived`` (``at_least`` = the
    floor of the evidenced span, ``below`` = its ceiling, and the only
    wording the letter may use for it), and drops an ``llm_estimated`` span
    (no dated evidence: the Oracle could never check it). A ``transcribed``
    span is the candidate's own number and is unchanged. ``"drop"`` (R-3,
    2026-11-04) removes a derived span outright: the letter's renderings, whose
    only duration channel is the TOOL DURATIONS fact (``letter_v2``).

    ``entry_status`` (A-10, ADR-078 amended 2026-10-23) is a third clause-4
    narrowing: ``"keep"`` (default) leaves every entry's ``status``;
    ``"drop_confirmed"`` — the letter review loop's ``grounding_source``, built
    over ``exclude_unconfirmed`` so every skill/language/certification left IS
    confirmed — drops the value that then says nothing. Rendered 52 times, the
    reviewer read it as candidate material ("the candidate source lists
    Kubernetes as a confirmed skill") and the corrector wrote it into the letter
    ("Kubernetes is also a confirmed skill."): 5/5 replays as captured, 0/5 with
    the status stripped, with no prompt rule added (adv log recs 160→161,
    luna, thinking off, 2026-10-23).

    ``aims`` (ADV-2, Hazelnut build 5) is a fourth clause-4 narrowing for the
    DOCUMENT prompts: ``"label"`` renders an entry's ``not_yet_reached`` under
    :data:`NOT_YET_REACHED_PROMPT_KEY`, a key that states what the list is. The
    writer's system rule names the field, but the reviewer and every corrector
    round (tailoring refinement, terminal, attribution/truth, language,
    segmented, letter refinement/terminal) re-read only this view — and on the
    founder's 10-27 input the terminal corrector rewrote an aim into a present
    claim in 2 of 10 delivered documents. One label here reaches every round
    that re-reads the source; no corrector prompt carries a copy. The data
    fact (the candidate's own answer) is stated, never a text heuristic
    (ADR-062 cl. 1). Reconcile/gap prompts keep the plain key.

    Tolerant of ``None`` and malformed shapes at every level: a prompt-input
    filter must never become a new way for generation to fail, so anything it
    cannot recognise as a profile is returned unchanged.
    """
    if not isinstance(profile_json, dict):
        return profile_json

    view = {
        k: v
        for k, v in profile_json.items()
        if k not in PROMPT_EXCLUDED_TOP_LEVEL_KEYS
    }

    metadata = view.get("metadata")
    if "metadata" in view:
        if isinstance(metadata, dict):
            kept = {k: v for k, v in metadata.items() if k in keep}
            if kept.get("denied_concepts"):
                # Delivery run 3 (daniel5): a denial the same profile contradicts (the
                # item is a skill or a technology of a position) is not
                # acted on by any model; the positive entry stays usable.
                from applire.services.denial_contradiction import writer_denials

                kept["denied_concepts"] = writer_denials(profile_json)
                if not kept["denied_concepts"]:
                    del kept["denied_concepts"]
            if kept:
                view["metadata"] = kept
            else:
                # Clause 2: remove the key rather than leave an empty object —
                # an empty `metadata: {}` is noise in the prompt and reads as
                # "the candidate has no history", which is a different claim.
                del view["metadata"]
        else:
            # Not a dict → nothing allowlistable can be extracted, and the
            # value is bookkeeping-shaped by position. Drop it.
            del view["metadata"]

    # #781 (ruling F-2) — the photo's framing geometry is presentation the
    # photo endpoints own, not testimony; no model reads it. Copied, never
    # mutated: the caller's profile dict stays untouched.
    personal_info = view.get("personal_info")
    if isinstance(personal_info, dict) and PROMPT_EXCLUDED_PERSONAL_INFO_KEYS & personal_info.keys():
        view["personal_info"] = {
            k: v for k, v in personal_info.items() if k not in PROMPT_EXCLUDED_PERSONAL_INFO_KEYS
        }

    # Sorbet WP-Q10 — a skill's ``confirmations`` (who confirmed a posting term,
    # when, for which posting) is bookkeeping no model reads; the posting label
    # in it is the EMPLOYER's name, never a fact about the person.
    view = drop_skill_confirmations(view)

    # D-B3V7 (rulings 787:L3 + V-4) — the notice period. Absent from the view
    # while nothing is recorded (no `"availability": null` in every prompt), and
    # only its CONTENT when set: the text and when it was recorded. Its source
    # and the reminder-dismissal date are bookkeeping no model reads.
    if "availability" in view:
        availability = view.get("availability")
        text = availability.get("text") if isinstance(availability, dict) else None
        if isinstance(text, str) and text.strip():
            view["availability"] = {
                "text": text,
                "recorded_at": availability.get("recorded_at"),
            }
        else:
            del view["availability"]

    # MD-Q5 — a role's ``leadership_kind`` (the person's answered kind) is a fact
    # every prompt may read; its ``leadership_kind_record`` (the option key, the
    # answer, when, which door) is bookkeeping no model reads. Copied, never mutated.
    # Q3-4 — ``replaced_bullets`` (the "Ersetzt" records: the old wording of a
    # bullet an answer replaced) is history, never evidence; no model reads it.
    # Q8-6 — ``size_corrections`` likewise; and while one still names a bullet
    # of the role, no prompt view carries the role's ``team_size`` (the person
    # corrected it, the bullet still says the old number: the two numbers must
    # never appear together in a document).
    _bookkeeping = ("leadership_kind_record", "replaced_bullets", "size_corrections")
    work = view.get("work_experience")
    if isinstance(work, list) and any(
        isinstance(e, dict) and any(k in e for k in _bookkeeping) for e in work
    ):
        from applire.services.profile.size_correction import size_line_withheld

        view["work_experience"] = [
            {k: v for k, v in e.items()
             if k not in _bookkeeping and not (k == "team_size" and size_line_withheld(e))}
            if isinstance(e, dict) else e
            for e in work
        ]

    if derived_spans == "hedge":
        view = _hedge_derived_spans(view)
    elif derived_spans == "drop":
        view = _drop_derived_spans(view)
    if entry_status == "drop_confirmed":
        view = _drop_confirmed_status(view)
    if aims == "label":
        source = profile_json if isinstance(profile_json, dict) else (
            profile_json.model_dump(mode="json") if hasattr(profile_json, "model_dump") else {}
        )
        view = _label_aim_only_skills(view, aim_only_skill_names(source))
        view = _label_not_yet_reached(view)
        view = _label_reached_lines(view, source)
    return view


#: ADV-2: the key a document prompt carries ``not_yet_reached`` under — the
#: field's own name first (the v2 writer rules name it), then what it is.
NOT_YET_REACHED_PROMPT_KEY = (
    "not_yet_reached (the candidate's own answer: not reached yet; write each in natural CV "
    "wording as ongoing work or a mandate, e.g. 'driving …', 'mandate to …', 'target: …'; "
    "never as achieved, and never say that it is an aim)"
)


#: D-3b (Hazelnut build 5): the key a document prompt carries the task lines the
#: candidate ANSWERED "reached" under (the aspiration answer, a data fact).
REACHED_PROMPT_KEY = (
    "reached (the candidate's own answer: this task line is done; write it as done, "
    "in the past tense; where an achievement states its result, write that result once "
    "instead of the task)"
)

#: D-12: skills only a ``not_yet_reached`` line backs — never a skills-list entry.
NOT_YET_REACHED_SKILLS_KEY = (
    "skills_only_in_not_yet_reached (backed only by a not_yet_reached line: never list "
    "them as skills; they may be named only as the aim that line states)"
)


def _label_reached_lines(view: dict[str, Any], source: dict[str, Any]) -> dict[str, Any]:
    """Move each responsibility the candidate answered "achieved" (the aspiration
    answer joined to its verdict text, by key) under :data:`REACHED_PROMPT_KEY`."""
    meta = source.get("metadata") if isinstance(source, dict) else None
    if not isinstance(meta, dict):
        return view
    texts = {
        v.get("key"): (v.get("entry_id"), v.get("text"))
        for v in meta.get("aspiration_verdicts") or [] if isinstance(v, dict)
    }
    reached: dict[str, set[str]] = {}
    for a in meta.get("aspiration_answers") or []:
        if isinstance(a, dict) and a.get("answer") == "achieved" and a.get("key") in texts:
            eid, text = texts[a["key"]]
            if eid and isinstance(text, str):
                reached.setdefault(str(eid), set()).add(text)
    if not reached:
        return view
    out = dict(view)
    for section in ("work_experience", "projects"):
        entries = out.get(section)
        if not isinstance(entries, list):
            continue
        moved_entries = []
        for entry in entries:
            done = reached.get(str(entry.get("id"))) if isinstance(entry, dict) else None
            resp = entry.get("responsibilities") if done else None
            if done and isinstance(resp, list) and any(r in done for r in resp):
                entry = dict(entry)
                entry["responsibilities"] = [r for r in resp if r not in done]
                entry[REACHED_PROMPT_KEY] = [r for r in resp if r in done]
            moved_entries.append(entry)
        out[section] = moved_entries
    return out


def aim_and_other_lines(profile: dict[str, Any]) -> tuple[list[str], list[str]]:
    """D-12: the profile's ``not_yet_reached`` lines, and every OTHER narrative line
    (responsibilities, achievements, a description that is more than the entry's
    own aims, signature stories)."""
    nyr: list[str] = []
    other: list[str] = []
    for section in ("work_experience", "projects"):
        for e in profile.get(section) or []:
            if not isinstance(e, dict):
                continue
            aims = [x for x in e.get("not_yet_reached") or [] if isinstance(x, str)]
            nyr.extend(aims)
            for key in ("responsibilities", "achievements"):
                other.extend(x for x in e.get(key) or [] if isinstance(x, str) and x not in aims)
            d = e.get("description")
            rest = d if isinstance(d, str) else ""
            for x in aims:  # a description composed of the entry's own aims is an aim
                rest = rest.replace(x, " ")
            if rest.strip().strip(" .;,"):
                other.append(d)
    for st in profile.get("signature_stories") or []:
        if isinstance(st, dict):
            other.extend(str(v) for v in st.values() if isinstance(v, str))
    return nyr, other


def aim_only_skill_names(profile: dict[str, Any]) -> set[str]:
    """D-12: skill names whose every content token a ``not_yet_reached`` line carries
    while no other narrative line of the profile carries them all (token presence,
    ADR-062 cl. 1). A skill no line carries at all is not aim-only (unknown)."""
    from applire.services.ats_audit import skill_tokens

    nyr, other = aim_and_other_lines(profile)
    if not nyr:
        return set()
    nyr_t = [skill_tokens(x) for x in nyr]
    other_t = [skill_tokens(x) for x in other]
    out: set[str] = set()
    for s in profile.get("skills") or []:
        name = s.get("name") if isinstance(s, dict) else s
        toks = skill_tokens(name) if isinstance(name, str) else frozenset()
        if toks and any(toks <= t for t in nyr_t) and not any(toks <= t for t in other_t):
            out.add(name)
    return out


def _label_aim_only_skills(view: dict[str, Any], names: set[str]) -> dict[str, Any]:
    if not names:
        return view
    out = dict(view)
    skills = out.get("skills") or []
    out["skills"] = [s for s in skills if (s.get("name") if isinstance(s, dict) else s) not in names]
    out[NOT_YET_REACHED_SKILLS_KEY] = sorted(names)
    return out


def _label_not_yet_reached(view: dict[str, Any]) -> dict[str, Any]:
    """Rename a non-empty ``not_yet_reached`` on work and project entries (a copy)."""
    out = dict(view)
    for section in ("work_experience", "projects"):
        entries = out.get(section)
        if not isinstance(entries, list):
            continue
        relabelled = []
        for entry in entries:
            if isinstance(entry, dict) and "not_yet_reached" in entry:
                entry = {
                    (NOT_YET_REACHED_PROMPT_KEY if k == "not_yet_reached" else k): v
                    for k, v in entry.items()
                    if not (k == "not_yet_reached" and not v)
                }
            relabelled.append(entry)
        out[section] = relabelled
    return out


def _hedge_derived_spans(view: dict[str, Any]) -> dict[str, Any]:
    """Render derived skill spans the way a letter may state them (ruling T-1).

    The span is recomputed from the profile's own dated roles by
    ``skill_enrichment.evidenced_span_years`` — the instrument the Oracle's
    duration check reads — so every hedge offered here is one the Oracle
    accepts. Never rounds up: 7.6 years is "über 7" / "knapp 8".
    """
    skills = view.get("skills")
    if not isinstance(skills, list):
        return view
    try:
        from applire.schemas.profile import MasterProfileData
        from applire.services.skill_enrichment import (
            evidenced_span_years, governing_starts, withholds,
        )

        model = MasterProfileData.model_validate(view)
        # Sorbet Q1 (a): the person's own start governs here too (ADR-066 — the
        # stored value, the Oracle's check and this view obey one rule).
        starts = governing_starts(model, [
            str(s.get("name")) for s in skills if isinstance(s, dict) and s.get("name")
        ])
    except Exception:  # noqa: BLE001 — a view must never fail generation
        model = None
        starts = {}
    out: list[Any] = []
    for skill in skills:
        if (
            not isinstance(skill, dict)
            or skill.get("source") not in DERIVED_SPAN_SOURCES
            or skill.get("years_experience") is None
        ):
            out.append(skill)
            continue
        rendered = {k: v for k, v in skill.items() if k != "years_experience"}
        span = None
        if skill.get("source") == "computed" and model is not None and skill.get("name"):
            start = starts.get(str(skill["name"]).casefold())
            if withholds(start):
                out.append(rendered)
                continue
            span = evidenced_span_years(model, str(skill["name"]), bound="floor", start=start)
        if span is not None:
            years, _orgs = span
            hedge = span_hedges(years)
            if hedge is None:
                # Under a year: no count a letter could state honestly.
                out.append(rendered)
                continue
            derived: dict[str, Any] = {"at_least": hedge["at_least"]}
            if hedge["below"]:
                derived["below"] = hedge["below"]
            derived["say"] = (
                "derived from role dates, not stated by the candidate — only "
                "hedged and never rounded up: "
                + " / ".join(f'"{h}"' for h in hedge["de"] + hedge["en"])
                + '; never a flat "seit N Jahren" / "for N years"'
            )
            rendered["years_experience_derived"] = derived
        out.append(rendered)
    return {**view, "skills": out}


def span_hedges(years: float) -> dict[str, Any] | None:
    """The wordings a letter may use for a span DERIVED from role dates (ruling T-1).

    ``{"at_least": N, "below": N+1 | None, "de": [...], "en": [...]}`` — never
    rounded up: 7.6 years is "über 7" / "knapp 8", never "8". ``None`` under one
    year (no count a letter could state honestly). One wording for the hedge view
    and the letter's TOOL DURATIONS fact (R-3, ``letter_v2``), so the two cannot
    disagree with each other or with the Oracle's duration check (ADR-066)."""
    at_least = int(years)
    if at_least < 1:
        return None
    # "knapp N+1" only when the span is within half a year of N+1 — the same
    # N-0.5 floor the Oracle applies to "knapp/fast" (ADR-052 amended
    # 2026-10-07); 7.1 years is "über 7", never "knapp 8".
    below = at_least + 1 if years - at_least >= 0.5 else None
    over_de = "über ein Jahr" if at_least == 1 else f"über {at_least} Jahre"
    over_en = "over one year" if at_least == 1 else f"over {at_least} years"
    return {
        "at_least": at_least,
        "below": below,
        "de": [over_de] + ([f"knapp {below} Jahre"] if below else []),
        "en": [over_en] + ([f"almost {below} years"] if below else []),
    }


def _drop_derived_spans(view: dict[str, Any]) -> dict[str, Any]:
    """``derived_spans="drop"`` (R-3, Hazelnut collectors 2026-11-04): a skill's
    DERIVED span (``computed`` / ``llm_estimated``) leaves the view entirely. The
    letter states a duration only from its TOOL DURATIONS fact
    (``letter_v2.tool_duration_facts``), which also knows whether the CV shows the
    tool under the positions the span is counted from; a second channel offering
    the same span without that condition is what put "over 7 years of MuleSoft" into
    the 11-04 letter. A ``transcribed`` span is the candidate's own number: kept."""
    skills = view.get("skills")
    if not isinstance(skills, list):
        return view
    out: list[Any] = []
    for skill in skills:
        if isinstance(skill, dict) and skill.get("source") in DERIVED_SPAN_SOURCES:
            out.append({k: v for k, v in skill.items() if k != "years_experience"})
        else:
            out.append(skill)
    return {**view, "skills": out}


# ── 786:190 (Hazelnut build 8, WP-W): the candidate's OWN duration statements ──
#
# The span fact the CV (and, through main, the letter's 784:128) reads for a
# career- or summary-level duration. A figure the candidate states in their own
# text is the only duration a document may state for a career or a domain
# ("9 Jahre Controlling-Erfahrung", "8 years of experience"): which roles count
# toward a domain is a judgement (``audit._tenure_ceiling_flag``), so no code
# computes one. One corpus with the Oracle: the vault index's evidence units —
# the candidate's own text; ledger evidence, gap reasons and every block the
# system writes are no unit and never a source (ADR-061/048 amended).

def own_duration_statements(profile_json: Any) -> list[dict[str, Any]]:
    """Every duration the candidate's own profile text states, largest first:
    ``{"years", "raw", "path", "sentence"}`` — ``raw`` is the verbatim duration
    ("8 years", "neun Jahren"), ``sentence`` the candidate's sentence carrying it
    (≤ 240 chars). ADR-062 cl. 1: a FACT (the Oracle's own tenure extraction over
    the Oracle's own evidence units). Fail-open: ``[]``."""
    import re

    sentence_end = re.compile(r"(?<=[.!?;])\s+")
    if not isinstance(profile_json, dict):
        return []
    try:
        from applire.services.oracle.matchers.figures import extract_tenure_claims
        from applire.services.oracle.matchers.vault import build_vault_index

        idx = build_vault_index(profile_json)
    except Exception:  # noqa: BLE001 — a prompt input must never fail generation
        return []
    out: list[dict[str, Any]] = []
    seen: set[tuple[float, str]] = set()
    for unit in idx.units:
        if unit.path.startswith(("personal_info", "skills")) or unit.path.endswith((".role", ".org")):
            continue
        for tenure in extract_tenure_claims(unit.text):
            if tenure.years < 1:
                continue
            raw = tenure.raw.strip()
            sentence = next(
                (s for s in sentence_end.split(unit.text) if raw in s),
                unit.text,
            ).strip()
            key = (float(tenure.years), sentence.casefold())
            if key in seen:
                continue
            seen.add(key)
            out.append({
                "years": float(tenure.years), "raw": raw, "path": unit.path,
                "sentence": sentence[:240],
            })
    out.sort(key=lambda d: -d["years"])
    return out


def own_career_ceiling(profile_json: dict[str, Any] | None) -> float | None:
    """The candidate's own career figure in years, or ``None`` (RULING W-2, founder,
    Hazelnut build 8 — 786:190 / 786:226): the largest duration the candidate states
    in their own professional summary ("Backend engineer with 8 years of experience").

    ONE producer for the CV and the letter, so the two never disagree: a tool's
    computed span AT OR ABOVE this figure gets no duration (the tool is still named),
    every computed span below it keeps its R-3 hedge. No own career figure means no
    ceiling and no cut. Only the summary counts — a role line's "seit zwei Jahren
    fachliche Führung" is a figure about that role, never the career. A FACT
    (ADR-062 cl. 1): a figure lookup, fail-open ``None``.

    The summary exists per language (``professional_summary.de`` / ``.en``). Within
    one language the career is the LARGEST figure ("7 years of acute care, including
    4 in intensive care"); when the two languages state different figures the
    SMALLER one is the ceiling (W-2c, build 8 adversarial pass ADV-2), so a document
    in either language never shows a span above the figure it prints itself.
    """
    try:
        per_language: dict[str, float] = {}
        for o in own_duration_statements(profile_json or {}):
            path = str(o.get("path", ""))
            if path.startswith("professional_summary"):
                per_language[path] = max(per_language.get(path, 0.0), float(o["years"]))
    except Exception:  # noqa: BLE001 — fail-open: no ceiling is the pre-W-2 behaviour
        return None
    return min(per_language.values()) if per_language else None


def span_above_career(years: float, ceiling: float | None) -> bool:
    """RULING W-2: True when a tool's computed span lies AT OR ABOVE the candidate's
    own career figure (:func:`own_career_ceiling`) — that tool gets no duration in the
    CV or the letter. ``ceiling=None`` (no own career figure) never cuts. One
    comparison for both documents (ADR-066).

    At, not only above (W-2c, ADV-2): the hedge of a span of exactly 8.0 years is
    "über 8 Jahre" (:func:`span_hedges`), which reads as more than the candidate's
    own "8 years" just as 8.6 does."""
    return ceiling is not None and float(years) >= float(ceiling)
