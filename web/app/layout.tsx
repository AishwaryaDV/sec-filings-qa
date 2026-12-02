import type { Metadata, Viewport } from "next";
import Link from "next/link";
import Footer from "../components/Footer";
import ThemeToggle from "../components/ThemeToggle";
import "./globals.css";

export const metadata: Metadata = {
  title: "SEC Filings Q&A",
  description: "Questions and comparisons over 10-K annual reports, answered with citations.",
};

export const viewport: Viewport = { width: "device-width", initialScale: 1 };

// Sets the theme class before the first paint: the saved choice, else the system setting.
const themeScript = `try{var t=localStorage.getItem("theme");if(t==="dark"||(!t&&matchMedia("(prefers-color-scheme: dark)").matches))document.documentElement.classList.add("dark")}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="flex min-h-screen flex-col">
        <header className="border-b border-stone-200 dark:border-stone-800">
          <nav className="mx-auto flex max-w-5xl items-center justify-between gap-3 px-4 py-3">
            <Link href="/" className="font-semibold">
              SEC Filings Q&amp;A
            </Link>
            <div className="flex items-center gap-3 text-sm">
              <Link href="/eval" className="link">
                Eval
              </Link>
              <ThemeToggle />
            </div>
          </nav>
        </header>
        <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-6">{children}</main>
        <Footer />
      </body>
    </html>
  );
}
