import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "SEC Filings Q&A",
  description: "Questions and comparisons over 10-K annual reports, answered with citations.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="flex min-h-screen flex-col">
        <header className="border-b border-stone-200 dark:border-stone-800">
          <div className="mx-auto flex max-w-5xl items-center justify-between px-4 py-3">
            <span className="font-semibold">SEC Filings Q&amp;A</span>
          </div>
        </header>
        <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-8">{children}</main>
        {/* Fixed text from the brief: shown by the UI, never written by the model. */}
        <footer className="border-t border-stone-200 py-3 text-center text-xs text-stone-500 dark:border-stone-800">
          Information from public SEC filings. Not financial advice.
        </footer>
      </body>
    </html>
  );
}
