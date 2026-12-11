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

"""The declared configuration surface (ADR-087).

One entry per environment variable the product reads — the 39 typed `Settings`
fields of `config.py`, the 29 direct `os.environ.get` reads of `constants.py`,
the two paths read outside both, and the deployment variables the compose file
and the frontend consume.

Three things depend on this module, which is why it is data and not prose:

1. **`.env.example` is generated from it** (`scripts/generate_env_example.py`).
   That file is a published release asset — `releases/latest/download/env.example`,
   the README's documented install path, guarded by `.github/workflows/compose-guard.yml`
   — so a hand-maintained copy is how the shipped template drifts from the code.
   It did: `MISTRAL_MODEL`'s example said `mistral-medium-latest` while the code
   defaulted to `mistral-small-latest` (JF-O-2.2).
2. **`introduced_in` / `semantics_changed_in` drive the version-jump notice.**
   After an upgrade the instance names the settings a release introduced that
   this environment does not set, and the settings whose *meaning* changed that
   it does (JF-O-6.1 / JF-O-6.2). ADR-080 is the worked re-meant case.
3. **A test asserts declared == read, in both directions**
   (`tests/unit/test_settings_registry.py`). A new environment variable costs an
   entry here or the suite is red. That tax is the point: the failure mode being
   closed is "someone added a variable and nobody wrote it down".

`introduced_in` values were derived mechanically rather than remembered — for
each declaration, the first commit that introduced it
(``git log --reverse -S<name> -- <file>``) and then the earliest tag containing
that commit (``git tag --contains``). ``0.31.0`` means "present in the first
public release". A new entry names the release it will ship in.

Adding a variable:
  * add the entry below (or call ``register()`` from your own module, the way
    `services/ops/config.py` does),
  * set ``introduced_in`` to the release you are shipping in,
  * run ``python3 scripts/generate_env_example.py`` and commit the diff,
  * if you changed what an EXISTING variable means, set
    ``semantics_changed_in`` and add it to the CHANGELOG's ``### Upgrade notes``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Iterable

#: Section order in the generated file. An entry naming a section absent from
#: this list is a hard error in the generator, not a silently appended block.
SECTION_ORDER: tuple[str, ...] = (
    "Database",
    "LLM provider",
    "LLM behaviour",
    "Operations",
    "Retention (GDPR)",
    "Storage and uploads",
    "Network and access",
    "Advanced tuning",
)


#: The stability tiers (ADR-095 cl. 3). Only ``internal`` carries no promise.
TIERS: tuple[str, ...] = ("essential", "optional", "internal")


@dataclass(frozen=True)
class SettingEntry:
    """One declared environment variable.

    `default` is the value the code falls back to, rendered as the operator
    would type it — `""` for "empty means unset", never `None`.

    `example` is what the generated template shows. It defaults to `default`,
    which is exactly the property JF-O-2.2 was missing: the template cannot
    contradict the code unless someone *deliberately* sets a different example
    (an API-key placeholder), and the generator then prints the code default
    beside it so the difference is visible rather than misleading.
    """

    env_var: str
    source: str  # "config" | "constants" | "compose" | "frontend"
    default: str
    description: str
    introduced_in: str
    section: str = "Advanced tuning"
    name: str = ""
    semantics_changed_in: str | None = None
    example: str | None = None
    #: Written as `#VAR=value` (an optional setting the operator may uncomment)
    #: rather than `VAR=value`. Only the handful of variables a fresh install
    #: genuinely has to fill in are active lines.
    commented: bool = True
    #: The value is a credential. The generated template never shows a real one.
    secret: bool = False
    #: Declared but withheld from the template — for a variable with no operator
    #: audience. Withholding is visible here; an omission would be visible nowhere.
    in_env_example: bool = True
    #: Free-text notes for a reader of this module. Never rendered.
    notes: str = ""
    #: An admin may override it at runtime from the settings panel (ADR-093).
    #: Set only through ``PANEL_KEYS`` below — one list, one review.
    panel: bool = False
    #: What the 1.x stability contract promises about it (ADR-095 cl. 3):
    #: ``essential`` (a fresh install sets it), ``optional`` (the default) or
    #: ``internal`` (no promise — founder ruling B2-3; may be renamed, re-meant
    #: or removed in any 1.x minor, excluded from the contract snapshot).
    #: Set only through ``ESSENTIAL_KEYS`` / ``INTERNAL_KEYS`` below. ``tier`` is
    #: what is promised; ``section`` is where it is documented.
    tier: str = "optional"

    def __post_init__(self) -> None:
        if self.source not in ("config", "constants", "compose", "frontend"):
            raise ValueError(f"{self.env_var}: unknown source {self.source!r}")
        if self.tier not in TIERS:
            raise ValueError(f"{self.env_var}: unknown tier {self.tier!r}")
        if self.section not in SECTION_ORDER:
            raise ValueError(f"{self.env_var}: unknown section {self.section!r}")
        if not self.name:
            object.__setattr__(self, "name", self.env_var.lower())

    @property
    def shown_value(self) -> str:
        """What the generated template puts after the `=`."""
        return self.default if self.example is None else self.example


_REGISTRY: dict[str, SettingEntry] = {}


def register(entry: SettingEntry) -> SettingEntry:
    """Add an entry. A duplicate `env_var` is an error, never an overwrite."""
    if entry.env_var in _REGISTRY:
        raise ValueError(f"{entry.env_var} is already registered")
    _REGISTRY[entry.env_var] = entry
    return entry


def all_settings() -> list[SettingEntry]:
    """Every registered entry, in section order then declaration order."""
    order = {s: i for i, s in enumerate(SECTION_ORDER)}
    return sorted(_REGISTRY.values(), key=lambda e: order[e.section])


def get(env_var: str) -> SettingEntry | None:
    return _REGISTRY.get(env_var)


def _register_all(entries: Iterable[SettingEntry]) -> None:
    for entry in entries:
        register(entry)


# --------------------------------------------------------------------------
# Release-version arithmetic
#
# Tags read `v0.41.1-beta`; the package metadata reads `0.41.1-beta`; an
# `introduced_in` reads `0.41.0`. All three reduce to the same triple, and the
# comparison is at RELEASE granularity — a pre-release suffix never decides
# whether a setting is new to an operator.
# --------------------------------------------------------------------------

_RELEASE_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def parse_release(value: str | None) -> tuple[int, int, int] | None:
    """`"v0.41.1-beta"` -> `(0, 41, 1)`. Returns None for anything unreadable.

    `applire._version.__version__` is `"unknown"` when the package metadata is
    missing (a source checkout that was never `pip install -e`'d), and a
    comparison against "unknown" must produce *no notice*, never a wrong one.
    """
    if not value:
        return None
    match = _RELEASE_RE.search(value)
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def current_environment(env_file: str = ".env") -> dict[str, str]:
    """What this operator has actually set — `os.environ` PLUS the `.env` file.

    `Settings` reads `.env` through pydantic-settings, which does **not** export
    those values into `os.environ`. Asking `os.environ` alone would therefore
    report every variable an operator set in their `.env` as *unset*, and the
    version-jump notice would tell them to configure things they had configured
    — the loudest possible way for this feature to be wrong.

    `os.environ` wins where both carry a key, matching pydantic-settings'
    precedence.
    """
    import os

    merged: dict[str, str] = {}
    try:
        from dotenv import dotenv_values

        for key, value in dotenv_values(env_file).items():
            if value is not None:
                merged[key] = value
    except Exception:  # pragma: no cover - dotenv missing or unreadable file
        pass
    merged.update(os.environ)
    return merged


def compute_upgrade_notice(
    *,
    last_seen: str | None,
    running: str,
    environ: dict[str, str],
) -> dict | None:
    """The version-jump notice, or None when there is nothing to report.

    `unset[]`  — introduced after `last_seen` and NOT set in this environment:
                 the operator inherits a new default without being asked.
    `re_meant[]` — semantics changed after `last_seen` and the variable IS set:
                 the operator's own value now means something else.

    A re-meant variable that is *unset* is deliberately absent from both lists:
    an unset variable carries no operator intent to break. (ADR-087 cl. 6.)
    """
    from_version = parse_release(last_seen)
    to_version = parse_release(running)
    if from_version is None or to_version is None:
        return None
    if to_version <= from_version:
        return None

    unset: list[dict] = []
    re_meant: list[dict] = []
    for entry in all_settings():
        introduced = parse_release(entry.introduced_in)
        changed = parse_release(entry.semantics_changed_in)
        is_set = bool(environ.get(entry.env_var, "").strip())
        if introduced is not None and introduced > from_version and not is_set:
            unset.append(
                {
                    "env_var": entry.env_var,
                    "introduced_in": entry.introduced_in,
                    "default": entry.default,
                    "description": _first_line(entry.description),
                }
            )
        elif changed is not None and changed > from_version and is_set:
            re_meant.append(
                {
                    "env_var": entry.env_var,
                    "semantics_changed_in": entry.semantics_changed_in,
                    "default": entry.default,
                    "description": _first_line(entry.description),
                }
            )

    if not unset and not re_meant:
        return None
    return {
        "from": last_seen,
        "to": running,
        "unset": unset,
        "re_meant": re_meant,
    }


def _first_line(text: str) -> str:
    for line in text.strip().splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return ""


def format_upgrade_notice_log(notice: dict) -> str:
    """The multi-line WARNING block written to the log at startup."""
    lines = [
        "Applire was last started as %s and is now running %s."
        % (notice["from"], notice["to"]),
    ]
    if notice["unset"]:
        lines.append(
            "  Settings introduced since then that your environment does NOT set "
            "(the new default applies):"
        )
        for item in notice["unset"]:
            lines.append(
                "    %s  (since %s, default %s) — %s"
                % (
                    item["env_var"],
                    item["introduced_in"],
                    item["default"] or "empty",
                    item["description"],
                )
            )
    if notice["re_meant"]:
        lines.append(
            "  Settings you DO set whose meaning changed since then "
            "(your value now does something else):"
        )
        for item in notice["re_meant"]:
            lines.append(
                "    %s  (changed in %s) — %s"
                % (
                    item["env_var"],
                    item["semantics_changed_in"],
                    item["description"],
                )
            )
    lines.append(
        "  See the CHANGELOG's 'Upgrade notes' and docs/SELF-HOSTING.md. "
        "An administrator dismisses this on the dashboard (or with an API token: "
        "curl -XPOST -H 'Authorization: Bearer <token>' "
        "http://localhost/api/settings/upgrade-notice/dismiss)."
    )
    return "\n".join(lines)


# ==========================================================================
# The entries
# ==========================================================================

# ---- Database ------------------------------------------------------------

_register_all(
    [
        SettingEntry(
            env_var="DATABASE_URL",
            source="config",
            default="postgresql+asyncpg://applire:applire@postgres:5432/applire",
            section="Database",
            commented=False,
            introduced_in="0.31.0",
            description=(
                "PostgreSQL connection string. Under docker compose the compose file "
                "builds this from POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_DB "
                "below, so change those rather than this line."
            ),
        ),
        SettingEntry(
            env_var="POSTGRES_USER",
            source="compose",
            default="applire",
            section="Database",
            introduced_in="0.42.0",
            description=(
                "Database credentials. The defaults are the values every install has "
                "used so far, so changing nothing changes nothing. On a host where the "
                "database port could ever be reachable, set all three — and remember "
                "that Postgres reads them only when the data volume is FIRST created; "
                "an existing volume keeps its original credentials (docs/SELF-HOSTING.md, "
                "Secrets)."
            ),
        ),
        SettingEntry(
            env_var="POSTGRES_PASSWORD",
            source="compose",
            default="applire",
            section="Database",
            secret=True,
            introduced_in="0.42.0",
            description="Database password — see POSTGRES_USER above.",
        ),
        SettingEntry(
            env_var="POSTGRES_DB",
            source="compose",
            default="applire",
            section="Database",
            introduced_in="0.42.0",
            description="Database name — see POSTGRES_USER above.",
        ),
    ]
)

# ---- LLM provider --------------------------------------------------------

_register_all(
    [
        SettingEntry(
            env_var="LLM_PROVIDER",
            source="config",
            default="mistral",
            section="LLM provider",
            commented=False,
            introduced_in="0.31.0",
            description=(
                "Bring your own key: pick any provider below and supply its key.\n"
                "Your data goes only to the provider you choose. No provider is privileged.\n"
                "\n"
                "The value below is an EXAMPLE, not a recommendation. It decides where your CVs\n"
                "and answers are sent, so choose it deliberately at install time — with whoever\n"
                "the data belongs to — rather than inheriting it:\n"
                "  ollama                        stays on your machine, no key, no cloud\n"
                "  mistral, requesty             stay in the EU (Requesty also routes to\n"
                "                                Claude/GPT/Gemini via their EU deployments)\n"
                "  openrouter, anthropic, openai US-hosted\n"
                "Choosing a model? See docs/llm-models.md (capability floor + recommendations).\n"
                # "choose one:" is not a stylistic choice — `scripts/check_provider_docs_parity.py`
                # anchors on it to prove the shipped template names exactly the providers the
                # factory accepts. The generated template dropped the anchor and the gate went
                # red on the integration branch (found 2026-09-09, WP-P).
                "choose one: mistral | requesty | openrouter | anthropic | openai | ollama"
            ),
        ),
        SettingEntry(
            env_var="MISTRAL_API_KEY",
            source="config",
            default="",
            example="your-mistral-api-key-here",
            section="LLM provider",
            commented=False,
            secret=True,
            introduced_in="0.31.0",
            description="Mistral AI — EU-hosted, strong German proficiency.",
        ),
        SettingEntry(
            env_var="MISTRAL_MODEL",
            source="config",
            default="mistral-small-latest",
            section="LLM provider",
            commented=False,
            introduced_in="0.31.0",
            description=(
                "code default — pick per docs/llm-models.md. Larger Mistral models "
                "(mistral-medium-latest, mistral-large-latest) follow the reconcile and "
                "review prompts more reliably; this line shows what the code uses when "
                "you delete it."
            ),
        ),
        SettingEntry(
            env_var="OPENROUTER_API_KEY",
            source="config",
            default="",
            example="your-openrouter-api-key-here",
            section="LLM provider",
            commented=False,
            secret=True,
            introduced_in="0.31.0",
            description=(
                "OpenRouter — multi-model gateway (set LLM_PROVIDER=openrouter).\n"
                "Bypasses per-provider rate limits. Get a key at https://openrouter.ai/keys"
            ),
        ),
        SettingEntry(
            env_var="OPENROUTER_MODEL",
            source="config",
            default="mistralai/mistral-medium-3-5",
            section="LLM provider",
            commented=False,
            introduced_in="0.31.0",
            description="code default — pick per docs/llm-models.md.",
        ),
        SettingEntry(
            env_var="OPENROUTER_BASE_URL",
            source="config",
            default="",
            section="LLM provider",
            introduced_in="0.31.0",
            description="leave empty to use https://openrouter.ai/api/v1",
        ),
        SettingEntry(
            env_var="OPENROUTER_DISABLE_THINKING",
            source="config",
            default="true",
            section="LLM provider",
            introduced_in="0.31.0",
            description=(
                "Ask every OpenRouter model not to reason (reasoning:{enabled:false}; "
                "default true since 0.43.0 — the configuration the model guide measures). "
                "Set false to let models reason. A per-call override still wins; a model "
                "that refuses it is retried once with reasoning on and the refusal is "
                "remembered for that model until restart — OPENROUTER_REASONING_EFFORT "
                "bounds it there."
            ),
        ),
        SettingEntry(
            env_var="OPENROUTER_REASONING_EFFORT",
            source="config",
            default="",
            section="LLM provider",
            introduced_in="0.37.0",
            description=(
                "low | medium | high — bound reasoning on models that keep it ON. "
                "Reasoning tokens share the max_tokens budget, so an over-thinking model "
                "can burn the budget and truncate the visible answer. Empty = let the "
                "model decide."
            ),
        ),
        SettingEntry(
            env_var="REQUESTY_API_KEY",
            source="config",
            default="",
            example="your-requesty-api-key-here",
            section="LLM provider",
            commented=False,
            secret=True,
            introduced_in="0.37.0",
            description=(
                "Requesty — EU-hosted gateway (Frankfurt, zero-retention), set "
                "LLM_PROVIDER=requesty. Also an EU-resident path to Claude/GPT/Gemini "
                "(Bedrock/Azure/Vertex EU deployments). Get a key at https://app.requesty.ai"
            ),
        ),
        SettingEntry(
            env_var="REQUESTY_MODEL",
            source="config",
            default="mistral/mistral-medium-3-5",
            section="LLM provider",
            commented=False,
            introduced_in="0.37.0",
            description=(
                "For FULL residency pick an EU-region model, "
                "e.g. bedrock/claude-sonnet-4-5-v2@eu-central-1"
            ),
        ),
        SettingEntry(
            env_var="REQUESTY_BASE_URL",
            source="config",
            default="",
            section="LLM provider",
            introduced_in="0.37.0",
            description=(
                "empty = https://router.eu.requesty.ai/v1 (EU); use "
                "https://router.requesty.ai/v1 for the global router"
            ),
        ),
        SettingEntry(
            env_var="REQUESTY_DISABLE_THINKING",
            source="config",
            default="true",
            section="LLM provider",
            introduced_in="0.38.0",
            description=(
                "Ask every Requesty model not to reason (reasoning_effort:\"none\"; default "
                "true since 0.43.0). Set false to let models reason; a per-call override still wins. "
                "A model that refuses \"none\" gets REQUESTY_REASONING_EFFORT instead (or no effort "
                "when unset), remembered for that model until restart."
            ),
        ),
        SettingEntry(
            env_var="REQUESTY_REASONING_EFFORT",
            source="config",
            default="",
            section="LLM provider",
            introduced_in="0.38.0",
            description="low | medium | high | max — bound reasoning when it stays on.",
        ),
        SettingEntry(
            env_var="ANTHROPIC_API_KEY",
            source="config",
            default="",
            example="your-anthropic-api-key-here",
            section="LLM provider",
            commented=False,
            secret=True,
            introduced_in="0.37.0",
            description=(
                "Anthropic (Claude) — native Messages API, set LLM_PROVIDER=anthropic.\n"
                "BYO-API-key ONLY: a Claude Pro/Max/Team SUBSCRIPTION cannot be used —\n"
                "Anthropic prohibits subscription auth in third-party apps. Get a key at\n"
                "https://console.anthropic.com\n"
                "US-hosted; for Claude with EU residency use LLM_PROVIDER=requesty instead."
            ),
        ),
        SettingEntry(
            env_var="ANTHROPIC_MODEL",
            source="config",
            default="claude-sonnet-5-5",
            section="LLM provider",
            introduced_in="0.37.0",
            description=(
                "Model ids move fast — take a current one from "
                "https://docs.anthropic.com/en/docs/about-claude/models rather than an "
                "example pinned in this file."
            ),
        ),
        SettingEntry(
            env_var="OPENAI_API_KEY",
            source="config",
            default="",
            example="your-openai-api-key-here",
            section="LLM provider",
            commented=False,
            secret=True,
            introduced_in="0.31.0",
            description=(
                "OpenAI or any OpenAI-compatible server (set LLM_PROVIDER=openai)."
            ),
        ),
        SettingEntry(
            env_var="OPENAI_MODEL",
            source="config",
            default="gpt-4o",
            section="LLM provider",
            introduced_in="0.31.0",
            description="code default.",
        ),
        SettingEntry(
            env_var="OPENAI_BASE_URL",
            source="config",
            default="",
            example="http://host.docker.internal:1234/v1",
            section="LLM provider",
            introduced_in="0.31.0",
            description=(
                "For LM Studio: set this and leave OPENAI_API_KEY as any non-empty "
                "string. Empty = the OpenAI default endpoint."
            ),
        ),
        SettingEntry(
            env_var="OLLAMA_BASE_URL",
            source="config",
            default="http://ollama:11434",
            section="LLM provider",
            commented=False,
            introduced_in="0.31.0",
            description=(
                "Ollama — fully offline (set LLM_PROVIDER=ollama).\n"
                "Start with: docker compose --profile ollama up\n"
                "The server starts EMPTY: pull a model once\n"
                "(docker compose exec ollama ollama pull llama3.2) or set OLLAMA_MODEL to\n"
                "one you pulled; CPU-only inference is slow — raise LLM_TIMEOUT (e.g. 600)."
            ),
        ),
        SettingEntry(
            env_var="OLLAMA_MODEL",
            source="config",
            default="llama3.2",
            section="LLM provider",
            commented=False,
            introduced_in="0.31.0",
            description="The model you pulled into the Ollama container.",
        ),
        SettingEntry(
            env_var="LLM_KEY_MODE",
            source="config",
            default="instance",
            section="LLM provider",
            introduced_in="0.47.0",
            description=(
                "Who pays for model work (ADR-096). `instance` (default): every call runs on\n"
                "the key above, as before. `user`: each person's work runs on the AI provider\n"
                "key they enter under Settings, unless an admin grants them this instance's key\n"
                "(Admin > Users). A person with neither sees a message asking for a key; there\n"
                "is never a silent fallback to the instance key. `user` needs\n"
                "PROVIDER_KEY_SECRET. An admin can switch it in the settings panel."
            ),
        ),
        SettingEntry(
            env_var="PROVIDER_KEY_SECRET",
            source="config",
            default="",
            example="",
            section="LLM provider",
            secret=True,
            introduced_in="0.47.0",
            description=(
                "Encrypts the provider keys people store for LLM_KEY_MODE=user (ADR-096).\n"
                "Generate one with `openssl rand -hex 32`. It lives ONLY here: never in the\n"
                "database, never in a backup archive, so a stolen database dump decrypts no\n"
                "key. Keep a second copy in your password manager. Lost = every stored key\n"
                "reads as unset and people enter theirs again; nothing else is affected."
            ),
        ),
        SettingEntry(
            env_var="ALLOWANCE_POLICY",
            source="config",
            default="none",
            section="LLM provider",
            introduced_in="0.47.0",
            # Phase 2 makes `allowance` a behaviour: set semantics_changed_in to the
            # release that ships it, in the release commit (labels never run ahead).
            description=(
                "Limits on model work paid by this instance (ADR-096). `none` (default):\n"
                "no limit, nothing is counted. `allowance`: each person gets a monthly\n"
                "number of applications and CV imports (calendar month, Europe/Berlin;\n"
                "unused ones expire), and the instance stops new AI work for the day once\n"
                "ALLOWANCE_TOKENS_PER_DAY is reached. Needs EMBEDDING_PROVIDER=noop.\n"
                "Any other value behaves as `none` and logs a warning at start."
            ),
        ),
        SettingEntry(
            env_var="ALLOWANCE_APPLICATIONS_PER_MONTH",
            source="config",
            default="10",
            section="LLM provider",
            introduced_in="0.47.0",
            description=(
                "ALLOWANCE_POLICY=allowance: applications per person per month. An\n"
                "application counts once, at its first generated document; revising and\n"
                "regenerating it is included."
            ),
        ),
        SettingEntry(
            env_var="ALLOWANCE_IMPORTS_PER_MONTH",
            source="config",
            default="3",
            section="LLM provider",
            introduced_in="0.47.0",
            description="ALLOWANCE_POLICY=allowance: CV imports per person per month.",
        ),
        SettingEntry(
            env_var="ALLOWANCE_TOKENS_PER_DAY",
            source="config",
            default="10000000",
            section="LLM provider",
            introduced_in="0.47.0",
            description=(
                "ALLOWANCE_POLICY=allowance: tokens this instance pays for per day, all\n"
                "people together (a cost alarm, not a bill: work already started finishes,\n"
                "so the day's total can go somewhat above it). Must be above 0."
            ),
        ),
    ]
)

# ---- LLM behaviour -------------------------------------------------------

_register_all(
    [
        SettingEntry(
            env_var="LLM_TIMEOUT",
            source="config",
            default="120",
            example="180",
            section="LLM behaviour",
            commented=False,
            introduced_in="0.31.0",
            description=(
                "Seconds. Raise for thinking/reasoning models (Qwen3, o3, DeepSeek-R1 "
                "etc.) — code default 120. Keep it BELOW the reverse proxy's read "
                "timeout (300 s, baked into the applire-nginx image) or the proxy cuts "
                "the connection first and the operator sees a 504 instead of the real "
                "error."
            ),
        ),
        SettingEntry(
            env_var="LLM_STRUCTURED_OUTPUT",
            source="config",
            default="auto",
            section="LLM behaviour",
            introduced_in="0.42.0",
            description=(
                "auto | off. ON by default. 'auto' hands your model the reconciler's "
                "operation vocabulary as a JSON schema instead of only describing "
                "it in prose, on the one call that writes your vault. It costs about "
                "2,300 extra input tokens per interview turn and helps a model that "
                "drops a required field or mangles an operation name — measured, one "
                "model's station coverage on a one-employer answer went from 0.10 to "
                "1.00. An endpoint that does not support schemas rejects it once and "
                "the instance falls back to plain JSON mode for the rest of that "
                "process; the turn it happens on still completes. Set 'off' to save "
                "the input tokens."
            ),
        ),
        SettingEntry(
            env_var="LLM_MAX_OUTPUT_TOKENS",
            source="config",
            default="0",
            section="LLM behaviour",
            introduced_in="0.37.0",
            description=(
                "Operator-declared hard output cap for the chosen model, in tokens. "
                "0 = unset (no known cap). When set, every requested max_tokens is "
                "clamped to it, so a capped model is never asked for more than it can "
                "emit (ADR-047 §2). Optional: segmentation already handles capped "
                "models without metadata."
            ),
        ),
        SettingEntry(
            env_var="LLM_DEBUG_LOG",
            source="config",
            default="false",
            section="LLM behaviour",
            introduced_in="0.37.0",
            semantics_changed_in="0.47.0",
            in_env_example=False,
            description=(
                "No longer a switch: the LLM call log is written only at LOG_LEVEL=DEBUG.\n"
                "Still read so that LLM_DEBUG_LOG=true beside a higher level is named\n"
                "in a startup WARNING (it logs nothing). Delete the line."
            ),
        ),
        SettingEntry(
            env_var="LLM_DEBUG_LOG_DIR",
            source="config",
            default="logs/llm",
            section="LLM behaviour",
            introduced_in="0.37.0",
            description=(
                "Where the LLM call log lands at LOG_LEVEL=DEBUG, relative to the backend's\n"
                "workdir: <dir>/<date>.jsonl, one JSON line per call (stage, model, system,\n"
                "prompt, params, response, latency, user_id). In docker-compose.yml it is on\n"
                "the applire_logs volume, which scripts/backup.sh does not archive."
            ),
        ),
        SettingEntry(
            env_var="EMBEDDING_PROVIDER",
            source="config",
            default="noop",
            section="LLM behaviour",
            introduced_in="0.31.0",
            description=(
                "Embeddings for the job-match score. 'noop' (the default) skips them "
                "and the match score falls back to its LLM half."
            ),
        ),
        SettingEntry(
            env_var="EMBEDDING_MODEL",
            source="config",
            default="",
            section="LLM behaviour",
            introduced_in="0.31.0",
            description="Empty = the embedding provider's own default.",
        ),
    ]
)

# ---- Operations ----------------------------------------------------------

_register_all(
    [
        SettingEntry(
            env_var="LOG_LEVEL",
            source="config",
            default="INFO",
            section="Operations",
            introduced_in="0.31.0",
            semantics_changed_in="0.47.0",
            description=(
                "DEBUG | INFO | WARNING | ERROR — applied to every applire.* logger.\n"
                "The ONE switch for content: at INFO and above the log carries ids, counts\n"
                "and check names only. DEBUG also writes what people enter, the generated\n"
                "texts and every AI request and reply, to CONTENT_LOG_DIR and\n"
                "LLM_DEBUG_LOG_DIR (each line with the user id, never to the container\n"
                "output), asks every person for consent first (LOG_CONSENT_*), and warns\n"
                "at every startup. Use DEBUG only on a test instance or while debugging.\n"
                "LOG_LEVEL does not reach nginx: the proxy logs critical errors only, at\n"
                "every level (SELF-HOSTING §11 for diagnosing a 502/504)."
            ),
        ),
        SettingEntry(
            env_var="CONTENT_LOG_DIR",
            source="config",
            default="logs/content",
            section="Operations",
            introduced_in="0.47.0",
            description=(
                "Where the application's content lines land at LOG_LEVEL=DEBUG, relative to\n"
                "the backend's workdir: <dir>/<date>.jsonl, one JSON line per record with\n"
                "the user id. On the applire_logs volume, not in backups."
            ),
        ),
        SettingEntry(
            env_var="CONTENT_LOG_RETENTION_DAYS",
            source="config",
            default="0",
            example="30",
            section="Operations",
            introduced_in="0.47.0",
            description=(
                "Age limit for both content logs (CONTENT_LOG_DIR and LLM_DEBUG_LOG_DIR), in\n"
                "days: the daily retention run deletes every line before it is older than\n"
                "this. 0 = unlimited. A whole number, 0 or more; any other value stops the\n"
                "start. Set it on any instance that holds other people's data; the consent\n"
                "text names it."
            ),
        ),
        SettingEntry(
            env_var="LOG_CONSENT_OPERATOR_NAME",
            source="config",
            default="",
            section="Operations",
            introduced_in="0.47.0",
            description=(
                "Named in the logging consent text (shown only at LOG_LEVEL=DEBUG):\n"
                "the person or organisation that runs this instance and reads the logs.\n"
                "Unset at DEBUG: a startup WARNING, and the text says 'not set by the operator'."
            ),
        ),
        SettingEntry(
            env_var="LOG_CONSENT_CONTACT_EMAIL",
            source="config",
            default="",
            section="Operations",
            introduced_in="0.47.0",
            description=(
                "Named in the logging consent text (shown only at LOG_LEVEL=DEBUG):\n"
                "the address for questions and for withdrawing by e-mail.\n"
                "Unset at DEBUG: a startup WARNING, and the text says 'not set by the operator'."
            ),
        ),
        SettingEntry(
            env_var="LOG_CONSENT_ASSISTANT_PROVIDER",
            source="config",
            default="",
            section="Operations",
            introduced_in="0.47.0",
            description=(
                "Named in the logging consent text (shown only at LOG_LEVEL=DEBUG):\n"
                "the provider of the AI assistants that read log excerpts on the operator's behalf (company and country).\n"
                "Unset at DEBUG: a startup WARNING, and the text says 'not set by the operator'."
            ),
        ),
        SettingEntry(
            env_var="LOG_CONSENT_LOG_HOST",
            source="config",
            default="",
            section="Operations",
            introduced_in="0.47.0",
            description=(
                "Named in the logging consent text (shown only at LOG_LEVEL=DEBUG):\n"
                "where the logs are stored (the hosting company and its country).\n"
                "Unset at DEBUG: a startup WARNING, and the text says 'not set by the operator'."
            ),
        ),
        SettingEntry(
            env_var="LOG_CONSENT_MODEL_PROVIDER",
            source="config",
            default="",
            section="Operations",
            introduced_in="0.47.0",
            description=(
                "Named in the logging consent text (shown only at LOG_LEVEL=DEBUG):\n"
                "the AI model provider this instance generates with.\n"
                "Unset at DEBUG: a startup WARNING, and the text says 'not set by the operator'."
            ),
        ),
        SettingEntry(
            env_var="NOTICE_AUTO_DISMISS_SECONDS",
            source="config",
            default="30",
            section="Operations",
            introduced_in="0.42.0",
            description=(
                "Seconds after which an unattended in-app notice pop-up hides itself.\n"
                "0 = never; the reader closes it. Raise it for a shared screen or for "
                "anyone who needs longer to read — it applies to the whole instance, not "
                "per user, and is served read-only on GET /api/settings."
            ),
        ),
        SettingEntry(
            env_var="APPLIRE_TOPOLOGY",
            source="config",
            default="production",
            section="Operations",
            introduced_in="0.42.0",
            description=(
                "Which compose topology this instance runs — set by the compose files, "
                "never by hand.\n"
                "'production' (docker-compose.yml alone — nginx on :80 is the only "
                "published port) or 'dev' (docker-compose.override.yml is also applied — "
                "builds from source, hot-reload backend, and 3000/8001/5433 published).\n"
                "The override file sets it; leaving it unset is what makes 'production' "
                "true. A 'dev' value logs a WARNING at startup and appears at GET /api/ops/health "
                "— running a clone with a plain `docker compose up` silently applies the "
                "override, which is a debugging topology."
            ),
        ),
    ]
)

# ---- Retention (GDPR) ----------------------------------------------------

_register_all(
    [
        SettingEntry(
            env_var="GENERATED_DOCUMENTS_TTL_DAYS",
            source="constants",
            default="90",
            section="Retention (GDPR)",
            introduced_in="0.31.0",
            description=(
                "GDPR retention TTLs, in DAYS, enforced by the retention worker once a\n"
                "day (ADR-005). Deletion is irreversible — read docs/SELF-HOSTING.md\n"
                "before changing one.\n"
                "Generated CVs and cover letters, counted from the application's last\n"
                "activity."
            ),
        ),
        SettingEntry(
            env_var="CANCELLED_APPLICATION_TTL_DAYS",
            source="constants",
            default="7",
            section="Retention (GDPR)",
            introduced_in="0.38.0",
            description=(
                "Grace window after an application is cancelled. Its documents "
                "(including submitted pins) are purged after this regardless of "
                "GENERATED_DOCUMENTS_TTL_DAYS. 0 disables the short clock."
            ),
        ),
        SettingEntry(
            env_var="INTERVIEW_SESSION_TTL_DAYS",
            source="constants",
            default="30",
            section="Retention (GDPR)",
            introduced_in="0.31.0",
            description="Interview transcripts, counted from the last message.",
        ),
        SettingEntry(
            env_var="UPLOAD_TTL_DAYS",
            source="constants",
            default="7",
            section="Retention (GDPR)",
            introduced_in="0.31.0",
            description=(
                "Uploaded CV files. The extracted content lives on in the profile; "
                "the file itself is deleted."
            ),
        ),
        SettingEntry(
            env_var="PROFILE_INACTIVITY_TTL_DAYS",
            source="constants",
            default="730",
            section="Retention (GDPR)",
            introduced_in="0.31.0",
            description=(
                "The whole profile, after this long without activity. Two years by "
                "default. This is the vault — the candidate's career record."
            ),
        ),
        SettingEntry(
            env_var="ORPHAN_FILE_GRACE_HOURS",
            source="constants",
            default="1",
            section="Retention (GDPR)",
            introduced_in="0.38.0",
            description=(
                "The orphan-file scan skips files younger than this: an upload is "
                "written before its database row is committed, so a young unreferenced "
                "file may be an upload in flight rather than an orphan."
            ),
        ),
    ]
)

# ---- Storage and uploads -------------------------------------------------

_register_all(
    [
        SettingEntry(
            env_var="UPLOAD_DIR",
            source="config",
            default="./data/uploads",
            section="Storage and uploads",
            introduced_in="0.31.0",
            description=(
                "Where uploaded CVs and profile photos are written inside the backend "
                "container. The compose file mounts the applire_uploads volume here — "
                "if you change this, change the volume mount too, or every uploaded file "
                "is lost on the next `docker compose pull`."
            ),
        ),
        SettingEntry(
            env_var="STORAGE_BACKEND",
            source="config",
            default="local",
            section="Storage and uploads",
            introduced_in="0.31.0",
            description="'local' is the only Community backend.",
        ),
        SettingEntry(
            env_var="OCR_BACKEND",
            source="config",
            default="mistral_vision",
            section="Storage and uploads",
            introduced_in="0.31.0",
            description=(
                "How a scanned or image-only PDF is read. 'mistral_vision' needs a "
                "Mistral key even when LLM_PROVIDER is something else."
            ),
        ),
        SettingEntry(
            env_var="STATIC_DIR",
            source="config",
            default="<backend>/data/static",
            section="Storage and uploads",
            introduced_in="0.36.0",
            description=(
                "Absolute path to the static-asset directory (CV template thumbnails). "
                "Empty = the package-relative default, which is what the image ships. "
                "Set only if you serve those assets from elsewhere."
            ),
        ),
    ]
)

# ---- Network and access --------------------------------------------------

_register_all(
    [
        SettingEntry(
            env_var="AUTH_PROVIDER",
            source="config",
            default="local",
            example="local",
            section="Network and access",
            commented=False,
            introduced_in="0.31.0",
            semantics_changed_in="0.43.0",
            description=(
                "Sign-in provider. `local` = built-in accounts; the old value `none` now also means `local`.\n"
                "Login is always on (ADR-091): every person signs in with an email and a\n"
                "password, or with your identity provider when OIDC_ISSUER is set. If your\n"
                ".env still says AUTH_PROVIDER=none you can delete that line. On the first\n"
                "start the backend log prints a one-time SETUP code — open /setup and enter it."
            ),
        ),
        SettingEntry(
            env_var="AUTH_HARNESS",
            source="config",
            default="false",
            section="Network and access",
            introduced_in="0.43.0",
            in_env_example=False,
            description=(
                "Test harness only (ADR-091 cl. 3): answers every request as the\n"
                "administrator without login. Refused at startup unless no account has a\n"
                "credential and the database is a test database (SQLite in-memory, or a\n"
                "Postgres name ending in _ci/_test that held no profile at boot)."
            ),
            notes="Withheld from .env.example: it has no operator audience.",
        ),
        SettingEntry(
            env_var="COOKIE_SECURE",
            source="config",
            default="false",
            section="Network and access",
            commented=False,
            introduced_in="0.43.0",
            description=(
                "Mark the sign-in cookie Secure (sent over https only). Leave false on a\n"
                "plain-http LAN install — browsers drop Secure cookies there and nobody\n"
                "could sign in. Set true as soon as Applire is served over https."
            ),
        ),
        SettingEntry(
            env_var="OIDC_ISSUER",
            source="config",
            default="",
            section="Network and access",
            introduced_in="0.43.0",
            example="https://auth.example.org",
            description=(
                "Optional single sign-on: your identity provider's issuer URL (https;\n"
                "only localhost may use http). Empty = password sign-in only. Requires\n"
                "OIDC_CLIENT_ID, OIDC_CLIENT_SECRET and APPLIRE_BASE_URL (the redirect URI\n"
                "is <APPLIRE_BASE_URL>/api/auth/oidc/callback)."
            ),
        ),
        SettingEntry(
            env_var="OIDC_CLIENT_ID",
            source="config",
            default="",
            section="Network and access",
            introduced_in="0.43.0",
            description="Client id of the Applire application at your identity provider.",
        ),
        SettingEntry(
            env_var="OIDC_CLIENT_SECRET",
            source="config",
            default="",
            section="Network and access",
            introduced_in="0.43.0",
            secret=True,
            description="Client secret — required when OIDC_ISSUER is set.",
        ),
        SettingEntry(
            env_var="OIDC_SCOPES",
            source="config",
            default="openid email profile",
            section="Network and access",
            introduced_in="0.43.0",
            in_env_example=False,
            description="Scopes requested at the identity provider.",
            notes="Withheld: the default is what every IdP needs.",
        ),
        SettingEntry(
            env_var="OIDC_BUTTON_LABEL",
            source="config",
            default="Single sign-on",
            section="Network and access",
            introduced_in="0.43.0",
            description=(
                "Label of the sign-in button, shown as \"Sign in with <label>\"."
            ),
        ),
        SettingEntry(
            env_var="SMTP_HOST",
            source="config",
            default="",
            section="Network and access",
            introduced_in="0.43.0",
            example="smtp.example.org",
            description=(
                "Optional outgoing mail for invitations and \"forgot password\". Empty =\n"
                "no mail: the administrator hands over invite and reset links instead.\n"
                "Mail REQUIRES APPLIRE_BASE_URL: mailed links are built only from it, so\n"
                "with SMTP set and APPLIRE_BASE_URL left unset no mail is sent (MD-32)."
            ),
        ),
        SettingEntry(
            env_var="SMTP_PORT",
            source="config",
            default="587",
            section="Network and access",
            introduced_in="0.43.0",
            description="SMTP port (587 for STARTTLS, 465 for TLS).",
        ),
        SettingEntry(
            env_var="SMTP_USERNAME",
            source="config",
            default="",
            section="Network and access",
            introduced_in="0.43.0",
            description="SMTP login, if your server needs one.",
        ),
        SettingEntry(
            env_var="SMTP_PASSWORD",
            source="config",
            default="",
            section="Network and access",
            introduced_in="0.43.0",
            secret=True,
            description="SMTP password.",
        ),
        SettingEntry(
            env_var="SMTP_FROM",
            source="config",
            default="",
            section="Network and access",
            introduced_in="0.43.0",
            example="applire@example.org",
            description="Sender address of invitation and reset mails.",
        ),
        SettingEntry(
            env_var="SMTP_SECURITY",
            source="config",
            default="starttls",
            section="Network and access",
            introduced_in="0.43.0",
            description="starttls | tls | none.",
        ),
        SettingEntry(
            env_var="LEGAL_IMPRINT_URL",
            source="config",
            default="",
            section="Network and access",
            introduced_in="0.47.2",
            example="https://example.org/imprint",
            description=(
                "Optional link to the operator's imprint (Impressum), shown in the footer of\n"
                "every page. Must be an absolute https:// URL; any other value shows no link\n"
                "and is named in the startup log. Applire hosts no legal text itself."
            ),
        ),
        SettingEntry(
            env_var="LEGAL_PRIVACY_URL",
            source="config",
            default="",
            section="Network and access",
            introduced_in="0.47.2",
            example="https://example.org/privacy",
            description=(
                "Optional link to the operator's privacy notice, shown in the footer of every\n"
                "page and next to the photo consent. Must be an absolute https:// URL; any\n"
                "other value shows no link and is named in the startup log."
            ),
        ),
        SettingEntry(
            env_var="APPLIRE_AGENT_TOKEN",
            source="config",
            default="",
            section="Network and access",
            introduced_in="0.43.0",
            secret=True,
            in_env_example=False,
            description=(
                "The MCP stdio process's agent token (Settings → Tokens). Set in your MCP\n"
                "client's env, never in the server's .env."
            ),
            notes="Withheld: it belongs to the MCP client config, not the instance.",
        ),
        SettingEntry(
            env_var="SCRAPER_FETCH_LINKEDIN_GUEST_PAGES",
            source="config",
            default="true",
            section="Network and access",
            introduced_in="0.43.0",
            description=(
                "Fetch LinkedIn's public guest posting pages when a job URL is given.\n"
                "false = a LinkedIn URL is refused with the paste-the-text message at the web\n"
                "and the agent door. The legal exposure of the fetch is yours to accept.\n"
                "An admin can override it in the settings panel."
            ),
        ),
        SettingEntry(
            env_var="CORS_ORIGINS",
            source="config",
            default="*",
            section="Network and access",
            introduced_in="0.31.0",
            description=(
                "Comma-separated list of origins allowed to call the API from another site.\n"
                "The browser app is same-origin and needs nothing here; sign-in cookies are\n"
                "never sent cross-origin (no credentials are allowed). Narrow it, e.g.\n"
                "CORS_ORIGINS=https://app.example.com, if you run another web app against the API."
            ),
        ),
        SettingEntry(
            env_var="APPLIRE_TRUSTED_PROXY",
            source="compose",
            default="",
            section="Network and access",
            introduced_in="0.43.0",
            description=(
                "Only behind your own TLS proxy: its address (IP or CIDR, comma-separated),\n"
                "so Applire's nginx takes the client address for the login throttle from\n"
                "that proxy's X-Forwarded-For. Empty = trust nobody (the default; a direct\n"
                "install needs nothing here). An invalid value stops nginx at start (MD-33)."
            ),
        ),
        SettingEntry(
            env_var="APPLIRE_HTTP_PORT",
            source="compose",
            default="80",
            section="Network and access",
            introduced_in="0.45.0",
            description=(
                "The host port Applire answers on (nginx inside listens on 80). Change it\n"
                "only when port 80 is already taken on this machine, e.g. 8080 — then open\n"
                "http://<host>:8080 and include the port in APPLIRE_BASE_URL."
            ),
        ),
        SettingEntry(
            env_var="APPLIRE_BASE_URL",
            source="config",
            default="http://localhost",
            section="Network and access",
            introduced_in="0.31.0",
            semantics_changed_in="0.43.0",
            description=(
                "The address people open Applire on, as scheme://host[:port] — e.g.\n"
                "http://192.168.1.5 or https://applire.example.org. Unset, document links\n"
                "for agents (html_url / pdf_url) point at http://localhost, which is right\n"
                "only when the agent runs on this server. Set it, and:\n"
                "- invitation and reset mails can be sent (with SMTP_HOST). They are built\n"
                "  ONLY from this value, so unset = no mail, even with SMTP configured;\n"
                "- sign-ins are accepted only for this host name and localhost, so set it\n"
                "  to the one address everyone uses;\n"
                "- OIDC can be turned on (it requires it).\n"
                "\"Unset\" means the line is absent or empty. Writing the default out\n"
                "(APPLIRE_BASE_URL=http://localhost) counts as set."
            ),
        ),
        SettingEntry(
            env_var="MCP_TRANSPORT",
            source="config",
            default="stdio",
            section="Network and access",
            introduced_in="0.31.0",
            description=(
                "Transport for `python -m applire.mcp`. 'stdio' is its only transport;\n"
                "the remote door is MCP_HTTP_ENABLED, served by the backend itself."
            ),
        ),
        SettingEntry(
            env_var="MCP_HTTP_ENABLED",
            source="config",
            default="false",
            section="Network and access",
            introduced_in="0.47.0",
            description=(
                "The remote agent door (ADR-106): AI clients such as Claude Desktop reach\n"
                "Applire's agent tools at <APPLIRE_BASE_URL>/mcp with a personal agent\n"
                "token (Settings → Tokens) as 'Authorization: Bearer apl_…'. Off by default.\n"
                "Served only when APPLIRE_BASE_URL is set to an https address (http only\n"
                "for localhost); otherwise Applire starts without the door and says why.\n"
                "What an agent reads goes to that AI client's vendor."
            ),
        ),
        SettingEntry(
            env_var="MCP_HTTP_MAX_INFLIGHT",
            source="config",
            default="3",
            section="Network and access",
            introduced_in="0.47.0",
            description=(
                "With MCP_HTTP_ENABLED: how many /mcp calls one person may have running\n"
                "at once. A call above it is refused and can be sent again."
            ),
        ),
        SettingEntry(
            env_var="NEXT_PUBLIC_API_URL",
            source="frontend",
            default="",
            example="http://localhost:8001",
            section="Network and access",
            introduced_in="0.31.0",
            description=(
                "Frontend API URL.\n"
                "docker compose: leave this EMPTY — the nginx service at :80 routes\n"
                "/api/* to the backend and the browser uses relative paths.\n"
                "standalone (npm run dev outside Docker): set it to http://localhost:8001\n"
                "so the frontend talks to the backend directly."
            ),
        ),
    ]
)

# ---- Advanced tuning -----------------------------------------------------
#
# Everything below is read by `constants.py` and was, until ADR-087, readable
# and undeclared: nothing told the operator these existed, what unit they were
# in, or what they defaulted to (JF-O-4.2). They are here because "declared"
# and "recommended" are different things — leave them alone unless a real run
# gives you a reason.

_register_all(
    [
        SettingEntry(
            env_var="INTERVIEW_MAX_QUESTIONS_TARGETED",
            source="config",
            default="30",
            section="Advanced tuning",
            introduced_in="0.38.0",
            semantics_changed_in="0.41.0",
            description=(
                "Interview question-count CAP for a targeted (MODE A) interview.\n"
                "CHANGED IN 0.41.0 (ADR-080): this is a CAP, not the budget. A session's\n"
                "budget is now derived from its own gap plan —\n"
                "INTERVIEW_MAX_QUESTIONS_PER_GAP x (gaps to work through) + 2 — and this\n"
                "value is applied afterwards as an upper bound. Previously it WAS the\n"
                "budget. Setting it BELOW the derived budget truncates interviews on\n"
                "gap-rich jobs: the candidate is told the question limit was reached, with\n"
                "real gaps left unasked. Leave unset unless you need to bound cost."
            ),
        ),
        SettingEntry(
            env_var="INTERVIEW_MAX_QUESTIONS_GUIDED",
            source="config",
            default="30",
            section="Advanced tuning",
            introduced_in="0.38.0",
            semantics_changed_in="0.41.0",
            description=(
                "The same cap for a guided (MODE B) interview. Same 0.41.0 change of "
                "meaning as INTERVIEW_MAX_QUESTIONS_TARGETED above."
            ),
        ),
        SettingEntry(
            env_var="INTERVIEW_MAX_QUESTIONS_PER_GAP",
            source="constants",
            default="2",
            section="Advanced tuning",
            introduced_in="0.31.0",
            description=(
                "Questions a single gap may consume (its question plus a follow-up or "
                "denial probe). Also the multiplier in the ADR-080 budget derivation, so "
                "raising it lengthens interviews twice over."
            ),
        ),
        SettingEntry(
            env_var="INTERVIEW_QUESTION_LANG_REVIEW_MAX_RETRIES",
            source="constants",
            default="1",
            section="Advanced tuning",
            introduced_in="0.36.0",
            description=(
                "Retries for the interview question's output-language review (ADR-038). "
                "0 disables it and leaves the language directive alone to do the job."
            ),
        ),
        SettingEntry(
            env_var="BULLET_REPLACE_REVIEW_MAX_RETRIES",
            source="constants",
            default="2",
            section="Advanced tuning",
            introduced_in="0.47.0",
            description=(
                "Interview bullet replace — revisions the author may make to a merged bullet "
                "after a finding before the person is shown the new bullet as written. "
                "0 = one draft, no revision."
            ),
        ),
        SettingEntry(
            env_var="LLM_REVIEW_MAX_RETRIES",
            source="constants",
            default="2",
            section="Advanced tuning",
            introduced_in="0.31.0",
            description=(
                "LLM review layer — max generator retries per reviewed step (ADR-021). "
                "0 disables the review layer entirely, which also disables both terminal "
                "reviews. Raising it multiplies provider calls."
            ),
        ),
        SettingEntry(
            env_var="CV_TERMINAL_REVIEW_MAX_RETRIES",
            source="constants",
            default="1",
            section="Advanced tuning",
            introduced_in="0.39.0",
            description=(
                "Retries in the CV's TERMINAL review round, over the composed document "
                "(ADR-076 cl. 3). Deliberately tighter than LLM_REVIEW_MAX_RETRIES."
            ),
        ),
        SettingEntry(
            env_var="CV_TERMINAL_REENTRY_MAX",
            source="constants",
            default="1",
            section="Advanced tuning",
            introduced_in="0.39.0",
            description=(
                "How often a post-verdict change may re-enter the CV's terminal review "
                "before the document ships with the gap logged."
            ),
        ),
        SettingEntry(
            env_var="LETTER_TERMINAL_REVIEW_MAX_RETRIES",
            source="constants",
            default="1",
            section="Advanced tuning",
            introduced_in="0.39.0",
            description="The cover letter's twin of CV_TERMINAL_REVIEW_MAX_RETRIES.",
        ),
        SettingEntry(
            env_var="LETTER_TERMINAL_REENTRY_MAX",
            source="constants",
            default="1",
            section="Advanced tuning",
            introduced_in="0.39.0",
            description="The cover letter's twin of CV_TERMINAL_REENTRY_MAX.",
        ),
        SettingEntry(
            env_var="LETTER_PIPELINE",
            source="constants",
            default="v2",
            section="Advanced tuning",
            introduced_in="0.44.0",
            description=(
                "v2 | v1. The cover-letter generation pipeline (ADR-094 clause L: the model "
                "writes, code checks). v2 is the default; set v1 to go back to the 0.43 "
                "letter pipeline while it is still shipped."
            ),
            notes="WP-W2, Hazelnut build 1; default flipped by ruling W3-7 (US368 gate re-run 5c2f056b).",
        ),
        SettingEntry(
            env_var="CV_LANGUAGE_REVIEW_MAX_RETRIES",
            source="constants",
            default="2",
            section="Advanced tuning",
            introduced_in="0.37.0",
            description=(
                "Retries for the generated document's output-language review (ADR-038). "
                "2, not 1: the language pass is the last writer in the pipeline and "
                "carries the coverage gate, so its own output has to be reviewable."
            ),
        ),
        SettingEntry(
            env_var="PROMPT_CONTEXT",
            source="constants",
            default="c",
            section="Advanced tuning",
            introduced_in="0.44.0",
            description=(
                "c | a | b | off. v2 pipelines only (the default; under CV_PIPELINE=v1 or "
                "LETTER_PIPELINE=v1 every prompt is unchanged). The context every generation and review "
                "prompt carries (E068 US370): c = the pipeline preamble plus an analysis field the model "
                "fills first, which is removed before anything is stored or shown; a = the "
                "preamble alone; b = the preamble plus a primer turn; off = the prompts "
                "without it. Set off if a small local model keeps returning broken JSON."
            ),
            notes="Hazelnut W3, rulings W3-6 = B and R-10 (v2 only). Read at call time by prompts/preamble.site_arm().",
        ),
        SettingEntry(
            env_var="CV_PIPELINE",
            source="constants",
            default="v2",
            section="Advanced tuning",
            introduced_in="0.44.0",
            description=(
                "v2 | v1. The CV generation pipeline (E068 / ADR-094: the model writes, "
                "code checks). v2 is the default; set v1 to go back to the 0.43 CV "
                "pipeline while it is still shipped."
            ),
            notes="Hazelnut W1; default flipped by ruling W3-7 (US368 gate re-run 5c2f056b). Read at call time by services/cv_v2.cv_pipeline().",
        ),
        SettingEntry(
            env_var="CRITIC_ENABLED",
            source="constants",
            default="true",
            section="Advanced tuning",
            introduced_in="0.39.0",
            description=(
                "The outcome critic's cross-document coherence pass (ADR-060). "
                "Default ON; set false to save one provider call per application."
            ),
        ),
        SettingEntry(
            env_var="CRITIC_MAX_ROUNDS",
            source="constants",
            default="1",
            section="Advanced tuning",
            introduced_in="0.39.0",
            description=(
                "Retry budget for the critic's single judgement call on malformed "
                "output. The critic never asks the writer to try again."
            ),
        ),
        SettingEntry(
            env_var="LETTER_BODY_MIN_WORDS",
            source="config",
            default="",
            section="LLM behaviour",
            # relabel to the release that ships (release commit)
            introduced_in="0.47.0",
            description=(
                "The cover letter body's lower bound in words (50-1000; empty = the region\n"
                "norm, 200 for DACH). The writer is told the range; a body below it is a\n"
                "non-blocking point of the final review, never a rewrite and never a hold.\n"
                "Must be below LETTER_BODY_MAX_WORDS. Changeable on the admin settings panel."
            ),
            notes="ADR-104 cl. 7 item 1, founder rulings SG-24 and SG-25 (family 1, length).",
        ),
        SettingEntry(
            env_var="LETTER_BODY_MAX_WORDS",
            source="config",
            default="",
            section="LLM behaviour",
            # relabel to the release that ships (release commit)
            introduced_in="0.47.0",
            description=(
                "The cover letter body's upper bound in words (50-1000; empty = the region\n"
                "norm, 300 for DACH). The writer, the reviewer, the corrector and the\n"
                "shortening pass read this one number. The page norm still bounds the\n"
                "letter: an upper bound above what fits on the page is cut back by the\n"
                "page condense. Changeable on the admin settings panel."
            ),
            notes="ADR-104 cl. 7 item 1, founder rulings SG-24 and SG-25 (family 1, length).",
        ),
        SettingEntry(
            env_var="CV_MAX_SKILLS",
            source="constants",
            default="24",
            section="Advanced tuning",
            introduced_in="0.38.0",
            description=(
                "How many skills the tailored CV may present. JD-required skills that "
                "exist in the profile are kept even past the cap; no-relevance tags are "
                "dropped first."
            ),
        ),
        SettingEntry(
            env_var="SNAPSHOT_MAX_PER_PROFILE",
            source="constants",
            default="10",
            section="Advanced tuning",
            introduced_in="0.37.0",
            description=(
                "Pre-merge profile snapshots kept per profile (the undo history for an "
                "import). The most recent N survive."
            ),
        ),
        SettingEntry(
            env_var="MERGE_DATALOSS_CRITICAL_THRESHOLD",
            source="constants",
            default="3",
            section="Advanced tuning",
            introduced_in="0.37.0",
            description=(
                "Reconciliation delta STRICTLY ABOVE this makes a merge finding critical "
                "rather than a dismissible review."
            ),
        ),
        SettingEntry(
            env_var="MERGE_CONFIDENCE_REVIEW_THRESHOLD",
            source="constants",
            default="0.75",
            section="Advanced tuning",
            introduced_in="0.37.0",
            description="Merge confidence BELOW this asks the candidate to review.",
        ),
        SettingEntry(
            env_var="ORACLE_PROSE_FALLBACK_CHARS",
            source="constants",
            default="600",
            section="Advanced tuning",
            introduced_in="0.38.0",
            description=(
                "Truthfulness Oracle (ADR-052). A raw prose block goes to the LLM "
                "segmentation fallback only when it is longer than this AND deterministic "
                "sentence splitting found no boundaries."
            ),
        ),
        SettingEntry(
            env_var="ORACLE_SEGMENT_MAX_TOKENS",
            source="constants",
            default="800",
            section="Advanced tuning",
            introduced_in="0.38.0",
            description="Output cap for one Oracle segmentation call.",
        ),
        SettingEntry(
            env_var="ORACLE_MAX_SEGMENT_CALLS",
            source="constants",
            default="5",
            section="Advanced tuning",
            introduced_in="0.38.0",
            description=(
                "Hard cap on segmentation calls per audited document. Exhausted, the "
                "block is treated as one claim."
            ),
        ),
        SettingEntry(
            env_var="ORACLE_ENTAILMENT_MAX_TOKENS",
            source="constants",
            default="200",
            section="Advanced tuning",
            introduced_in="0.38.0",
            description="Output cap for one narrow entailment verdict.",
        ),
        SettingEntry(
            env_var="ORACLE_MAX_ENTAILMENT_CALLS",
            source="constants",
            default="10",
            section="Advanced tuning",
            introduced_in="0.38.0",
            description=(
                "Hard cap on entailment calls per audited document; claims past it fall "
                "back to the deterministic verdict."
            ),
        ),
        SettingEntry(
            env_var="ORACLE_JUDGEMENT_MAX_TOKENS",
            source="constants",
            default="120",
            section="Advanced tuning",
            introduced_in="0.39.0",
            description="Per-item token budget for a batched equivalence judgement (ADR-068).",
        ),
        SettingEntry(
            env_var="ORACLE_MAX_JUDGEMENT_CALLS",
            source="constants",
            default="5",
            section="Advanced tuning",
            introduced_in="0.39.0",
            description=(
                "Hard cap on judgement batch calls per document; candidates past it "
                "degrade to judgement_unavailable rather than to a guess."
            ),
        ),
        SettingEntry(
            env_var="ORACLE_TRIAGE_MAX_TOKENS",
            source="constants",
            default="160",
            section="Advanced tuning",
            introduced_in="0.39.0",
            description="Per-item token budget for the batched pre-grading triage call.",
        ),
        SettingEntry(
            env_var="ORACLE_MAX_TRIAGE_CALLS",
            source="constants",
            default="3",
            section="Advanced tuning",
            introduced_in="0.39.0",
            description=(
                "Hard cap on triage batch calls. Triage gates every letter claim, so "
                "exhausting this audits the remaining sentences as candidate claims."
            ),
        ),
        SettingEntry(
            env_var="MATCHING_SCORE_EMBEDDING_WEIGHT",
            source="config",
            default="0.4",
            section="Advanced tuning",
            introduced_in="0.31.0",
            description=(
                "Weights for GET /api/jobs/match. Must sum to 1.0 with "
                "MATCHING_SCORE_LLM_WEIGHT."
            ),
        ),
        SettingEntry(
            env_var="MATCHING_SCORE_LLM_WEIGHT",
            source="config",
            default="0.6",
            section="Advanced tuning",
            introduced_in="0.31.0",
            description="See MATCHING_SCORE_EMBEDDING_WEIGHT.",
        ),
        SettingEntry(
            env_var="AGENT_LINK_TTL_MINUTES",
            source="config",
            default="60",
            section="Advanced tuning",
            introduced_in="0.43.0",
            in_env_example=False,
            description=(
                "Lifetime of the signed document links the agent door returns (ADR-091 cl. 18)."
            ),
            notes="Withheld: RD-8 fixed the value; tuning only.",
        ),
        SettingEntry(
            env_var="RETENTION_ENABLED",
            source="config",
            default="true",
            section="Retention (GDPR)",
            introduced_in="0.43.0",
            description=(
                "Run the GDPR retention sweep of personal data (the TTLs above).\n"
                "false suspends ONLY the calendar TTLs on personal data: uploads, interview\n"
                "sessions, generated documents, orphan postings and the inactivity tombstones.\n"
                "It never suspends account erasure, a cancelled application's purge,\n"
                "login/link housekeeping or the audit-log age rule. Every change and every\n"
                "skipped run is written to the audit log. If you host accounts for other\n"
                "people you may be their controller: keep it on. Ignored by the Cloud Edition.\n"
                "An admin can override it in the settings panel."
            ),
        ),
        SettingEntry(
            env_var="AUDIT_LOG_RETENTION_DAYS",
            source="config",
            default="730",
            section="Retention (GDPR)",
            introduced_in="0.43.0",
            description=(
                "Days the administration audit log (who did what to which account) is\n"
                "kept. 0 = keep forever."
            ),
        ),
    ]
)


# ---- ADR-093: what an admin may override at runtime -------------------------
#: The closed panel set. Adding a key is a contract change
#: (docs/dev/api-contract-admin.md §2.1) and an ADR-093 review: base URLs,
#: timeouts and reasoning knobs are deliberately NOT here (cl. 2).
PANEL_KEYS: tuple[str, ...] = (
    "LLM_PROVIDER",
    "MISTRAL_MODEL",
    "MISTRAL_API_KEY",
    "OPENROUTER_MODEL",
    "OPENROUTER_API_KEY",
    "REQUESTY_MODEL",
    "REQUESTY_API_KEY",
    "ANTHROPIC_MODEL",
    "ANTHROPIC_API_KEY",
    "OPENAI_MODEL",
    "OPENAI_API_KEY",
    "OLLAMA_MODEL",
    "SCRAPER_FETCH_LINKEDIN_GUEST_PAGES",
    "RETENTION_ENABLED",
    # ADR-093 amended 2026-11-06: the probe's token spend, switchable from the panel.
    "OPS_PROVIDER_PROBE",
    # ADR-096 cl. 1 (ADR-093 amended 2026-10-22): who pays for model work.
    "LLM_KEY_MODE",
    # ADR-104 cl. 7 item 1 (SG-25): the instance's operator sets the letter's word range.
    "LETTER_BODY_MIN_WORDS",
    "LETTER_BODY_MAX_WORDS",
)

# ADR-086 — the ops layer's own settings, defined next to their defaults so a
# default has exactly one home (services/ops/config.py); registered here so the
# generated .env.example carries them (WORK-PACKAGES contract 3).
# Registered BEFORE the panel flag is stamped: OPS_PROVIDER_PROBE is a panel key.
from applire.services.ops.config import ops_registry_entries as _ops_registry_entries  # noqa: E402

_register_all(SettingEntry(**_e) for _e in _ops_registry_entries())

for _key in PANEL_KEYS:
    _REGISTRY[_key] = replace(_REGISTRY[_key], panel=True)
del _key


def panel_settings() -> list[SettingEntry]:
    """The panel-editable entries, in ``PANEL_KEYS`` order."""
    return [_REGISTRY[k] for k in PANEL_KEYS]




# ---- ADR-095 cl. 3: what the 1.x stability contract promises ----------------
#: The handful of variables a fresh install sets (785:L48: "a self-hoster needs
#: about five — provider, key, model, DB password, base URL"). Promised; named
#: in the generated template's Quick-start paragraph.
ESSENTIAL_KEYS: tuple[str, ...] = (
    "LLM_PROVIDER",
    "MISTRAL_API_KEY",
    "MISTRAL_MODEL",
    "OPENROUTER_API_KEY",
    "OPENROUTER_MODEL",
    "REQUESTY_API_KEY",
    "REQUESTY_MODEL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_MODEL",
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "OLLAMA_BASE_URL",
    "OLLAMA_MODEL",
    "POSTGRES_PASSWORD",
    "APPLIRE_BASE_URL",
)

#: No stability promise (founder ruling B2-3; the exact set is ruling R-1).
#: Development switches and tuning knobs no self-hoster has a reason to set: an
#: entry here may be renamed, re-meant or removed in any 1.x minor (announced in
#: the CHANGELOG upgrade notes) and is excluded from the contract snapshot
#: (``tests/contract/contract.json``). Moving a name OUT of this list is an
#: addition to the promise; moving one IN is a 2.0 change unless it was never
#: released as promised.
INTERNAL_KEYS: tuple[str, ...] = (
    # B2-3 (ruled): the v1/v2 pipeline switches — US368 deletes v1 within 1.x.
    "CV_PIPELINE",
    "LETTER_PIPELINE",
    "PROMPT_CONTEXT",
    # Test fixture / set by the compose files, never by hand.
    "AUTH_HARNESS",
    "APPLIRE_TOPOLOGY",
    # Cloud-shaped interview caps (founder 2026-09-27: return as plan quotas).
    "INTERVIEW_MAX_QUESTIONS_TARGETED",
    "INTERVIEW_MAX_QUESTIONS_GUIDED",
    "INTERVIEW_MAX_QUESTIONS_PER_GAP",
    # Review-loop retry and re-entry budgets.
    "INTERVIEW_QUESTION_LANG_REVIEW_MAX_RETRIES",
    "BULLET_REPLACE_REVIEW_MAX_RETRIES",
    "LLM_REVIEW_MAX_RETRIES",
    "CV_LANGUAGE_REVIEW_MAX_RETRIES",
    "CV_TERMINAL_REVIEW_MAX_RETRIES",
    "CV_TERMINAL_REENTRY_MAX",
    "LETTER_TERMINAL_REVIEW_MAX_RETRIES",
    "LETTER_TERMINAL_REENTRY_MAX",
    "CRITIC_MAX_ROUNDS",
    # Document-shape and merge-gate tuning.
    "CV_MAX_SKILLS",
    "MERGE_DATALOSS_CRITICAL_THRESHOLD",
    "MERGE_CONFIDENCE_REVIEW_THRESHOLD",
    # Truthfulness Oracle call/token budgets (ADR-052/068).
    "ORACLE_PROSE_FALLBACK_CHARS",
    "ORACLE_SEGMENT_MAX_TOKENS",
    "ORACLE_MAX_SEGMENT_CALLS",
    "ORACLE_ENTAILMENT_MAX_TOKENS",
    "ORACLE_MAX_ENTAILMENT_CALLS",
    "ORACLE_JUDGEMENT_MAX_TOKENS",
    "ORACLE_MAX_JUDGEMENT_CALLS",
    "ORACLE_TRIAGE_MAX_TOKENS",
    "ORACLE_MAX_TRIAGE_CALLS",
    # Matching-score weights.
    "MATCHING_SCORE_EMBEDDING_WEIGHT",
    "MATCHING_SCORE_LLM_WEIGHT",
)


def _apply_tiers(essential: Iterable[str], internal: Iterable[str]) -> None:
    """Stamp the tier lists onto the registry. A name in a list that is not
    registered, or in both lists, is an import-time error — a silent miss would
    promise (or exempt) the wrong variable (System-FMEA ``SF-CONTRACT.6``)."""
    essential, internal = tuple(essential), tuple(internal)
    both = set(essential) & set(internal)
    if both:
        raise ValueError(f"in both ESSENTIAL_KEYS and INTERNAL_KEYS: {sorted(both)}")
    for tier, names in (("essential", essential), ("internal", internal)):
        for name in names:
            if name not in _REGISTRY:
                raise ValueError(f"{tier} tier names unregistered variable {name!r}")
            _REGISTRY[name] = replace(_REGISTRY[name], tier=tier)


_apply_tiers(ESSENTIAL_KEYS, INTERNAL_KEYS)


def promised_settings() -> list[SettingEntry]:
    """Every entry the 1.x contract promises (tier != ``internal``)."""
    return [e for e in all_settings() if e.tier != "internal"]
