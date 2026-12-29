# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One question to a language model: here is the task, give me this shape back."""

from .base import LLM, Call, Image, LLMError, Usage
from .providers import PROVIDERS, connect, list_models, suggest_model

__all__ = [
    "LLM",
    "PROVIDERS",
    "Call",
    "Image",
    "LLMError",
    "Usage",
    "connect",
    "list_models",
    "suggest_model",
]
