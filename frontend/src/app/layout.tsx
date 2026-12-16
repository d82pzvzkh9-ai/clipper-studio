import type { Metadata } from "next";
import { Suspense } from "react";
import Shell from "@/components/Shell";
import "./globals.css";

export const metadata: Metadata = {
  title: "Clipper Studio",
  description: "Autonomous AI clipping for Clip Army campaigns",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className="dark">
      <body>
        <Suspense fallback={<div className="min-h-screen bg-ink-950" />}>
          <Shell>{children}</Shell>
        </Suspense>
      </body>
    </html>
  );
}
