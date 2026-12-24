"use client";
// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * TF-5 (ADR-063 amended 2026-12-23): while an import runs for the person, any
 * other change to their profile is refused (409 `import_in_progress`). This
 * dialog says so, whichever page or card made the change.
 */

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { ActionButton, Dialog } from "@/components/account/Dialog";
import { IMPORT_IN_PROGRESS_EVENT } from "@/lib/import-guard-events";

export function ImportInProgressNotice() {
  const t = useTranslations("importGuard");
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const onRefused = () => setOpen(true);
    window.addEventListener(IMPORT_IN_PROGRESS_EVENT, onRefused);
    return () => window.removeEventListener(IMPORT_IN_PROGRESS_EVENT, onRefused);
  }, []);

  const close = () => setOpen(false);
  return (
    <Dialog
      open={open}
      onClose={close}
      title={t("title")}
      testId="import-in-progress-dialog"
      actions={
        <ActionButton tone="primary" data-testid="import-in-progress-dialog-close" onClick={close}>
          {t("close")}
        </ActionButton>
      }
    >
      <p>{t("body")}</p>
    </Dialog>
  );
}
