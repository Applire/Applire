# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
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

"""Who is who: the audience of each contributing call's site (ADR-104 cl. 4).

The site table is ``preamble.SITES`` (ADR-083's per-site task context), which gains an
``audience`` field. A contributing call the shared context never frames has no row
there — adding one would put the preamble in front of it and change its bytes — so its
audience is declared here instead, in the same shape:

- ``review_delivery:edit`` — the one-sentence delivery edits (``prompts/review_rewrite``,
  called as ``review_delivery:<mode>``, a site outside ``SITES``);
- ``statement_check:letter`` / ``statement_check:cv`` — the judge (ADR-103), which reads
  the registry only as its own pinned text (cl. 8);
- ``cv_segmented:<section>`` — the segmented CV writer (``prompts/cv_segmented``: outline,
  work, summary, skills, projects), called without a preamble (MD-RR31);
- ``terminal_point_class:classifier`` — the class call (ADR-040 §4, ADR-102; stage
  ``terminal_point_class``), one system prompt for the CV and the letter, its truth line
  extended by the profile sentence when the call carries the profile's record (family P).

The truth round (``attribution_round.run_truth_round``) has no site of its own: it is
the drafting corrector's mount, with that corrector's system prompt and prompt
function, so it reads the render of ``cover_letter:corrector`` / ``cv_tailoring:corrector``.
"""

from __future__ import annotations

from typing import Final

EXTRA_SITES: Final[dict[str, str]] = {
    "review_delivery:edit": "rewriter",
    "statement_check:letter": "judge",
    "statement_check:cv": "judge",
    "terminal_point_class:classifier": "classifier",
    # MD-RR31: the segmented CV writer's five calls (no preamble, ADR-047 §1).
    "cv_segmented:outline": "author",
    "cv_segmented:work": "author",
    "cv_segmented:summary": "author",
    "cv_segmented:skills": "author",
    "cv_segmented:projects": "author",
}


def site_audience(site: str) -> str | None:
    from applire.prompts.preamble import SITES

    s = SITES.get(site)
    if s is not None:
        return s.audience
    return EXTRA_SITES.get(site)
