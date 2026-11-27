# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""US244 — figure extraction: percentages, currency amounts, years, numbers.

Pure functions, table-driven-tested. Figures are compared by canonical value
per kind; a figure in the document with no matching figure anywhere in the
vault is a deterministic red flag (``unbacked``).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass(frozen=True)
class Figure:
    kind: str  # "percent" | "currency" | "year" | "number" | "duration" | "datasize"
    value: str  # canonical: separators stripped, decimal dot, multiplier folded
    raw: str  # verbatim substring for report details


@dataclass(frozen=True)
class TenureClaim:
    """A stated duration in years — deliberately NOT a :class:`Figure`.

    #469: a tenure span stays exempt from figure matching (#214) and is
    checked against a DERIVED ceiling instead of against vault literals, so
    it must never enter ``figure_map`` or ``match_figures``. A separate type
    makes that separation structural rather than a rule to remember.
    """

    years: float
    raw: str  # verbatim substring for report details
    #: #790 line L15 — the LOWEST duration the text commits to, when it is
    #: below ``years``: the lower bound of a range ("6-8 Jahre" → 6, years 8),
    #: or a "seit 2004" reading that assumes the latest start within the year.
    #: Claim-side over-direction checks (#469 ceiling, #747 subject span) read
    #: :attr:`floor` — silence over a false accusation; vault-side readers keep
    #: ``years`` (the most the candidate's own words state).
    low: float | None = None
    #: #790 line L15 — set for a start-year statement ("seit 2004"): it is
    #: checked as a START against the vault's earliest dated start, never as a
    #: duration to today (a role that ended is not "since 2019 until now").
    since_year: int | None = None

    @property
    def floor(self) -> float:
        return self.years if self.low is None else self.low


# Multiplier suffixes folded into the canonical value (DE + EN).
_MULTIPLIERS = {
    "k": "k", "tsd": "k", "tausend": "k",
    "m": "m", "mio": "m", "million": "m", "millionen": "m",
    "mrd": "b", "b": "b", "billion": "b", "milliarden": "b",
}
# #215: the alternation is generated LONGEST-FIRST from the table above, and
# must stay that way. Hand-written, the single-character "m"/"b" alternatives
# sat before "mio"/"mrd"/"million(en)"/"milliarden"/"billion", and Python's
# regex alternation is first-match, not longest-match. For the SYMBOL-
# PREFIXED currency form ("€7 Mrd.") nothing downstream forces the engine to
# backtrack past the trivial "M", so the figure canonicalised to "7m" — a
# factor of 1000 wrong, reported to the candidate as "No vault evidence for
# figure(s): €7 M." (The digit-then-symbol form "7 Mrd. €" was correct only
# by accident: the required trailing currency symbol forces backtracking.)
# Same lesson, same subsystem: ``oracle/extract.py``'s ``_ABBREVIATIONS`` is
# sorted longest-first for exactly this reason (#292).
#
# ADR-062 classification: FACT. Which magnitude token follows a number is
# settled by the two tokens alone — no reading for meaning.
_MULT_RE = (
    "(?:"
    + "|".join(
        re.escape(tok) + r"\.?"
        for tok in sorted(_MULTIPLIERS, key=lambda t: (-len(t), t))
    )
    + ")"
)

# Hazelnut build 3 fix round (WP-FO, ADR-052 amended 2026-10-23): the unit is a
# percent whether written as the sign or spelled out — German letter prose writes
# "von 87 auf 96 Prozent" while the vault says "87 %", and the two used to land
# in different figure kinds (number vs percent), so a true figure read
# "No vault evidence" (delivery run, Marcus letter: 2 of its 3 red rows). The
# word forms need a word boundary: "Prozentpunkte" / "percentage points" state a
# DIFFERENCE, not a share, and stay out. ``story_reach._PERCENT_WORD_RE`` normalised
# the same three words locally for the same reason (2026-09-20); one unit set now.
_PERCENT_UNIT = r"(?:%|(?i:prozent|percent|per\s+cent)\b)"
_PERCENT_RE = re.compile(r"[~≈]?\s*(\d+(?:[.,]\d+)?)\s*" + _PERCENT_UNIT)

# N-1 (re-probe on eebd534d, covered by RULING E-1): a number with a TIME or
# DATA-SIZE unit is a figure of its own kind. "from 1.8s to 240ms" yielded
# nothing and "45 min to 8 min" only the 45 (as a plain count), so a vault
# saying "1.8s" never backed a document's "1.8 seconds" and the Oracle flagged
# a true figure as unbacked — the take-out then cost the letter that figure.
#
# Canonical value = ONE unit per dimension: milliseconds for time, bytes (SI:
# kB = 1000) for data, so "1.8s" == "1800 ms" == "1.8 seconds". Kinds
# ``duration`` / ``datasize`` stay distinct from ``number``/``currency`` — the
# #215 cross-kind refusal: "2 hours" never backs a count of 2.
#
# Tokens (ADR-062: FACT — the number and its adjacent unit token only):
# * time: ms/millisecond(s)/Millisekunde(n); s (ATTACHED only, lowercase —
#   never "1990s"/"20s of"), sec(s)/second(s)/Sek./Sekunde(n); min(s)/
#   minute(s)/Min./Minute(n); h (lowercase)/hr(s)/hour(s)/Std./Stunde(n).
#   A lowercase "m" is NOT a time unit ("10m" stays out: metres).
# * data: KB/MB/GB/TB/PB (uppercase B required: "Mb"/"mb" are bits or noise).
# The unit must end the token ("5 mins" yes, "5 minor" no); an abbreviation may
# carry its dot. Tenure years stay with ``_TENURE_RE`` (#214) — "years" is not
# in this table.
_DURATION_MS = {
    "ms": 1, "millisecond": 1, "milliseconds": 1, "millisekunde": 1, "millisekunden": 1,
    "sec": 1000, "secs": 1000, "second": 1000, "seconds": 1000,
    "sek": 1000, "sekunde": 1000, "sekunden": 1000,
    "min": 60_000, "mins": 60_000, "minute": 60_000, "minutes": 60_000, "minuten": 60_000,
    "hr": 3_600_000, "hrs": 3_600_000, "hour": 3_600_000, "hours": 3_600_000,
    "std": 3_600_000, "stunde": 3_600_000, "stunden": 3_600_000,
}
_DATASIZE_BYTES = {"KB": 10**3, "MB": 10**6, "GB": 10**9, "TB": 10**12, "PB": 10**15}
# #855: a grouped number may carry a decimal tail of the OTHER mark ("1.234,5",
# "1,234.5"); one grouping character per number. Shared by every unit pass.
_GROUPED_NUM = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d{1,3}(?:,\d{3})+(?:\.\d+)?"
_UNIT_NUM = r"(?<![\w.,])(" + _GROUPED_NUM + r"|\d+(?:[.,]\d+)?)"
#: #855 — ONE number token as written ("1.234,5", "40,000", "1,8", "240"),
#: for the comparisons outside this module that need every digit run, not a
#: typed figure (delivery edits, the letter guard, the cross-document weight).
#: Read it on :func:`normalise_figure_text` output, resolve it with
#: :func:`canonical_number`.
NUMBER_TOKEN_PATTERN = r"(?:" + _GROUPED_NUM + r"|\d+(?:[.,]\d+)?)"
_DURATION_RE = re.compile(
    _UNIT_NUM
    # #855: "1,8 s" — ONE space (any kind, normalised) or none before "s";
    # "10 s of thousands" stays out exactly as "10s of" does.
    + r"(?:\s?(?P<s>s)(?![\w])(?!\s+of\b)"       # "1.8s", "1,8 s"
    + r"|(?P<h>h)(?![\w])"                           # "24h", "24 h" handled below
    + r"|\s?(?P<word>(?i:" + "|".join(sorted(_DURATION_MS, key=lambda t: (-len(t), t))) + r"))\.?(?![\w])"
    + r"|\s(?P<hs>h)(?![\w]))"
)
_DATASIZE_RE = re.compile(
    _UNIT_NUM + r"\s?(?P<unit>" + "|".join(_DATASIZE_BYTES) + r")(?![\w])"
)
_YEARISH_RE = re.compile(r"^(?:19|20)\d{2}$")


def _scaled(digits: str, factor: int) -> str | None:
    try:
        return format((Decimal(digits) * factor).normalize(), "f")
    except InvalidOperation:
        return None


# RULING E-1 (founder, 2026-09-24 delivery run): a BARE number with a magnitude
# token — "~40k daily users", "1.2M rows", "200k invoices", "3 Mio. Datensätze"
# — is a figure. Before, only the currency form folded a multiplier ("€40k"),
# so "~40k" in a vault yielded nothing and a document's true "40,000" got the
# Oracle's "no vault evidence for figure" verdict (4 of 8 group-1 findings on
# the delivery run). Folded through the SAME ``_fold_multiplier`` as currency,
# so "40k", "40.000" and "40,000" are one key. Kind stays ``number`` — the
# #215 refusal of cross-kind matching is untouched.
#
# Token set, derived from ``_MULTIPLIERS`` and narrowed for bare numbers
# (ADR-062: FACT — two adjacent tokens, no reading for meaning):
# * attached single letters: ``k``/``K`` and UPPERCASE ``M`` only. A lowercase
#   ``m`` after a number is metres or minutes ("10m sprint", "5m"); a single
#   ``b``/``B`` is refused outright ("Level 2B", "Form 3B" — a billion is
#   never written that way in a CV without a currency, and the word forms
#   below cover it). The letter must END the token: "40kg", "1.2MB", "3D",
#   "B2B" (the digit sits inside a word) never match.
# * word forms, optional space and trailing dot, case-insensitive: tsd,
#   tausend, mio, million, millionen, mrd, milliarden, billion — each must end
#   at a word boundary, so "5 min", "10 Mitarbeitende" never match.
_BARE_MULT_WORDS = ("milliarden", "millionen", "million", "billion", "tausend", "mrd", "mio", "tsd")
_BARE_MULT_RE = re.compile(
    r"(?<![\w.,])(" + _GROUPED_NUM + r"|\d+(?:[.,]\d+)?)"
    r"(?:(?P<letter>[kK]|M)(?![\w])"
    r"|\s?(?P<word>(?i:" + "|".join(_BARE_MULT_WORDS) + r"))(?:\.|(?![\w])))"
)
_CURRENCY_RE = re.compile(
    rf"(?:[€$£]\s*(\d[\d.,]*)\s*({_MULT_RE})?"
    rf"|(\d[\d.,]*)\s*({_MULT_RE})?\s*(?:€|EUR|USD|CHF|GBP|\$|£))",
    re.IGNORECASE,
)
_YEAR_RE = re.compile(r"\b((?:19|20)\d{2})\b")
# Plain numbers: ≥ 2 digits (single digits sit below the signal floor — date
# fragments and spelled-out-number wording variance would produce false red
# flags; the 2026-07-18 bug classes are all multi-digit figures), OR a single
# digit carrying an explicit decimal part ("8,2", "3.1" — #377/ADR-067 clause
# 4: a single-digit DECIMAL is unambiguous quantified substance, e.g. an LTIF
# safety ratio, and is never a spelled-out-number wording variant since it is
# already a digit; the bare single-digit exclusion above is NOT relaxed for
# non-decimal single digits, which stay excluded as date-fragment-prone).
_NUMBER_RE = re.compile(
    r"\b(?:" + _GROUPED_NUM + r")\b"
    r"|\b[1-9]\d+(?:[.,]\d+)?\b"
    r"|\b[1-9][.,]\d+\b"
)

# #237 (run-4 residual): a SINGLE digit immediately followed by "+" — "5+",
# "10+" (the "10" half is already caught by ``_NUMBER_RE`` above; only the
# single-digit case is new here) — is an unambiguous team-size/count
# quantifier, never a date fragment (dates never carry a trailing "+") and
# never subject to spelled-out-number wording variance (it is already a
# digit). Narrow and additive: it does not relax the general single-digit
# exclusion above for any other context.
_PLUS_QUANTIFIER_RE = re.compile(r"\b([1-9])\+")

# ── #214 — a DURATION IN YEARS is not a quantified claim ───────────────────
#
# Charter run #8 (2026-07-28), German letter, real provider: "mit 14 Jahren
# Expertise" and "zehn Jahre ISO-9001-Audit-Praxis" were both true and both
# graded not-grounded — and the first was worse than unbacked. The vault
# carried two unrelated counts containing 14 ("Führung einer Schicht mit 14
# Mitarbeitenden", "Rollout auf 14 Spritzgussmaschinen"), so the per-figure
# attribution check (audit.py §2b) declared the tenure figure foreign-owned.
# A duration and a headcount sharing a digit is a coincidence; treating it as
# evidence about ownership is a category error.
#
# Tenure is exempt for exactly the reason ``_YEAR_RE`` figures already are
# (audit.py §2b/§2c skip ``kind == "year"``): it is ambient, it spans every
# position at once, and it is DERIVED from date spans rather than stored as a
# literal anywhere in the vault — so it can never have backing of its own,
# and any backing it does find is coincidental. "Years are exempt" was only
# ever implemented for CALENDAR years.
#
# PORTED, not re-derived, from ``services/letter_figure_guard.py``'s
# ``_TENURE_RE`` (#299), which fixed the identical blindness in the guard's
# own extractor. The two extractors stay separate on purpose — the Oracle's
# recall floor is deliberately narrower (US244, module docstring) — but the
# exemption is the same rule and is now implemented on both sides. One
# addition over the guard's copy: the "N+ years" quantifier form (#220's
# "12+ years of experience"), which the guard's regex does not reach.
#
# ADR-062 classification: FACT. "Does the token after this number name a unit
# of years?" is settled by two adjacent tokens — no reading for meaning, no
# judgement about the surrounding claim. Group 1 is the number itself; the
# unit is only the evidence that the number is a duration.
_TENURE_UNIT = r"(?:jahr(?:e|en|es)?|jährig\w*|jaehrig\w*|years?|yrs?)"
# #790 line L15 (2026-10-20): the number may be a RANGE ("6-8 Jahre", "6–8
# years" — group 1 is the whole range, so its lower bound is tenure-exempt
# from figure matching too, #214) or a hyphenated EN compound ("twenty-two
# years", which read as 2); "J." is the German abbreviation ("22 J.").
_TENURE_RE = re.compile(
    r"\b(\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?|[A-Za-zÄÖÜäöüß]+(?:-[A-Za-zÄÖÜäöüß]+)?)"
    r"\+?\s*[-–]?\s*(?:" + _TENURE_UNIT + r"\b|j\.(?!\w))",
    re.IGNORECASE,
)
# #790 line L15 — "7 Jahre und 6 Monate": a months tail directly after a tenure.
_TENURE_MONTHS_TAIL_RE = re.compile(
    r"\s*(?:,|und|and)?\s*(\d{1,2})\s*(?:monate[n]?|monat|months?|mon\.)(?!\w)",
    re.IGNORECASE,
)
# #790 line L15 — "seit 2004" / "since 2018": a duration stated as a start year.
_TENURE_SINCE_RE = re.compile(r"\b(?:seit|since)\s+((?:19|20)\d{2})(?![\d.,])", re.IGNORECASE)
_TENURE_RANGE_SPLIT_RE = re.compile(r"\s*[-–]\s*")

# ── #220 — a date fragment is not a quantified figure ──────────────────────
#
# ``build_vault_index`` indexes ``work_experience[i].dates`` as a span
# ("2024-12 – present") through this same extractor, so ``_NUMBER_RE`` read
# the "12" of "2024-12" as a bare ``number`` figure. A claim figure of the
# same kind could then "ground" on it by pure digit coincidence, and the
# evidence excerpt shown to the user was literally "2024-12" — a right
# verdict with meaningless provenance, which is what #220 reports.
#
# NARROW by construction: only a 1-2 digit month/day component immediately
# joined to a FOUR-DIGIT calendar year by "-" or "/" is excluded. The #377
# decision stands untouched — "1.5." (day.month, no year) stays a number,
# because there the form is genuinely ambiguous with a single-digit decimal
# and this module carries no calendar awareness. Here the adjacent year
# settles it with two tokens.
#
# ADR-062 classification: FACT.
_DATE_FRAGMENT_RE = re.compile(
    r"(?:19|20)\d{2}[-/](\d{1,2})(?:[-/](\d{1,2}))?"
    r"|(\d{1,2})[-/](?:19|20)\d{2}"
)


def _exempt_number_spans(text: str) -> list[tuple[int, int]]:
    """Digit spans that are durations (#214) or date fragments (#220).

    Both are fact-level exclusions under ADR-062 clause 1 — each is settled
    by the token immediately adjacent to the number, never by reading the
    surrounding prose for meaning. Consumed by the number-kind passes so the
    span is neither emitted as a figure nor re-read by a later pass.
    """
    spans = [m.span(1) for m in _TENURE_RE.finditer(text)]
    for m in _DATE_FRAGMENT_RE.finditer(text):
        for group in (1, 2, 3):
            if m.group(group) is not None:
                spans.append(m.span(group))
    return spans


def _overlaps(span: tuple[int, int], spans: list[tuple[int, int]]) -> bool:
    """True when ``span`` intersects any span in ``spans``.

    THE single overlap test for every exclusion in this module (identifiers
    #374, durations #214, date fragments #220) — ADR-066: one logical
    operation, one implementation.
    """
    start, end = span
    return any(not (end <= s or start >= e) for s, e in spans)


_GROUPED_RE = re.compile(r"^\d{1,3}(?:[.,]\d{3})+$")

# #412 (charter run 13 ground truth, operations_marcus_de): German states a
# percentage range's unit ONCE, at the end — "von 61 auf 73 %", "zwischen 4,1
# und 2,3 %", "61–73 %" — while explicit document prose repeats it ("von 61 %
# auf 73 %"). Without distributing the trailing % across the range, the two
# sides canonicalise to DIFFERENT kinds (number 61 vs percent 61) and a
# candidate-attested improvement grades "unbacked". Both the claim extractor
# and ``build_vault_index`` call ``extract_figures``, so the distribution
# here fixes both directions by construction (the #374 pattern). Scoped to
# percent — the issue's evidenced class; currency ranges stay as-is.
#
# The word form REQUIRES the range preposition (von/from/zwischen/between):
# a bare "stieg 2021 auf 15 %" must never distribute onto what is a year,
# and the preposition is what makes the two numbers one range construction.
_PERCENT_RANGE_WORD_RE = re.compile(
    r"\b(?:von|from|zwischen|between)\s+(\d+(?:[.,]\d+)?)"
    r"\s+(?:auf|bis|und|to|and)\s+\d+(?:[.,]\d+)?\s*" + _PERCENT_UNIT,
    re.IGNORECASE,
)
# Dash form: the leading number must be immediately range-joined ("61–73 %");
# a % or digit right before the candidate start means it is not a bare range
# start (either already unit-carrying or the tail of a larger number).
_PERCENT_RANGE_DASH_RE = re.compile(
    r"(?<![\d.,%])(\d+(?:[.,]\d+)?)\s*[-‒–—―−]\s*\d+(?:[.,]\d+)?\s*" + _PERCENT_UNIT
)
# A year never receives the distributed unit ("von 2020 auf 25 %" is a
# time-to-value phrasing, not a percentage range).
_RANGE_YEAR_RE = re.compile(r"(?:19|20)\d{2}")


def _percent_range_bare_spans(text: str) -> list[tuple[str, tuple[int, int]]]:
    """(raw, span) of every bare leading range number owed a trailing %."""
    out: list[tuple[str, tuple[int, int]]] = []
    for pattern in (_PERCENT_RANGE_WORD_RE, _PERCENT_RANGE_DASH_RE):
        for m in pattern.finditer(text):
            raw = m.group(1)
            if _RANGE_YEAR_RE.fullmatch(raw):
                continue
            out.append((raw, m.span(1)))
    return out

# #374 (recon-verified 2026-08-01, edge probe 2026-07-29): a standard or
# regulation identifier ("ISO 15189", "ISO/IEC 27001", "21 CFR Part 11") is
# NOT a quantified figure — it is a fact-level exclusion (ADR-062 clause 1),
# never a heuristic about meaning, so the list is narrow and literal.
# Uppercase-only and word-boundary-anchored: lowercase "en" is ordinary
# German prose (e.g. "kennen"), and only the exact uppercase token counts as
# the DIN/EN standard prefix. Both directions of #374 traced to the SAME
# root cause — the claim-side false "No vault evidence for figure(s): 15189"
# and the vault-side pollution where a certification like "ISO 9001 Lead
# Auditor" put ("number", "9001") into ``figure_map`` — because both the
# claim extractor and ``build_vault_index`` call this one shared function;
# the guard lives here, not in either caller, so both directions are fixed
# by construction.
#
# #790 line L16 (2026-10-20): the notation variants the narrow list missed —
# * prefixes IATF ("IATF 16949") and VDA ("VDA 6.3", dotted digits), and the
#   "ISO/TS" / "ISO-TS" second part ("ISO/TS 16949");
# * a separator-less form ("ISO9001", "IATF16949");
# * lower/mixed case for the prefixes that are no ordinary word ("iso 9001",
#   "Iso 45001") — EN, DIN and CFR stay uppercase-only ("en" is German prose);
# * a list continuation ("ISO 9001/45001", "ISO 9001, 14001 und 45001"):
#   a "/"-joined run of 4–5 digits, or a 5-digit number after ","/und/and/
#   sowie/& — the standard-number shapes; a 4-digit number after "und" stays a
#   figure ("ISO 9001 und 1200 Mitarbeitende" names a headcount).
# #790 line L17: the edition year ("ISO 9001:2015") belongs to the identifier
# and is not a year figure — excluded from figure extraction, but NOT an
# identifier digit of its own (the #701 presence rule checks "9001", never
# "2015").
_IDENTIFIER_PREFIX = (
    r"(?:EN|DIN|CFR|(?i:ISO|IEC|IATF|VDA|GAMP|ASTM|ANSI|RFC|IEEE|VDE|VDI))"
)
_IDENTIFIER_SECOND = rf"(?:{_IDENTIFIER_PREFIX}|(?i:TS))"
_IDENTIFIER_DIGITS = r"\d+(?:\.\d+)?(?!\d)"
# The common shape: prefix followed (directly, or by one space/"/"/"-") by the
# identifier's digits — "ISO 15189", "DIN EN 9100", "ISO/IEC 27001", "ISO9001".
_IDENTIFIER_AFTER_RE = re.compile(
    rf"\b{_IDENTIFIER_PREFIX}(?:\s*[/-]\s*{_IDENTIFIER_SECOND})?[ /-]?\s*({_IDENTIFIER_DIGITS})"
)
# A list continuation right after an identifier match (applied repeatedly).
_IDENTIFIER_CONTINUATION_RE = re.compile(
    r"\s*/\s*(\d{4,5})(?![\d.,])"
    r"|\s*(?:,|&|\bund\b|\band\b|\bsowie\b)\s*(\d{5})(?![\d.,])"
)
_IDENTIFIER_EDITION_RE = re.compile(r":\s?((?:19|20)\d{2})(?!\d)")
# "21 CFR" — the CFR shape uniquely puts the identifying number BEFORE the
# prefix (the US federal register title number), unlike every other prefix
# in the list, so this is scoped to CFR only, not generalized.
_IDENTIFIER_BEFORE_CFR_RE = re.compile(r"\b(\d+)\s+CFR\b")
# "21 CFR Part 11" — the part/section number follows "Part" within a few
# tokens of the CFR mention.
_CFR_PART_RE = re.compile(r"\bCFR\b(?:\s+\S+){0,3}?\s+[Pp]art\s+(\d+)")


def identifier_matches(text: str) -> list[tuple[tuple[int, int], str]]:
    """(digit span, label as written) of every standard/regulation identifier.

    A list continuation is labelled with its chain's prefix ("ISO 9001/45001"
    yields "ISO 9001" and "ISO 45001") so a report names the standard, not a
    bare number. The edition year of "ISO 9001:2015" is NOT an identifier
    digit (see :func:`_identifier_excluded_spans`).
    """
    out: list[tuple[tuple[int, int], str]] = []
    for m in _IDENTIFIER_AFTER_RE.finditer(text):
        out.append((m.span(1), text[m.start():m.end(1)]))
        prefix = text[m.start():m.start(1)].rstrip(" /-") or text[m.start():m.start(1)]
        pos = m.end(1)
        edition = _IDENTIFIER_EDITION_RE.match(text, pos)
        if edition:
            pos = edition.end()
        while True:
            c = _IDENTIFIER_CONTINUATION_RE.match(text, pos)
            if c is None:
                break
            g = 1 if c.group(1) is not None else 2
            out.append((c.span(g), f"{prefix} {c.group(g)}"))
            pos = c.end()
            edition = _IDENTIFIER_EDITION_RE.match(text, pos)
            if edition:
                pos = edition.end()
    for pattern in (_IDENTIFIER_BEFORE_CFR_RE, _CFR_PART_RE):
        for m in pattern.finditer(text):
            out.append((m.span(1), ""))
    return out


def _identifier_spans(text: str) -> list[tuple[int, int]]:
    """Digit spans immediately owned by a standard/regulation identifier."""
    return [span for span, _ in identifier_matches(text)]


def _identifier_excluded_spans(text: str) -> list[tuple[int, int]]:
    """Every span figure extraction must skip: the identifier digits plus an
    edition year directly attached to one ("ISO 9001:2015", #790 line L17)."""
    spans = _identifier_spans(text)
    for a, b in list(spans):
        edition = _IDENTIFIER_EDITION_RE.match(text, b)
        if edition:
            spans.append(edition.span(1))
    return spans


# ── #855 — THE figure normaliser (ADR-066: one implementation) ─────────────
#
# Delivery runs 1+2, Daniel 7: the German CV wrote "von 1,8 s auf 240 ms", the
# Vault "from 1.8s to 240ms". "s" counted as a unit only when ATTACHED, so the
# CV's figure became a bare number 1.8 that no duration in the Vault could back
# ("No vault evidence for figure(s): 1,8") and the take-out removed the
# person's strongest true figure from 3 of 3 German CVs. Ruled shape: figures
# are compared in a normalised form — comma and point are one decimal mark,
# thin / narrow / no-break spaces are ignored, units are compared after
# normalisation (the unit conversion itself is N-1 / RULING E-1, above).
#
# Two functions, used by every extractor in this module and by every private
# figure comparison outside it (delivery edits, the letter figure guard, the
# duplicate-bullet pair check, the cross-document weight):
#
# * :func:`normalise_figure_text` — the TEXT: typographic spaces become ASCII
#   spaces, and a typographic space or apostrophe that joins digit groups
#   ("40 000", "40'000" — Swiss) becomes a grouping mark. Length-preserving,
#   so a span found on the normalised text slices the original (``raw`` stays
#   what the document says; the take-out locates the figure by it).
# * :func:`canonical_number` — ONE number token: separators resolved, decimal
#   point, trailing zeros dropped ("12,50" == "12.5").
#
# The decimal/thousands rule (the "1.800" vs "1,800" trap; F-2): a number
# carrying BOTH marks has its decimal mark LAST ("1.234,5" == "1,234.5");
# one mark repeated groups thousands ("1.234.567"); a SINGLE mark followed by
# exactly three digits groups thousands in both conventions (DE "1.800" ==
# EN "1,800" == 1800) unless the integer part is 0 ("0,125" is a decimal);
# any other single mark is the decimal mark. Measured 2026-11-27 on the
# captured corpus (9 DB dumps, 2528 stored claims; 64 LLM logs): every
# single-mark three-digit figure followed its language's grouping convention
# ("200.000 Rechnungen", "200,000 invoices"); 0 three-decimal uses.
# A plain ASCII space never groups digits — "10 200" in prose can be two
# numbers.
#
# ADR-062 classification: FACT — the characters of one number token and the
# token adjacent to it; no reading of the surrounding prose.
_TYPO_SPACES = "\u00a0\u2007\u2009\u200a\u202f"
_TYPO_SPACE_TABLE = str.maketrans({c: " " for c in _TYPO_SPACES})
_SPACE_GROUP_RE = re.compile(
    r"(?<![\d.,])\d{1,3}(?:[" + _TYPO_SPACES + r"'’]\d{3})+(?![\d])(?P<tail>[.,]\d+)?"
)
_SPACE_GROUP_JOINT_RE = re.compile(r"[" + _TYPO_SPACES + r"'’]")


def normalise_figure_text(text: str) -> str:
    """``text`` with figure notation normalised, SAME LENGTH as ``text``.

    "40 000" → "40,000", "1 234,5" → "1.234,5", "40'000" → "40,000",
    "1,8 s" → "1,8 s"; everything else unchanged. See the block comment.
    """
    if not text:
        return text or ""

    def _group(m: re.Match) -> str:
        tail = m.group("tail") or ""
        mark = "." if tail.startswith(",") else ","
        body = m.group(0)[: len(m.group(0)) - len(tail)]
        return _SPACE_GROUP_JOINT_RE.sub(mark, body) + tail

    return _SPACE_GROUP_RE.sub(_group, text).translate(_TYPO_SPACE_TABLE)


def canonical_number(s: str) -> str:
    """One number token in canonical form: '1.000'/'1,000' → '1000';
    '12,5' → '12.5'; '1.234,5' → '1234.5'; '12,50' → '12.5'; '0,125' → '0.125'.

    THE resolution of decimal and thousands marks (#855, rule in the block
    comment above). Expects a token already passed through
    :func:`normalise_figure_text` when it came from typographic text.
    """
    s = s.strip()
    if "." in s and "," in s:
        decimal = "," if s.rfind(",") > s.rfind(".") else "."
        group = "." if decimal == "," else ","
        s = s.replace(group, "").replace(decimal, ".")
    elif _GROUPED_RE.match(s) and not s.startswith("0"):
        return re.sub(r"[.,]", "", s)
    else:
        s = s.replace(",", ".")
    if "." in s:
        s = s.rstrip("0").rstrip(".") or "0"
    return s


# Pre-#855 private name, kept for the callers that import it.
_canonical_number = canonical_number


def _canonical_multiplier(suffix: str | None) -> str:
    """The magnitude LETTER a written multiplier token folds to ('Mrd.' → 'b')."""
    if not suffix:
        return ""
    return _MULTIPLIERS.get(suffix.lower().rstrip("."), "")


# #215 (re-scoped, PO decision 2026-08-08): a multiplier folds into the digits
# as a NUMERIC FACTOR, never as a trailing letter. Appending the letter made
# "€1.5 Mrd." canonicalise to "1.5b" and "€1500 Mio." to "1500m" — the same
# amount, two canonical strings — and ``match_figures`` keys on (kind, value),
# so a vault stating the amount one way could not ground a document stating it
# the other. Multiplying instead makes equal amounts canonicalise EQUAL by
# construction, and folds the separator-grouped form in too ("€1.200.000" and
# "€1,2 Mio." are now one key).
#
# This widens the VALUE side only. The KIND side is untouched on purpose: the
# same PO decision REFUSES cross-kind (currency↔number) matching, because a
# bare vault digit string vouching for any € figure sharing its digits is the
# coincidence-grounding disease #214 exists to prevent. See
# ``test_bare_vault_number_does_not_ground_currency_claim``.
#
# ADR-062 classification: FACT. Multiplying a number by the factor its own
# adjacent magnitude token names is arithmetic — no reading for meaning.
_MULTIPLIER_FACTORS = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}


def _fold_multiplier(digits: str, suffix: str | None) -> str:
    """``digits`` (already separator-normalized) scaled by ``suffix``'s factor.

    ``Decimal`` rather than ``float``: the canonical value is a dictionary KEY,
    so "1,1 Mio." and "1100000" have to produce byte-identical strings, and
    binary floating point does not (1.1 * 1e6 == 1100000.0000000001).
    """
    letter = _canonical_multiplier(suffix)
    if not letter:
        return digits
    try:
        scaled = Decimal(digits) * _MULTIPLIER_FACTORS[letter]
    except InvalidOperation:
        # A degenerate digit run the currency regex tolerates but arithmetic
        # cannot ("€1.2.3 Mio."). Fail closed to the pre-#215 letter form: the
        # figure keeps its magnitude and simply matches nothing, which is
        # strictly better than silently dropping a factor of a billion.
        return digits + letter
    return format(scaled.normalize(), "f")


def extract_figures(text: str) -> list[Figure]:
    """All figures in a text, in priority order percent > currency > year > number.

    A span consumed by a higher-priority kind is invisible to lower ones, so
    "70%" yields one percent figure, not a percent plus a number.

    Four things are NOT figures, and each exclusion is a **fact** under
    ADR-062 clause 1 — settled by the tokens immediately adjacent to the
    number, never by reading the surrounding prose for meaning (this
    function's output reaches the audit report and, through the ledger, a
    prompt, so clause 6 requires the classification to be stated here):

    * a standard/regulation identifier's digits — "ISO 15189" (#374)
    * a duration in years — "14 Jahren", "12+ years", "14-jährige" (#214)
    * a date fragment — the "12" of "2024-12" (#220)
    * a single bare digit — the pre-existing US244 signal floor

    The exclusions live here, in the ONE extractor both the claim side and
    ``build_vault_index`` call, so each is fixed in both directions by
    construction rather than in either caller.
    """
    original = text
    # #855: every pass reads the NORMALISED text (same length), every ``raw``
    # is sliced from the ORIGINAL — the report and the take-out quote it.
    text = normalise_figure_text(text)

    def _raw(m: re.Match, group: int = 0) -> str:
        return original[m.start(group):m.end(group)].strip()

    figures: list[Figure] = []
    consumed: list[tuple[int, int]] = []
    # #374: computed once — percent/currency extraction is deliberately NOT
    # guarded (a standard body never prefixes a percentage or a currency
    # amount), only the year- and number-kind matches consult it.
    identifier_spans = _identifier_excluded_spans(text)
    # #214/#220: durations in years and date fragments are not quantified
    # figures. Computed once here and consulted only by the number-kind
    # passes — a percent or a currency symbol next to the number already
    # proves it is neither a tenure span nor a date component.
    exempt_spans = _exempt_number_spans(text)

    def _free(start: int, end: int) -> bool:
        return all(end <= s or start >= e for s, e in consumed)

    # #412 pre-pass: the bare leading number of a percent range becomes a
    # percent figure (unit distributed) and its span is consumed, so the
    # number-kind pass below never re-reads it as a plain number — the claim
    # side must carry the percent reading ONLY, or 'von 61 auf 73 %' in a
    # document could never ground on a vault that wrote 'von 61 % auf 73 %'.
    # (The vault side re-adds the plain-number reading via
    # ``extract_range_bare_numbers`` — vault-side widening, same asymmetry as
    # ``extract_spelled_figures``.)
    for raw, span in _percent_range_bare_spans(text):
        if not _free(*span):
            continue
        figures.append(Figure("percent", _canonical_number(raw), original[span[0]:span[1]]))
        consumed.append(span)

    for m in _PERCENT_RE.finditer(text):
        figures.append(Figure("percent", _canonical_number(m.group(1)), _raw(m)))
        consumed.append(m.span())

    for m in _CURRENCY_RE.finditer(text):
        if not _free(*m.span()):
            continue
        digits = m.group(1) or m.group(3)
        value = _fold_multiplier(_canonical_number(digits), m.group(2) or m.group(4))
        figures.append(Figure("currency", value, _raw(m)))
        consumed.append(m.span())

    # N-1: durations and data sizes, canonicalised to ms / bytes.
    for m in _DURATION_RE.finditer(text):
        if not _free(*m.span()):
            continue
        if _overlaps(m.span(1), identifier_spans) or _overlaps(m.span(1), exempt_spans):
            continue
        digits = _canonical_number(m.group(1))
        if m.group("s") and _YEARISH_RE.match(digits):
            continue  # "1990s" is a decade, not 1990 seconds
        if m.group("s"):
            factor = 1000
        elif m.group("h") or m.group("hs"):
            factor = 3_600_000
        else:
            factor = _DURATION_MS[m.group("word").lower()]
        value = _scaled(digits, factor)
        if value is None:
            continue
        figures.append(Figure("duration", value, _raw(m)))
        consumed.append(m.span())

    for m in _DATASIZE_RE.finditer(text):
        if not _free(*m.span()):
            continue
        value = _scaled(_canonical_number(m.group(1)), _DATASIZE_BYTES[m.group("unit")])
        if value is None:
            continue
        figures.append(Figure("datasize", value, _raw(m)))
        consumed.append(m.span())

    # RULING E-1: bare number + magnitude token, folded like currency.
    for m in _BARE_MULT_RE.finditer(text):
        if not _free(*m.span()):
            continue
        if _overlaps(m.span(1), identifier_spans) or _overlaps(m.span(1), exempt_spans):
            continue
        suffix = m.group("letter") or m.group("word")
        figures.append(Figure(
            "number", _fold_multiplier(_canonical_number(m.group(1)), suffix), _raw(m),
        ))
        consumed.append(m.span())

    for m in _YEAR_RE.finditer(text):
        if not _free(*m.span()):
            continue
        if _overlaps(m.span(), identifier_spans):
            # #374: "ISO 2015" must not become a year figure either — mark
            # the span consumed so the number-kind pass below does not pick
            # it up as a plain number instead.
            consumed.append(m.span())
            continue
        figures.append(Figure("year", m.group(1), _raw(m)))
        consumed.append(m.span())

    for m in _NUMBER_RE.finditer(text):
        if not _free(*m.span()):
            continue
        if _overlaps(m.span(), identifier_spans):
            consumed.append(m.span())
            continue
        if _overlaps(m.span(), exempt_spans):
            consumed.append(m.span())
            continue
        figures.append(Figure("number", _canonical_number(m.group(0)), _raw(m)))
        consumed.append(m.span())

    for m in _PLUS_QUANTIFIER_RE.finditer(text):
        if not _free(*m.span()):
            continue
        if _overlaps(m.span(1), exempt_spans):
            consumed.append(m.span())
            continue
        figures.append(Figure("number", m.group(1), _raw(m)))
        consumed.append(m.span())

    return figures


# ── #237 (run-4 residual) — spelled-out small numbers, VAULT SIDE ONLY ──────
# The digit-vs-word gap: a candidate's own vault prose spells small counts out
# ("a group of five squad captains"), while generated document prose (or the
# candidate's own quantifier phrasing, "5+") uses digits. Without bridging
# the two, a genuine vault fact never surfaces as figure evidence at all, and
# a fabricated-looking claim can only ever land ``unbacked`` (no evidence)
# rather than the more precise ``misattributed`` (real evidence, wrong
# owner) run-4's ground truth calls for.
#
# Independent, deliberately NOT reused from
# ``services/profile/reconcile/stance.py``'s own ``_spelled_figures`` — same
# rationale as ``oracle/extract.py``'s independent ``_LEGAL_FORM_RE`` copy:
# oracle depends on the reconcile write path's OUTPUT, never the reverse, and
# neither module wants a cross-package import for a few dozen lines of
# regex. "one"/"eins" stay excluded (ambiguous with the article — parsing
# them would manufacture a "1" out of almost any sentence, fail-closed,
# mirroring reconcile/stance.py's own exclusion).
#
# Called ONLY from ``matchers/vault.py`` when indexing the candidate's own
# profile text — never from the claim-extraction side (``oracle/extract.py``
# / ``verify_claim``'s ``extract_figures(claim.text)`` call), so a
# generated document's OWN prose is never granted the benefit of the doubt
# for a spelled-out figure it never actually wrote as a digit. It only
# widens what the VAULT is recognized to already support.
_EN_UNITS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9,
}
_EN_TEENS = {
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}
_EN_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}
_DE_UNITS = {
    "zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "fuenf": 5, "sechs": 6,
    "sieben": 7, "acht": 8, "neun": 9,
}
_DE_TEENS = {
    "zehn": 10, "elf": 11, "zwölf": 12, "zwoelf": 12, "dreizehn": 13,
    "vierzehn": 14, "fünfzehn": 15, "fuenfzehn": 15, "sechzehn": 16,
    "siebzehn": 17, "achtzehn": 18, "neunzehn": 19,
}
_DE_TENS = {
    "zwanzig": 20, "dreißig": 30, "dreissig": 30, "vierzig": 40,
    "fünfzig": 50, "fuenfzig": 50, "sechzig": 60, "siebzig": 70,
    "achtzig": 80, "neunzig": 90,
}
_SMALL_WORDS = {**_EN_UNITS, **_EN_TEENS, **_EN_TENS, **_DE_UNITS, **_DE_TEENS, **_DE_TENS}
_DE_COMPOUND_UNITS = {"ein": 1, **_DE_UNITS}
_DE_UNIT_ALT = "|".join(_DE_COMPOUND_UNITS)
_DE_UND_RE = re.compile(
    rf"^({_DE_UNIT_ALT})und({'|'.join(_DE_TENS)})(hundert|tausend)?$"
)
_WORD_RE = re.compile(r"[a-zäöüß]+")


def _spelled_small_number(token: str) -> int | None:
    """EN/DE spelled small number word -> value, or None if it is not one.

    THE single resolution of a spelled number token in this module (ADR-066:
    one logical operation, one implementation) — shared by the vault-side
    figure bridge (:func:`extract_spelled_figures`, #237) and the tenure
    ceiling's claim-side extractor (:func:`extract_tenure_claims`, #469), so
    "zehn Jahre" and "ten years" cannot mean one thing on one side of the
    Oracle and another on the other.
    """
    small = _SMALL_WORDS.get(token)
    if small is not None:
        return small
    # #790 line L15: the hyphenated EN compound ("twenty-two").
    tens, sep, unit = token.partition("-")
    if sep and tens in _EN_TENS and unit in _EN_UNITS:
        return _EN_TENS[tens] + _EN_UNITS[unit]
    de = _DE_UND_RE.match(token)
    if de:
        return _DE_COMPOUND_UNITS[de.group(1)] + _DE_TENS[de.group(2)]
    return None


def extract_tenure_claims(text: str, *, include_since: bool = False) -> list[TenureClaim]:
    """Every stated duration in years, as a NUMBER OF YEARS (#469).

    Reuses ``_TENURE_RE`` — the very regex whose #214 exemption removed
    tenure from figure matching — so detection and exemption can never drift
    apart: the same two adjacent tokens that make a number invisible to the
    figure passes make it visible here, and group 1 is the number itself.
    Both the digit path ("14 Jahren", "11-jährige", "12+ years") and the
    spelled path ("zehn Jahre", "twenty years") are covered; a word that is
    not a number word ("in den letzten Jahren", "seit Jahren") yields
    nothing, and no other reading of the sentence is attempted.

    ADR-062 classification: **FACT.** "Does the token after this number name
    a unit of years, and what number is it?" is settled by two adjacent
    tokens and a closed number-word table — no reading of the surrounding
    prose for meaning. What the durations are then COMPARED against is the
    vault's own date arithmetic (:func:`matchers.vault
    .derive_tenure_ceiling_years`), which is equally a fact; the judgement
    this deliberately does not attempt is stated in
    ``audit._tenure_ceiling_flag``.
    """
    claims: list[TenureClaim] = []
    for m in _TENURE_RE.finditer(text):
        token = m.group(1)
        raw = m.group(0)
        months = _TENURE_MONTHS_TAIL_RE.match(text, m.end())
        extra = 0.0
        if months is not None and 0 < int(months.group(1)) < 12:
            extra = int(months.group(1)) / 12
            raw = text[m.start():months.end()]
        if token[0].isdigit():
            parts = _TENURE_RANGE_SPLIT_RE.split(token)
            try:
                values = [float(_canonical_number(x)) for x in parts if x]
            except ValueError:  # pragma: no cover - _TENURE_RE cannot produce it
                continue
            high, low = max(values) + extra, min(values) + extra
            claims.append(TenureClaim(high, raw, low if low < high else None))
            continue
        value = _spelled_small_number(token.lower())
        if value is not None:
            claims.append(TenureClaim(float(value) + extra, raw))
    if include_since:
        # Opt-in: only the #469 envelope check reads start years (as a START,
        # see ``TenureClaim.since_year``). The vault-side readers (#747's
        # stated-tenure escapes, the #764 laundering detector) keep their
        # duration-only population unchanged.
        for m in _TENURE_SINCE_RE.finditer(text):
            year = int(m.group(1))
            claims.append(TenureClaim(0.0, m.group(0), since_year=year))
    return claims


def extract_spelled_figures(text: str) -> list[Figure]:
    """Vault-side-only figures from EN/DE spelled-out small number words.

    Deliberately narrow: units (two-nine), teens (ten-nineteen), tens
    (twenty-ninety), and DE "-und-" compounds (funfundzwanzig). No scale
    words (hundred/thousand) — the reconcile-side grounding predicate widens
    much further because its job is "was this ever said", a much lower bar
    than becoming a citable figure. "one"/"eins" excluded (article
    ambiguity, fail-closed).

    #214: the tenure exemption reaches this path too — "zehn Jahre
    ISO-9001-Audit-Praxis" is as tenure-ambient as "10 Jahre", and without
    the filter a duration in the candidate's OWN prose keeps seeding
    ("number", "10") into ``figure_map``, where it grounds an unrelated
    document count of ten by coincidence. Same fact, same regex, same
    ADR-062 classification as in :func:`extract_figures`.
    """
    figures: list[Figure] = []
    lowered = text.lower()
    tenure_spans = [m.span(1) for m in _TENURE_RE.finditer(lowered)]
    for m in _WORD_RE.finditer(lowered):
        if _overlaps(m.span(), tenure_spans):
            continue
        tok = m.group(0)
        value = _spelled_small_number(tok)
        if value is not None:
            figures.append(Figure("number", str(value), tok))
            # N-1: "two hours" / "zehn Minuten" in the candidate's own prose
            # backs a document's "2 hours" — the duration kind needs the same
            # vault-side bridge the plain count has (never claim-side).
            u = _SPELLED_UNIT_RE.match(lowered, m.end())
            if u:
                figures.append(Figure(
                    "duration", str(value * _DURATION_MS[u.group(1)]), lowered[m.start():u.end()],
                ))
    return figures


_SPELLED_UNIT_RE = re.compile(
    r"\s+(" + "|".join(sorted(_DURATION_MS, key=lambda t: (-len(t), t))) + r")\.?(?![\w])"
)


def extract_range_bare_numbers(text: str) -> list[Figure]:
    """Vault-side-only plain-number readings for #412 range starts.

    ``extract_figures`` now reads the bare leading number of a percent range
    as a percent (unit distributed). On the VAULT side that number keeps its
    pre-#412 plain-number reading TOO, so a document citing the range start
    as a bare figure still finds evidence — widening what the vault is
    recognized to support, never what a document is allowed to claim (same
    one-sided contract as ``extract_spelled_figures``; called only from
    ``matchers/vault.py``). ``_NUMBER_RE.fullmatch`` keeps the pre-#412
    signal floor: a single-digit range start ("von 8 bis 3 %") was never a
    plain-number unit before and does not become one now.
    """
    figures: list[Figure] = []
    for raw, _span in _percent_range_bare_spans(text):
        if _NUMBER_RE.fullmatch(raw):
            figures.append(Figure("number", _canonical_number(raw), raw))
    return figures
