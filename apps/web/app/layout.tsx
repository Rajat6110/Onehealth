import type { Metadata } from "next";
import "./globals.css";
import { Providers } from "@/components/providers";
import "maplibre-gl/dist/maplibre-gl.css";

export const metadata: Metadata = {
  title: "OneHealth Sentinel",
  description: "Evidence-grounded multi-source public-health surveillance intelligence.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
