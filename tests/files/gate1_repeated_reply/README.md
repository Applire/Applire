<!-- Copyright (C) 2026 Tobias Rosenbaum -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# Repeated-answer replies (gate run 1, 2026-12-01)

Two provider replies, byte for byte as the stack's LLM log recorded them, that failed
with "reply holds a second JSON value after the first". Each holds the SAME complete
answer twice, separated by `" \n\n"`.

| file | call | persona (synthetic) |
|---|---|---|
| `cv_extraction.txt` | the CV import's single extraction call (`extract_with_fallback`, generic CV extraction prompt) | Stefan Brandt, the in-repo synthetic operations persona (`tests/files/panel_review_case/operations_marcus_de/`), example.com address, placeholder phone |
| `interview_question.txt` | the interview's opening question for a cluster (MODE A, `question_generator_with_profile`) | a synthetic controlling persona of the gate set |

The texts are model output about synthetic test personas only; they hold no key and no
real person's data. Model: `gpt-6-luna@eu`, reasoning off.
