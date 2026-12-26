// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

// ADR-112 (#894): which certificates of the profile this CV prints and why, what it
// leaves out, and the person's three acts. Every act answers with the new list.

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

export interface CertificateInCV {
  /** `null`: typed by the person, or not told apart in the profile. */
  certificate_id: string | null;
  name: string;
  date: string | null;
  /** The profile's name, when the CV prints another recorded wording. */
  profile_name: string | null;
  reason: "asked" | "fits" | "newest" | null;
  pinned: boolean;
  /** Pinned before this CV: taking it back also changes later versions. */
  pinned_before: boolean;
  can_undo: boolean;
  missing_wording: "en" | null;
  /** The profile's expiry date (YYYY, YYYY-MM or YYYY-MM-DD) once it has passed. */
  expired: string | null;
  /** Still in this CV, deleted from the profile since. */
  deleted_from_profile: boolean;
}

export interface CertificateLeftOut {
  certificate_id: string;
  name: string;
  date: string | null;
  why: "length" | "by_you" | null;
  expired: string | null;
}

export interface CvCertificates {
  cv_id: string;
  document_language: string;
  state: "chosen" | "all" | "not_judged" | "unknown";
  shown: number;
  total: number;
  in_cv: CertificateInCV[];
  left_out: CertificateLeftOut[];
}

/** A refused act; `code` is the server's (`pin_limit`, `import_in_progress`, …) or null. */
export class CertificateActionError extends Error {
  constructor(readonly code: string | null) {
    super(code ?? "certificate action failed");
  }
}

async function answer(res: Response): Promise<CvCertificates> {
  if (res.ok) return (await res.json()) as CvCertificates;
  const body = (await res.json().catch(() => null)) as { detail?: { error_code?: string } } | null;
  throw new CertificateActionError(body?.detail?.error_code ?? null);
}

const JSON_BODY = { "Content-Type": "application/json" };

export const fetchCvCertificates = (cvId: string) =>
  fetch(`${API_BASE}/api/cv/${cvId}/certificates`).then(answer);

export const setCertificateIncluded = (cvId: string, certificateId: string, included: boolean) =>
  fetch(`${API_BASE}/api/cv/${cvId}/certificates/${encodeURIComponent(certificateId)}`, {
    method: "POST",
    headers: JSON_BODY,
    body: JSON.stringify({ included }),
  }).then(answer);

export const setCertificateName = (cvId: string, certificateId: string, name: string) =>
  fetch(`${API_BASE}/api/cv/${cvId}/certificates/${encodeURIComponent(certificateId)}/name`, {
    method: "PUT",
    headers: JSON_BODY,
    body: JSON.stringify({ name }),
  }).then(answer);
