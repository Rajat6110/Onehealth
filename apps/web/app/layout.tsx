import type { Metadata } from "next";
import "@fontsource-variable/public-sans";
import "@fontsource/ibm-plex-mono/400.css";
import "@fontsource/ibm-plex-mono/500.css";
import "./globals.css";
import { Providers } from "@/components/providers";
import { INTRO_BOOT } from "@/components/intro/boot";
import { SentinelIntro } from "@/components/intro/sentinel-intro";
import "maplibre-gl/dist/maplibre-gl.css";

export const metadata: Metadata = {
  title: "OneHealth Sentinel",
  description: "Evidence-grounded multi-source public-health surveillance intelligence.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: INTRO_BOOT }} />
      </head>
      <body>
        <SentinelIntro />
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
