// Copyright (C) 2024-2026 Tobias Rosenbaum
//
// This file is part of Applire.
//
// Applire is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as published
// by the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// Applire is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
// GNU Affero General Public License for more details.
//
// You should have received a copy of the GNU Affero General Public License
// along with Applire. If not, see <https://www.gnu.org/licenses/>.

import type { Metadata, Viewport } from "next";
// The UI's fonts are bundled from npm and served by the instance (#877): a page
// that fetched them from a font CDN would send every visitor's address there
// before sign-in. The icon font keeps all four variable axes and
// `font-display: block`, so no ligature name flashes as text while it loads.
import "@fontsource-variable/inter";
import "@fontsource-variable/manrope";
import "material-symbols/outlined.css";
import "./globals.css";
import { Providers } from "@/components/providers";
import { ServiceWorkerRegistration } from "@/components/pwa/ServiceWorkerRegistration";
import { loadActiveSchemeVars } from "@/lib/active-theme";

export const metadata: Metadata = {
  title: "Applire — DACH CV Tailoring",
  description: "AI-powered Lebenslauf tailoring for the DACH market",
  // US229 (E040): `app/manifest.ts` is picked up by Next automatically and emits
  // the <link rel="manifest">. iOS reads neither the manifest's icons nor its
  // display mode, so the apple-* hints below are the only home-screen affordance
  // Safari has — and iOS has no `share_target` at all (ADR-050 amendment 4b's
  // recorded platform limit; `?jd_url=` is the substitute there).
  // The tab icon: an explicit `icons` object replaces Next's file-based
  // `app/icon.png` link, so the page shipped without any <link rel="icon">
  // (2026-12-23). `app/favicon.ico` answers the browser's
  // default /favicon.ico request, which was a 404.
  icons: {
    icon: [
      { url: "/favicon.ico", sizes: "48x48" },
      { url: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
    ],
    apple: "/icons/apple-touch-icon.png",
  },
  appleWebApp: { capable: true, title: "Applire", statusBarStyle: "default" },
};

export const viewport: Viewport = {
  // --color-primary (EU Navy). Matches the manifest's theme_color; a mismatch
  // shows as a colour change the moment an installed app launches.
  themeColor: "#003399",
};

export default async function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  // Inline the active scheme's CSS variables on <html> during SSR so the first
  // paint already uses the DB palette. Inline custom properties override the
  // globals.css :root defaults, eliminating the flash where the static palette
  // shows briefly before the client ThemeProvider applies the active scheme
  // (GitHub issue #30). null → no inline vars, the globals.css default is used.
  const schemeVars = await loadActiveSchemeVars();

  return (
    <html lang="de" style={(schemeVars ?? undefined) as React.CSSProperties | undefined}>
      <body className="font-body bg-neutral-light text-neutral-dark antialiased">
        <ServiceWorkerRegistration />
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}