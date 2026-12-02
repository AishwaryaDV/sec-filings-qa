"use client";

import { useEffect, useState } from "react";

// Light and dark themes. The choice is kept in localStorage; with no choice the system setting
// applies (an inline script in the layout sets the class before the first paint).
export default function ThemeToggle() {
  const [dark, setDark] = useState(false);
  useEffect(() => setDark(document.documentElement.classList.contains("dark")), []);
  function toggle() {
    const next = !dark;
    document.documentElement.classList.toggle("dark", next);
    localStorage.setItem("theme", next ? "dark" : "light");
    setDark(next);
  }
  return (
    <button type="button" onClick={toggle} className="btn-ghost text-sm" aria-label={`Switch to ${dark ? "light" : "dark"} theme`}>
      {dark ? "Light" : "Dark"}
    </button>
  );
}
