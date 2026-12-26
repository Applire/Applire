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

"""Shared render-time Jinja filters for the CV and cover-letter templates (#307).

**Build every environment with :func:`build_template_env`.** The tree had SEVEN
independent Jinja environments when this module was written — ``cv.py``,
``cover_letter.py``, ``thumbnails.py``, and four test harnesses (the section editor
and the ``tests/ats`` roundtrip borrow ``cv.py``'s) — each constructed by hand with
the same two arguments. Adding the first shared filter broke all four test harnesses
at once, precisely the render-site drift ``CLAUDE.md`` warns about, and patching each
site would have left the eighth to be discovered the same way. A single factory means
there is one way to get an environment and it is always correctly configured.
"""
import re
import unicodedata

from jinja2 import Environment, FileSystemLoader, pass_context
from markupsafe import Markup

from applire.utils.budget_unit import budget_needs_unit

__all__ = [
    "month_year",
    "budget_display",
    "role_facts",
    "period",
    "education_title",
    "register_filters",
    "build_template_env",
    "bind_units",
]

# "2017-04", "2017-04-01", "2017/04" — the shapes the extractor and the reconciler
# actually produce. Anything else is passed through untouched (see month_year).
_ISO_MONTH_RE = re.compile(r"^\s*(\d{4})[-/](\d{1,2})(?:[-/]\d{1,2})?\s*$")
_YEAR_ONLY_RE = re.compile(r"^\s*(\d{4})\s*$")


def month_year(value: object) -> str:
    """Render a stored partial date in MM/YYYY, the DACH CV convention (#307).

    Charter run #7 shipped ``2017-04 – heute`` in a German CV's date column; the
    blind HR screener flagged it unprompted as "unüblich in einer DACH-Bewerbung".
    The stored value is unchanged — this is presentation only.

    MM/YYYY is used for **every** output language, not only German. It is the DACH
    standard, it is unremarkable on an English CV, and it needs no localised month
    names — which would otherwise add a per-language table (and a new way for a
    language to be half-supported) to fix a formatting bug.

    Never raises and never drops information: a value that is not a recognised
    partial date is returned as-is, because the alternative is a blank date column
    on a real candidate's CV.

    >>> month_year("2017-04")
    '04/2017'
    >>> month_year("2022-01-01")
    '01/2022'
    >>> month_year("2016")
    '2016'
    >>> month_year(None)
    ''
    """
    if value is None:
        return ""
    text = str(value)

    match = _ISO_MONTH_RE.match(text)
    if match:
        year, month = match.group(1), int(match.group(2))
        # A 13th month means the value is not what we think it is — pass it through
        # rather than rendering "13/2017" with false confidence.
        if 1 <= month <= 12:
            return f"{month:02d}/{year}"
        return text.strip()

    if _YEAR_ONLY_RE.match(text):
        # A year alone is already conventional on both a CV and a certificate.
        return text.strip()

    return text.strip()


def budget_display(value: object, lang: str = "de") -> str:
    """Render a stored ``budget_managed`` value as document furniture — or
    render NOTHING when it states no unit (#382, PO decision 2026-08-08).

    ``GET /api/cv/{id}/html`` shipped ``Budget: 6000000`` as document furniture
    two lines above the writer's own prose quoting the SAME figure formatted
    ("ca. 6 Mio. € pro Jahr"). The vault value is a bare digit string with no
    unit — the reconciler's own ``str(int)``/``str(float)`` coercion (see
    ``test_reconcile_apply.py``'s "Field-type coercion" section), and the shape
    actually seen in practice.

    The first fix (2026-07-30, finding 1) grouped it — ``6.000.000`` — which
    made the number legible without making it *meaningful*: six million of what?
    **Option A supersedes it.** A budget wording that carries no unit is omitted
    from the delivered document entirely, because the three alternatives were
    each rejected on the record:

    * rendering the bare magnitude — ambiguous, and furniture reads as
      authoritative structured data rather than as prose a reader discounts;
    * grouping it — the same ambiguity, better dressed;
    * supplying a unit — fabrication. ``"6000000"`` never said €.

    The empty string is what makes the omission clean at the call site: every
    template guards the *rendered* value, so the label, the value and the
    surrounding separator disappear together instead of leaving ``Budget: ``.

    **The value is not deleted, and this filter is not the only guard.** The
    vault keeps it (it is real testimony) and ``services.cv._apply_role_facts``
    already drops it before it reaches a freshly tailored CV. This filter is the
    fail-safe for the case that pass cannot cover: a CV persisted BEFORE this
    change, re-rendered straight from stored ``tailored_data``. The figure
    re-enters the line the moment a unit is confirmed — the Health hub and the
    master profile page both ask for one (``utils.budget_unit``).

    Wording the candidate wrote is otherwise passed through untouched, in any
    language: reformatting prose is not this filter's job — the same reasoning
    :func:`month_year` gives for not localising month names. ``lang`` is
    therefore unused today and kept in the signature deliberately, as the one
    place a future per-language budget convention would attach; every template
    already threads it in.

    >>> budget_display("ca. 6 Mio. EUR", "de")
    'ca. 6 Mio. EUR'
    >>> budget_display("6000000", "de")
    ''
    >>> budget_display("6.000.000", "en")
    ''
    >>> budget_display(None)
    ''
    """
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    if budget_needs_unit(text):
        return ""
    return text


#: Founder ruling P-1 (Hazelnut build 5): the team size is shown as a count of
#: people, without a label.
#: Ruling P-2 (founder, Hazelnut build 8; amends build-5 P-1 in part): the team
#: size is a phrase that says what it counts — the people the candidate led in
#: THAT role (``prompts/cv_extraction.py`` TEAM_SIZE SEMANTICS) — never a bare
#: "2 Personen", which read as a contradiction next to a bullet's "about 15
#: internal IT specialists" (RU-5). Tense-neutral, no colon label. (singular, plural)
# Ruling Q-2 (Sorbet quality-1), MD-Q5: the line names the KIND of leadership the
# person ANSWERED to the kind question (``TailoredWorkEntry.leadership_kind``,
# carried from the vault's stored ``WorkEntry.leadership_kind`` by
# ``services.cv._apply_role_facts``); none stored → the neutral
# count, which claims no leadership at all. "Führungsverantwortung für N
# Personen" is retired: it printed leadership for "fachliche Anleitung von zwei
# Werkstudierenden". (one, many) per language and kind.
_TEAM_PHRASES = {
    "de": {
        "disciplinary": ("Disziplinarische Führung von {n} Mitarbeitenden",
                         "Disziplinarische Führung von {n} Mitarbeitenden"),
        "functional": ("Fachliche Anleitung von {n} Person", "Fachliche Anleitung von {n} Personen"),
        None: ("{n} Person im Verantwortungsbereich", "{n} Personen im Verantwortungsbereich"),
    },
    "en": {
        "disciplinary": ("Line management of {n} employee", "Line management of {n} employees"),
        "functional": ("Functional guidance of {n} person", "Functional guidance of {n} people"),
        None: ("{n} person in area of responsibility", "{n} people in area of responsibility"),
    },
}


def _attr(entry: object, name: str):
    if isinstance(entry, dict):
        return entry.get(name)
    return getattr(entry, name, None)


def role_facts(entry: object, lang: str = "de") -> str:
    """THE per-role fact line under a job entry, for every CV template AND the
    .docx export (founder ruling P-1, Hazelnut build 5).

    A blind panel (4 of 6 reviewers) read the old ``Teamgröße: 12 · Budget: … ·
    Branche: …`` line as "template-generated". The ruling:

    * the industry is never rendered — not alone, not in the line;
    * the line exists only when it holds a figure — a team size and/or a budget —
      and it carries no colon labels. Ruling P-2 (build 8) phrases the team size
      so it says what it counts; ruling Q-2 (Sorbet) makes it name the KIND the
      person answered to the kind question (``leadership_kind``, MD-Q5), or only the count:
      ``Fachliche Anleitung von 3 Personen`` / ``Disziplinarische Führung von 38
      Mitarbeitenden`` / ``12 Personen im Verantwortungsbereich · Budget ca. 2
      Mio. EUR``; the word "Budget" names the figure (ruling R2-14);
    * no number → no line (``""``), so the caller's ``{% if %}`` drops the whole
      element.

    A team size of 0 ("no direct reports") is not rendered: "0 Personen" is
    exactly the furniture the panel objected to, and it holds no claim a reader
    could use. The budget goes through :func:`budget_display` first, so a
    unit-less figure (#382) stays omitted.

    >>> role_facts({"team_size": 12, "budget_managed": "ca. 2 Mio. EUR", "industry_context": "Logistik"}, "de")
    '12 Personen im Verantwortungsbereich · Budget ca. 2 Mio. EUR'
    >>> role_facts({"industry_context": "Logistik"}, "de")
    ''
    >>> role_facts({"team_size": 1}, "en")
    '1 person in area of responsibility'
    >>> role_facts({"team_size": 3, "leadership_kind": "functional"}, "de")
    'Fachliche Anleitung von 3 Personen'
    >>> role_facts({"team_size": 38, "leadership_kind": "disciplinary"}, "en")
    'Line management of 38 employees'
    """
    parts: list[str] = []
    team = _attr(entry, "team_size")
    if isinstance(team, bool):
        team = None
    if isinstance(team, (int, float)) and team > 0:
        kind = _attr(entry, "leadership_kind")
        phrases = _TEAM_PHRASES.get(lang, _TEAM_PHRASES["en"])
        one, many = phrases.get(kind if kind in phrases else None)
        n = int(team) if float(team).is_integer() else team
        parts.append((one if n == 1 else many).format(n=n))
    budget = budget_display(_attr(entry, "budget_managed"), lang).strip()
    if budget:
        # Ruling R2-14 (2026-12-26): "ca. 6 Mio. €" alone does not say what it is (a blind
        # panel read it as revenue). One word, the same in both languages, no colon (P-1).
        parts.append(budget if "budget" in budget.casefold() else f"Budget {budget}")
    return " · ".join(parts)


def period(entry: object, present: str, kind: str = "work") -> dict:
    """THE date range of a CV entry (work, education), for every CV template
    AND the .docx export — a date FACT (ADR-062 clause 1), so one rule, one
    producer (D-14, Hazelnut build 5).

    Delivery run 3 shipped "03/2005 – Present" for a role that had ENDED: the
    extraction dropped the end date (``end_date None``) but kept
    ``is_current False``, and every renderer read a missing end date as
    "still there". The rule now reads ``is_current``:

    * an end date renders as itself;
    * no end date and ``is_current`` True -> "– heute"/"– Present";
    * no end date and ``is_current`` None (unstated: a legacy work record) ->
      "– heute"/"– Present", the long-standing reading, kept;
    * no end date and ``is_current`` False -> the start date ALONE, no dash and
      no "Present": the role ended and the end is unknown, so nothing is said
      about it;
    * no start date -> never "Present" (there is no range to continue).
    * ``kind="education"``: an education entry has no ``is_current`` field, and
      a lone date there is a completion year ("Ausbildung Industriemechaniker,
      2004"), so no end date renders the date ALONE — never "– heute" (round 4:
      Sonnet stored the year as ``start_date``; the panel read "2004 – heute").
      Only an explicit ``is_current`` True continues the range (MD7-13: an
      open study then shows its start alone until an end date is stated).

    Returns ``{"start", "end", "dash"}`` so each template keeps its own
    separator markup (``&nbsp;–&nbsp;``, ``<br/>– ``) and only the decision is
    shared; ``dash`` is True exactly when both ends render.

    >>> period({"start_date": "2005-03", "end_date": None, "is_current": False}, "Present")
    {'start': '03/2005', 'end': '', 'dash': False}
    >>> period({"start_date": "2005-03", "end_date": None, "is_current": True}, "heute")
    {'start': '03/2005', 'end': 'heute', 'dash': True}
    >>> period({"start_date": "2005-03"}, "heute")
    {'start': '03/2005', 'end': 'heute', 'dash': True}
    >>> period({"start_date": "2005-03", "end_date": "2009-06", "is_current": True}, "heute")
    {'start': '03/2005', 'end': '06/2009', 'dash': True}
    >>> period({"start_date": "2004", "end_date": None}, "heute", "education")
    {'start': '2004', 'end': '', 'dash': False}
    """
    start = month_year(str(_attr(entry, "start_date") or "").strip())
    end = month_year(str(_attr(entry, "end_date") or "").strip())
    if start and end == start:
        # Sorbet WP-Q3 (#835:277, platform-1 run 1): one completion year stored
        # as both start and end printed "2013 – 2013". One period, one date.
        # MD-Q7 F7: a CURRENT role whose stored end equals its start (started this
        # year) still continues — "2013 – heute", never a closed "2013".
        if _attr(entry, "is_current") is True:
            return {"start": start, "end": present, "dash": bool(present)}
        return {"start": start, "end": "", "dash": False}
    if not end and start:
        current = _attr(entry, "is_current")
        if current is True or (current is None and kind != "education"):
            end = present
    return {"start": start, "end": end, "dash": bool(start and end)}


_TOKEN_RE = re.compile(r"\w+", re.UNICODE)


def _tokens(text: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return set(_TOKEN_RE.findall(normalized))


def education_title(degree: object, field: object = "") -> str:
    """Render an education entry's title, omitting ``field`` when it is
    already a verbatim word-for-word part of ``degree`` (#548).

    Charter run 2026-08-14 delivered ``Industriemeister Metall, Metall`` in
    the German CV's education section (two models, both DE runs, build
    ``c8cb4fa9``) — a blind HR reviewer flagged it unprompted. Ground truth
    (``tests/files/panel_review_case/operations_marcus_de/cv_stefan_brandt.md``):
    the source states the qualification on ONE line, ``Industriemeister Metall
    (IHK), 2010`` — a German Meister title where the specialisation is fused
    into the title itself, unlike e.g. ``Bachelor of Science`` + ``Informatik``
    where ``field`` names something the degree string does not already say.
    The extraction prompt's schema described ``field`` only as "field of study
    or specialisation" with no guidance on this distinction (a prompt gap —
    see the sibling fix in ``prompts/cv_extraction.py`` and
    ``prompts/cv_extraction_segmented.py``); locally the default provider left
    ``field`` empty for this exact entry, but BYOI (ADR-054) means any
    self-hosted or cloud model can be plugged in, and the two models that
    produced the bug are real, supported configurations — a prompt rule
    cannot be the only defence.

    This filter is that defence, at the one join every one of the 7 CV
    templates previously duplicated inline (ADR-066). It normalises with
    unicode NFKC + casefold and checks EXACT token containment only — no
    fuzzy matching, no synonym dictionary (ADR-076 clause 4: paraphrase and
    semantic equivalence are judgements, never settled by string comparison;
    exact verbatim-token containment is the closed mechanical remainder).
    A legitimately distinct field (its tokens are not a subset of the
    degree's tokens) is never dropped.

    >>> education_title("Industriemeister Metall", "Metall")
    'Industriemeister Metall'
    >>> education_title("Bachelor of Science", "Informatik")
    'Bachelor of Science, Informatik'
    >>> education_title("Fachinformatiker Systemintegration", "Systemintegration")
    'Fachinformatiker Systemintegration'
    >>> education_title("Diplom-Ingenieur", None)
    'Diplom-Ingenieur'
    >>> education_title(None, "Metall")
    'Metall'
    """
    degree_text = str(degree).strip() if degree is not None else ""
    field_text = str(field).strip() if field is not None else ""

    if not field_text:
        return degree_text
    if not degree_text:
        return field_text

    field_tokens = _tokens(field_text)
    if field_tokens and field_tokens.issubset(_tokens(degree_text)):
        return degree_text

    return f"{degree_text}, {field_text}"


# #786 (Hazelnut build 3, WP-L): a figure and its unit must not be split across a
# line ("96" at the end of one justified line, "%" at the start of the next —
# Marcus's letter, UX audit 2026-10-20). DIN 5008 / German typesetting puts a
# space before % and €, and that space has to be a non-breaking one. A unit word
# after a figure ("6 Mio.", "Mio. €") is bound the same way.
_UNIT_AFTER_FIGURE = re.compile(r"(?<=\d) (?=(?:%|‰|€|Mio\.|Mrd\.|Tsd\.)(?!\w))")
_CURRENCY_AFTER_SCALE = re.compile(r"(?<=\b(?:Mio|Mrd|Tsd)\.) (?=€)")


def bind_units(value: object) -> object:
    """Replace the plain space between a figure and its unit with a no-break space
    (U+00A0). Every other character is unchanged; non-strings pass through.

    Installed as the environment's ``finalize`` hook in :func:`build_template_env`,
    so it applies to every ``{{ … }}`` output of every CV and letter template — one
    implementation, not one per template (ADR-066). Already-safe ``Markup`` stays
    ``Markup`` (a plain ``str`` would be escaped a second time)."""
    if not isinstance(value, str) or " " not in value:
        return value
    out = _CURRENCY_AFTER_SCALE.sub("\u00a0", _UNIT_AFTER_FIGURE.sub("\u00a0", str(value)))
    return Markup(out) if isinstance(value, Markup) else out


@pass_context
def edit_attr(ctx, kind: str, index: int = 0) -> Markup:
    """The attributes that mark one editable section for the document page (ADR-081
    amended 2026-12-25, #892) — the ONE writer of them.

    Prints nothing unless the render context carries ``edit_targets`` (``{kind:
    [(section_id, place), …]}``), which only the two ``GET …/html`` routes set, on
    ``?edit_targets=true``. Every other render (PDF, page count, signed link, thumbnail)
    is byte-identical to a template without the call."""
    targets = (ctx.get("edit_targets") or {}).get(kind) or []
    if not 0 <= index < len(targets) or targets[index] is None:
        return Markup("")
    section_id, place = targets[index]
    out = Markup(' data-applire-section="{}"').format(section_id)
    return out + Markup(' data-applire-place="{}"').format(place) if place else out


def register_filters(env) -> None:
    """Install every shared template filter on a Jinja environment.

    Prefer :func:`build_template_env`; this exists for an environment that already
    has to be constructed some other way.
    """
    env.filters["month_year"] = month_year
    env.filters["budget_display"] = budget_display
    env.filters["role_facts"] = role_facts
    env.filters["period"] = period
    env.filters["education_title"] = education_title
    env.globals["edit_attr"] = edit_attr


def _finalize(value):
    """Every printed expression: a null is printed as nothing (a stored optional
    field the template prints without a guard), everything else through
    :func:`bind_units`."""
    return "" if value is None else bind_units(value)


def build_template_env(templates_dir) -> Environment:
    """The one way to construct a Jinja environment for Applire's templates.

    Production render sites and test harnesses alike — see the module docstring.
    A test asserts no ``Environment(`` is constructed anywhere else.
    """
    env = Environment(
        loader=FileSystemLoader(str(templates_dir)),
        # #634: unconditional, NOT ``select_autoescape([...])``. That helper
        # decides per template *filename suffix*, and every Applire template is
        # named ``*.html.j2`` — so ``select_autoescape(["html"])`` never fired
        # on a single one of them, and a bullet reading "Koordination mit
        # <Projekt Phoenix>" shipped to the candidate's PDF with the bracketed
        # phrase silently deleted by the HTML parser. This directory holds only
        # HTML templates; anything else added here would need its own env.
        autoescape=True,
        # #786: a figure and its unit never break across a line (bind_units).
        # A null prints nothing: a template never shows the word "None".
        finalize=_finalize,
    )
    register_filters(env)
    return env
