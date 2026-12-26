"use client";

// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * "Agent verbinden" (#893, ADR-106 cl. 16-18; mocks Agent, Agent-Anderes,
 * Agent-Verbunden, Agent-Aus). Two dialogs:
 *
 * - `ConnectAgentDialog`: the remote door is served. The fresh token, once, inside
 *   the ready Claude Code command or as address + header for another program, and
 *   the check whether THIS token was used.
 * - `AgentDoorOffDialog`: it is not. A note, and the local way behind a link.
 *
 * The address is the server's word (`GET /api/me/agent-door`); nothing here reads
 * `window.location`: a person pastes it into a terminal beside their token.
 */

import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Check, Copy } from "lucide-react";

import { listMyTokens, type TokenCreated } from "./api";
import { ActionButton, Dialog } from "./Dialog";

/**
 * One line, pasted unchanged. Syntax: code.claude.com/docs/en/mcp, checked against
 * CLI 2.1.358. `--scope user`: the default scope knows the server only in the folder
 * where the command was pasted (RULING small-3).
 */
export function claudeCodeCommand(url: string, token: string): string {
  return `claude mcp add --scope user --transport http applire ${url} --header "Authorization: Bearer ${token}"`;
}

export function authorizationHeader(token: string): string {
  return `Authorization: Bearer ${token}`;
}

function CodeBlock({ value, testId }: { value: string; testId: string }) {
  const t = useTranslations("account");
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // No clipboard on a plain-http address: the text is on screen and selectable.
    }
  }

  return (
    <div className="flex flex-col gap-2.5 rounded-xl bg-neutral-dark p-3 pl-4 sm:flex-row sm:items-start">
      <code
        data-testid={testId}
        className="min-w-0 flex-1 whitespace-pre-wrap font-mono text-[13px] leading-relaxed text-white [overflow-wrap:anywhere]"
      >
        {/* An option name is never broken after its dashes ("--" / "header"); the
            text itself stays one line. */}
        {value.split(/(--[a-z]+)/).map((part, i) =>
          i % 2 === 1 ? (
            <span key={i} className="whitespace-nowrap">
              {part}
            </span>
          ) : (
            part
          ),
        )}
      </code>
      <button
        type="button"
        data-testid={`${testId}-copy`}
        onClick={() => void copy()}
        className="inline-flex min-h-[40px] shrink-0 items-center justify-center gap-1.5 rounded-[10px] border border-white/40 px-3 text-[13px] font-semibold text-white hover:bg-white/10"
      >
        {copied ? <Check className="h-4 w-4" aria-hidden /> : <Copy className="h-4 w-4" aria-hidden />}
        {copied ? t("copied") : t("copy")}
      </button>
    </div>
  );
}

type Way = "claude" | "other";
type CheckState = "waiting" | "connected" | "revoked" | "failed";

function TryIt() {
  const t = useTranslations("account");
  return (
    <div>
      <p className="font-bold text-on-surface">{t("agentTryTitle")}</p>
      <p className="text-[13px] leading-normal">{t("agentTryBody")}</p>
    </div>
  );
}

function StatusRow({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2.5 rounded-xl border border-outline-variant px-4 py-3 text-on-surface">
      {children}
    </div>
  );
}

export function ConnectAgentDialog({
  token,
  url,
  onClose,
  testId,
}: {
  token: TokenCreated | null;
  url: string;
  onClose: () => void;
  testId: string;
}) {
  if (token === null) return null;
  // Keyed by the token: nothing of one key survives into the next dialog.
  return (
    <ConnectAgentDialogBody
      key={token.id}
      token={token}
      url={url}
      onClose={onClose}
      testId={testId}
    />
  );
}

function ConnectAgentDialogBody({
  token,
  url,
  onClose,
  testId,
}: {
  token: TokenCreated;
  url: string;
  onClose: () => void;
  testId: string;
}) {
  const t = useTranslations("account");
  const locale = useLocale();
  const tabsId = useId();
  const tabRefs = useRef<Record<Way, HTMLButtonElement | null>>({ claude: null, other: null });
  const finishRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLDivElement>(null);
  const revoked = useRef(false);
  const [way, setWay] = useState<Way>("claude");
  const [check, setCheck] = useState<CheckState>("waiting");
  const [checkedAt, setCheckedAt] = useState<Date | null>(null);
  const [checking, setChecking] = useState(false);

  const connected = check === "connected";
  useEffect(() => {
    // The button that had the focus is gone.
    if (connected) finishRef.current?.querySelector("button")?.focus();
  }, [connected]);

  // The key is shown once: a click beside the dialog or Escape must not lose it
  // while it is unused. The focus goes to the button that does close. A revoked
  // key is worth nothing, so there the dialog closes as usual.
  // (One stable function: the dialog takes the focus again when it changes.)
  const dismiss = useCallback(() => {
    if (revoked.current) onClose();
    // After the browser has moved the focus for the click itself.
    else setTimeout(() => closeRef.current?.querySelector("button")?.focus(), 0);
  }, [onClose]);

  async function runCheck() {
    setChecking(true);
    const tokens = await listMyTokens();
    setChecking(false);
    setCheckedAt(new Date());
    if (tokens === null) {
      setCheck("failed");
      return;
    }
    // This token only: another agent's use says nothing about this one (cl. 18).
    const mine = tokens.find((tok) => tok.id === token.id);
    revoked.current = !mine;
    if (!mine) setCheck("revoked");
    else setCheck(mine.last_used_at ? "connected" : "waiting");
  }

  function onTabKey(e: KeyboardEvent) {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    e.preventDefault();
    const next: Way = way === "claude" ? "other" : "claude";
    setWay(next);
    tabRefs.current[next]?.focus();
  }

  const tab = (value: Way, label: string) => (
    <button
      ref={(el) => {
        tabRefs.current[value] = el;
      }}
      type="button"
      role="tab"
      id={`${tabsId}-${value}`}
      aria-selected={way === value}
      aria-controls={`${tabsId}-panel`}
      tabIndex={way === value ? 0 : -1}
      data-testid={`${testId}-tab-${value}`}
      onClick={() => setWay(value)}
      onKeyDown={onTabKey}
      className={`min-h-[44px] flex-1 text-[14px] font-semibold ${
        way === value ? "border-b-2 border-teal text-teal" : "border-b border-outline-variant text-on-surface-variant"
      }`}
    >
      {label}
    </button>
  );

  if (connected) {
    return (
      <Dialog
        open
        wide
        onClose={onClose}
        title={t("connectAgent")}
        testId={testId}
        actions={
          <div ref={finishRef}>
            <ActionButton tone="primary" data-testid={`${testId}-close`} onClick={onClose}>
              {t("agentFinish")}
            </ActionButton>
          </div>
        }
      >
        <div className="flex flex-col gap-4">
          <StatusRow>
            <div role="status" data-testid={`${testId}-connected`} className="flex items-center gap-2.5">
              <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-primary text-white">
                <Check className="h-3 w-3" strokeWidth={3} aria-hidden />
              </span>
              <span>{t.rich("agentConnected", { b: (chunks) => <strong>{chunks}</strong> })}</span>
            </div>
          </StatusRow>
          <TryIt />
        </div>
      </Dialog>
    );
  }

  return (
    <Dialog
      open
      wide
      onClose={dismiss}
      title={t("connectAgent")}
      testId={testId}
      actions={
        <div ref={closeRef}>
          <ActionButton tone="primary" data-testid={`${testId}-close`} onClick={onClose}>
            {t("agentClose")}
          </ActionButton>
        </div>
      }
    >
      <div className="flex flex-col gap-4">
        <p className="rounded-[10px] bg-gold-container px-3.5 py-2.5 leading-normal text-on-surface">
          {t("agentCopyNow")}
        </p>
        <div role="tablist" aria-label={t("connectAgent")} className="flex">
          {tab("claude", "Claude Code")}
          {tab("other", t("agentOtherProgram"))}
        </div>
        <div
          role="tabpanel"
          id={`${tabsId}-panel`}
          aria-labelledby={`${tabsId}-${way}`}
          className="flex flex-col gap-3"
        >
          {way === "claude" ? (
            <div className="flex flex-col gap-2">
              <p className="font-bold text-on-surface">{t("agentPasteTerminal")}</p>
              <CodeBlock value={claudeCodeCommand(url, token.token)} testId={`${testId}-command`} />
              <p className="text-[13px] leading-normal">{t("agentThenStart")}</p>
            </div>
          ) : (
            <>
              <div className="flex flex-col gap-1.5">
                <p className="text-[13px] font-bold text-on-surface">{t("agentServerAddress")}</p>
                <CodeBlock value={url} testId={`${testId}-url`} />
              </div>
              <div className="flex flex-col gap-1.5">
                <p className="text-[13px] font-bold text-on-surface">{t("agentHeader")}</p>
                <CodeBlock value={authorizationHeader(token.token)} testId={`${testId}-header`} />
              </div>
            </>
          )}
          {/* ADR-106 cl. 14 / RM-5: approved wording, not in the mock (RULING small-2). */}
          <p data-testid={`${testId}-advice`} className="text-[13px] leading-normal">
            {t("agentTokenAdvice")}
          </p>
        </div>
        <StatusRow>
          <div role="status" data-testid={`${testId}-status`} className="flex min-w-0 items-center gap-2.5">
            <span aria-hidden className="h-5 w-5 shrink-0 rounded-full border-2 border-outline-variant" />
            <span>
              {check === "revoked"
                ? t("agentCheckRevoked")
                : check === "failed"
                  ? t("agentCheckFailed")
                  : t("agentNotYet")}
              {checkedAt && check !== "failed" && (
                <span className="block text-[12px] text-on-surface-variant">
                  {t("agentCheckedAt", {
                    time: checkedAt.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
                  })}
                </span>
              )}
            </span>
          </div>
          <ActionButton
            data-testid={`${testId}-check`}
            className="min-h-[44px]"
            aria-disabled={checking}
            onClick={() => {
              if (!checking) void runCheck();
            }}
          >
            {t("agentCheck")}
          </ActionButton>
        </StatusRow>
        <TryIt />
      </div>
    </Dialog>
  );
}

export function AgentDoorOffDialog({
  open,
  onClose,
  onLocal,
  testId,
}: {
  open: boolean;
  onClose: () => void;
  onLocal: () => void;
  testId: string;
}) {
  const t = useTranslations("account");
  return (
    <Dialog open={open} wide onClose={onClose} title={t("connectAgent")} testId={testId}>
      <p className="leading-normal">{t("agentDoorOff")}</p>
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          data-testid={`${testId}-local`}
          onClick={onLocal}
          className="inline-flex min-h-[44px] items-center text-left text-[14px] font-medium text-teal underline underline-offset-[3px] hover:text-primary"
        >
          {t("agentLocal")}
        </button>
        <ActionButton data-testid={`${testId}-close`} className="ml-auto min-h-[44px]" onClick={onClose}>
          {t("agentClose")}
        </ActionButton>
      </div>
    </Dialog>
  );
}
