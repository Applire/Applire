"use client";

// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

// TF-6 (founder ruling, ADR-099 cl. 11 am. 2026-12-23) — a typed answer to a
// dispute can say more than the disputed value ("…, parallel I was a tutor
// at …"). The server lists those statements word for word
// (`interpreted.other_facts`) and holds them; this card asks the person
// whether to add them and sends only yes or no. The receipt is the interview
// door's: what was written, the "nothing recorded" line, and how many
// statements wait as an open question in the profile.

import { useId, useState } from "react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { NoWriteReceiptLine } from "@/components/interview/NoWriteReceipt";
import { type OtherFactsReceipt, ReviewApiError } from "@/lib/profile-review";

type CardState =
  | { kind: "open"; failed: boolean }
  | { kind: "busy" }
  | { kind: "accepted"; receipt: OtherFactsReceipt }
  | { kind: "declined" }
  | { kind: "gone" };

export function OtherFactsCard({
  facts,
  onAnswer,
}: {
  facts: string[];
  /** Sends the person's yes/no; resolves with the server's receipt. */
  onAnswer: (accept: boolean) => Promise<OtherFactsReceipt>;
}) {
  const t = useTranslations("profileReview");
  const [state, setState] = useState<CardState>({ kind: "open", failed: false });
  const titleId = useId();

  if (facts.length === 0) return null;

  const answer = async (accept: boolean) => {
    setState({ kind: "busy" });
    try {
      const receipt = await onAnswer(accept);
      setState(receipt.accepted ? { kind: "accepted", receipt } : { kind: "declined" });
    } catch (e: unknown) {
      if (e instanceof ReviewApiError && e.code === "no_pending_facts") {
        setState({ kind: "gone" });
      } else {
        setState({ kind: "open", failed: true });
      }
    }
  };

  const busy = state.kind === "busy";
  const asking = state.kind === "open" || busy;

  return (
    <section
      data-testid="other-facts-card"
      aria-labelledby={titleId}
      className="w-full rounded-lg border border-outline-variant bg-white px-3 py-3 text-left text-sm text-on-surface"
    >
      <h3 id={titleId} className="text-sm font-semibold text-neutral-dark">
        {t("otherFacts.title")}
      </h3>
      <ul className="mt-2 flex list-disc flex-col gap-1 pl-5 text-on-surface-variant">
        {facts.map((fact) => (
          <li key={fact}>{t("quoted", { value: fact })}</li>
        ))}
      </ul>
      {asking && (
        <>
          <p className="mt-3 text-on-surface">{t("otherFacts.question")}</p>
          {state.kind === "open" && state.failed && (
            <p role="alert" className="mt-2 text-critical">
              {t("actionFailed")}
            </p>
          )}
          <div className="mt-2 flex flex-wrap gap-2">
            <Button size="sm" data-testid="other-facts-accept" disabled={busy} onClick={() => void answer(true)}>
              {t("otherFacts.accept")}
            </Button>
            <Button
              size="sm"
              variant="outline"
              data-testid="other-facts-decline"
              disabled={busy}
              onClick={() => void answer(false)}
            >
              {t("otherFacts.decline")}
            </Button>
          </div>
        </>
      )}
      {state.kind === "accepted" && <AcceptedReceipt receipt={state.receipt} />}
      {state.kind === "declined" && (
        <p role="status" data-testid="other-facts-declined" className="mt-3 text-on-surface-variant">
          {t("otherFacts.declined")}
        </p>
      )}
      {state.kind === "gone" && (
        <p role="status" className="mt-3 text-on-surface-variant">
          {t("otherFacts.alreadyAnswered")}
        </p>
      )}
    </section>
  );
}

function AcceptedReceipt({ receipt }: { receipt: OtherFactsReceipt }) {
  const t = useTranslations("profileReview");
  const written = receipt.written ?? [];
  const open = receipt.open_questions ?? 0;
  const savedWithoutList = written.length === 0 && Boolean(receipt.changes_applied);
  // A statement that wrote nothing and left no receipt line (e.g. only a "no").
  const silent = written.length === 0 && !savedWithoutList && !receipt.no_write_receipt && open === 0;
  return (
    <div role="status" data-testid="other-facts-receipt" className="mt-3 flex flex-col gap-1.5">
      {written.length > 0 && (
        <p className="text-on-surface">{t("otherFacts.written", { items: written.join("; ") })}</p>
      )}
      {savedWithoutList && <p className="text-on-surface">{t("otherFacts.saved")}</p>}
      <NoWriteReceiptLine reason={receipt.no_write_receipt} />
      {open > 0 && <p className="text-on-surface-variant">{t("otherFacts.openQuestions", { count: open })}</p>}
      {silent && <p className="text-on-surface-variant">{t("otherFacts.nothingNew")}</p>}
    </div>
  );
}
