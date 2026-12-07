# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-104 step 0a — the registry's own guards (cl. 2, cl. 3) and the three markets
tests of the 2026-12-05 amendment (cl. 5), against a second market that exists only in
this test's registry ("TESTLAND", with its own region norm).

- an entry without ``owner`` is refused;
- an entry with an author wording and no reviewer wording is refused (SG-24), in the
  default configuration and in a market override;
- a render for an audience that is not the site's is refused (cl. 4 / cl. 9(a));
- markets: an entry left out of a market is absent from every audience's render there;
  a per-market wording or class reaches every audience of that market alike; the
  digest differs between the two markets.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from applire.norms import REGION_NORMS, RegionNorm  # noqa: E402
from applire.rules import (  # noqa: E402
    ALL,
    DocumentFacts,
    MarketOverride,
    RegistryError,
    Rule,
    Wording,
    compile_rules,
    render_for_site,
    render_rules,
)
from applire.rules.model import validate_registry  # noqa: E402

W, R, C, J = "cover_letter:writer", "cover_letter:reviewer", "cover_letter:corrector", "statement_check:letter"
SITE_OF = {"author": W, "reviewer": R, "rewriter": C, "judge": J}

TEST_NORMS = {
    "DACH": REGION_NORMS["DACH"],
    "TESTLAND": RegionNorm(cv_standard_pages=1, cv_max_pages=2, letter_pages=1,
                           letter_body_word_budget=250, letter_body_word_floor=150),
}


def _rule(**over) -> Rule:
    kw = dict(
        id="test.rule", documents=frozenset({"letter"}), owner="TEST-1", needs=(),
        author=Wording({W: "AUTHOR: write it."}),
        reviewer=Wording({R: "REVIEWER: check it."}),
        rewriter=Wording({C: "REWRITER: keep it."}),
        judge=Wording({J: "JUDGE: a fact."}),
        blocks="blocking", key_terms=("it",),
    )
    kw.update(over)
    return Rule(**kw)


def _facts(market: str) -> DocumentFacts:
    return DocumentFacts.for_document("letter", language="en", pipeline="v2", market=market, norms=TEST_NORMS)


# ── the refusals of cl. 2 ────────────────────────────────────────────────────


@pytest.mark.parametrize("owner", ["", "   ", None])
def test_an_entry_without_an_owner_is_refused(owner):
    with pytest.raises(RegistryError, match="owner"):
        _rule(owner=owner)


def test_an_author_wording_without_a_reviewer_wording_is_refused():
    with pytest.raises(RegistryError, match="SG-24"):
        _rule(reviewer=None)


def test_a_market_override_that_drops_the_reviewer_wording_is_refused():
    with pytest.raises(RegistryError, match="SG-24.*TESTLAND|TESTLAND.*SG-24|market TESTLAND"):
        _rule(overrides={"TESTLAND": MarketOverride(reviewer=None)})


def test_a_reviewer_wording_without_an_author_wording_is_allowed():
    """The figure-equality shape (L17): the reviewer and the edit state it, the writer does not."""
    assert _rule(author=None).author is None


@pytest.mark.parametrize("over,match", [
    ({"blocks": "minor"}, "blocks"),
    ({"documents": frozenset({"memo"})}, "documents"),
    ({"pipelines": frozenset()}, "pipelines"),
    ({"markets": frozenset()}, "markets"),
    ({"author": None, "reviewer": None, "rewriter": None, "judge": None}, "no audience"),
    ({"author": Wording({W: "{{fact:word_budget}} words"})}, "needs"),
    ({"rewriter": Wording({R: "x"})}, "both a reviewer and a rewriter"),
])
def test_malformed_entries_are_refused(over, match):
    with pytest.raises(RegistryError, match=match):
        _rule(**over)


def test_the_registry_refuses_a_duplicate_id_and_an_unknown_market():
    with pytest.raises(RegistryError, match="duplicate"):
        validate_registry((_rule(), _rule()), known_markets=frozenset(TEST_NORMS))
    with pytest.raises(RegistryError, match="unknown market"):
        validate_registry((_rule(markets=frozenset({"ATLANTIS"})),), known_markets=frozenset(TEST_NORMS))


def test_the_production_registry_holds_only_owned_sg24_clean_entries_in_known_markets():
    from applire.rules.model import validate_rule
    from applire.rules.registry import REGISTRY

    validate_registry(REGISTRY, known_markets=frozenset(REGION_NORMS))
    for rule in REGISTRY:
        validate_rule(rule)
        assert rule.owner.strip()
        assert rule.markets == ALL, f"{rule.id}: step 0a gives every entry ALL (amendment cl. 2)"
        # cl. 7: step 0a held today's sentences; a family's step replaces its entry's
        # family 1 (SG-24/SG-25), family 2 (#565), bundles L-A to L-E, P and C-A
        moved = {"letter.length", "anchor.run",
                 "titles.names", "availability.input", "employer.ended_station", "employer.facts_source",
                 "ledger.missing_term", "ledger.listed_only", "ledger.do_not_claim",
                 "limits.stated", "withheld.detail", "gap.ladder",
                 "figure.cause", "figure.whole_career", "figure.equality", "fix.keeps_claim",
                 "redundancy", "pinned.verbatim", "scope.positioning", "language.document",
                 "point.class", "cv.figure_subject", "cv.agency", "cv.limits",
                 "cv.skills_list", "cv.role_budget", "cv.redundancy", "cv.language",  # bundle C-B
                 "cv.pinned"}  # MD-RR31: entered byte-identical, not legacy
        assert rule.legacy is (rule.id not in moved), f"{rule.id}: legacy until its family moves it"
        assert rule.pipelines == frozenset({"v2"}), f"{rule.id}: v2 only (cl. 2)"


# ── the audience comes from the site ─────────────────────────────────────────


def test_a_render_for_an_audience_that_is_not_the_sites_is_refused():
    rs = compile_rules("letter", _facts("DACH"), registry=(_rule(),))
    with pytest.raises(RegistryError, match="chosen from the site"):
        render_rules(rs, "rewriter", R)
    assert render_for_site(rs, R).audience == "reviewer"


def test_a_site_with_no_audience_is_refused():
    rs = compile_rules("letter", _facts("DACH"), registry=(_rule(),))
    with pytest.raises(RegistryError, match="no audience"):
        render_for_site(rs, "job_analysis:writer")


# ── facts ────────────────────────────────────────────────────────────────────


def test_a_market_without_a_norm_has_no_fallback_to_dach():
    with pytest.raises(RegistryError, match="no fallback"):
        DocumentFacts.for_document("letter", language="en", pipeline="v2", market="ATLANTIS")


def test_the_market_is_separate_from_the_document_language():
    f = DocumentFacts.for_document("letter", language="en", pipeline="v2", market="TESTLAND", norms=TEST_NORMS)
    assert (f.language, f.market, f.word_budget) == ("en", "TESTLAND", 250)
    assert DocumentFacts.for_document("letter", language="de", pipeline="v2").market == "DACH"


def test_a_number_is_read_from_the_documents_market():
    rule = _rule(needs=("word_budget",), author=Wording({f"{W}#facts": "at most {{fact:word_budget}} words"}))
    for market, n in (("DACH", 300), ("TESTLAND", 250)):
        rs = compile_rules("letter", _facts(market), registry=(rule,))
        assert render_for_site(rs, W).facts_block == f"at most {n} words"


# ── the three markets tests (amendment 2026-12-05, cl. 5) ─────────────────────

_BOTH = _rule(id="test.both")
_DACH_ONLY = _rule(
    id="test.dach_only", markets=frozenset({"DACH"}),
    author=Wording({W: "DACH-ONLY author."}), reviewer=Wording({R: "DACH-ONLY reviewer."}),
    rewriter=Wording({C: "DACH-ONLY rewriter."}), judge=Wording({J: "DACH-ONLY judge."}),
)
_OVERRIDDEN = _rule(
    id="test.overridden",
    author=Wording({W: "DEFAULT author."}), reviewer=Wording({R: "DEFAULT reviewer."}),
    rewriter=Wording({C: "DEFAULT rewriter."}), judge=Wording({J: "DEFAULT judge."}),
    blocks="blocking",
    overrides={"TESTLAND": MarketOverride(
        author=Wording({W: "TESTLAND author."}), reviewer=Wording({R: "TESTLAND reviewer."}),
        rewriter=Wording({C: "TESTLAND rewriter."}), judge=Wording({J: "TESTLAND judge."}),
        blocks="advice",
    )},
)
_TEST_REGISTRY = (_BOTH, _DACH_ONLY, _OVERRIDDEN)


def _renders(market: str) -> dict[str, str]:
    rs = compile_rules("letter", _facts(market), registry=_TEST_REGISTRY, registry_token="markets-test")
    return {a: " | ".join(render_for_site(rs, site).parts.values()) for a, site in SITE_OF.items()}


def test_markets_1_an_entry_left_out_of_a_market_is_absent_from_every_audience_there():
    dach, test = _renders("DACH"), _renders("TESTLAND")
    for audience in SITE_OF:
        assert "DACH-ONLY" in dach[audience], audience
        assert "DACH-ONLY" not in test[audience], audience
    rs = compile_rules("letter", _facts("TESTLAND"), registry=_TEST_REGISTRY, registry_token="markets-test")
    assert "test.dach_only" not in rs.ids
    for audience, site in SITE_OF.items():
        assert "test.dach_only" not in render_for_site(rs, site).rule_ids


def test_markets_2_a_per_market_wording_and_class_reach_every_audience_of_that_market_alike():
    dach, test = _renders("DACH"), _renders("TESTLAND")
    for audience in SITE_OF:
        assert f"DEFAULT {audience}." in dach[audience] and "TESTLAND" not in dach[audience]
        assert f"TESTLAND {audience}." in test[audience] and "DEFAULT" not in test[audience]
    by_market = {
        m: compile_rules("letter", _facts(m), registry=_TEST_REGISTRY, registry_token="markets-test").get("test.overridden")
        for m in ("DACH", "TESTLAND")
    }
    assert by_market["DACH"].blocks == "blocking"
    assert by_market["TESTLAND"].blocks == "advice"


def test_markets_3_the_digest_differs_between_the_two_markets():
    d = compile_rules("letter", _facts("DACH"), registry=_TEST_REGISTRY, registry_token="markets-test")
    t = compile_rules("letter", _facts("TESTLAND"), registry=_TEST_REGISTRY, registry_token="markets-test")
    assert d.digest != t.digest
    # and it is the markets and classes that move it, not only the market key: the same
    # two markets over a registry with no market difference still differ by the market
    # fact, and a class change alone moves the digest within one market
    plain = (_BOTH,)
    assert compile_rules("letter", _facts("DACH"), registry=plain).digest != \
        compile_rules("letter", _facts("TESTLAND"), registry=plain).digest
    advice = (_rule(id="test.both", blocks="advice"),)
    assert compile_rules("letter", _facts("DACH"), registry=plain).digest != \
        compile_rules("letter", _facts("DACH"), registry=advice).digest


def test_the_digest_records_the_facts_a_rule_reads():
    rule = _rule(needs=("word_budget",), author=Wording({f"{W}#facts": "{{fact:word_budget}}"}))
    a = compile_rules("letter", _facts("DACH"), registry=(rule,))
    b = compile_rules("letter", _facts("TESTLAND"), registry=(rule,))
    assert dict(a.get("test.rule").facts_read) == {"word_budget": 300}
    assert dict(b.get("test.rule").facts_read) == {"word_budget": 250}


def test_a_render_is_cached_per_set_audience_and_site():
    rs = compile_rules("letter", _facts("DACH"), registry=_TEST_REGISTRY, registry_token="markets-test")
    assert render_for_site(rs, R) is render_for_site(rs, R)


# ── the splice anchors (step 0a's assembly) ──────────────────────────────────


def test_a_splice_anchor_that_is_ambiguous_or_missing_is_refused():
    """A drifted v1 base fails loudly at assembly, never splices the wrong span."""
    from applire.rules.render import Splice

    op = Splice(key="test.rule", start="RULE A", end="END.", mode="replace")
    assert op.locate("x RULE A then END. y", W) == (2, 18)
    with pytest.raises(RegistryError, match="occurs 2 times"):
        op.locate("RULE A one END. RULE A two END.", W)
    with pytest.raises(RegistryError, match="occurs 0 times"):
        op.locate("nothing here", W)
    with pytest.raises(RegistryError, match="end .* not found"):
        op.locate("RULE A and no end", W)
