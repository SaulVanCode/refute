import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Refute \u2014 Conjecture Arena",
  description:
    "Submit a mathematical conjecture. We'll try to break it at 5 levels. Survive the gauntlet and it's published as an open conjecture.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark">
      <head>
        <link
          href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@300;400;500;600;700;800&display=swap"
          rel="stylesheet"
        />
      </head>
      <body className="min-h-screen bg-[#0a0a0a] text-neutral-200 antialiased">
        <nav className="border-b border-neutral-800 px-6 py-4">
          <a href="/" className="text-sm font-bold uppercase tracking-[0.3em] text-white hover:text-survived transition-colors">
            Refute
          </a>
        </nav>
        <main className="mx-auto max-w-4xl px-6 py-12">{children}</main>
        <footer className="border-t border-neutral-800 px-6 py-8 text-center text-xs text-neutral-600">
          Refute Conjecture Arena &mdash; No conjecture is safe.
        </footer>
      </body>
    </html>
  );
}
