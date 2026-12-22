import { NavLink } from "react-router";

import { cn } from "@/lib/utils";

const TABS = [
  { to: "/ustawienia", label: "Punktacja i źródła" },
  { to: "/ustawienia/claude", label: "Claude" },
];

/** The heading and tabs shared by the screens of Ustawienia. */
export function SettingsHeader() {
  return (
    <>
      <h1 className="text-xl font-semibold">Ustawienia</h1>
      <nav aria-label="Ustawienia" className="mt-2 flex border-b">
        {TABS.map(({ to, label }) => (
          <NavLink
            key={to}
            to={to}
            end
            className={({ isActive }) =>
              cn(
                "-mb-px flex h-11 items-center border-b-2 px-4 text-sm",
                isActive ? "border-accent font-semibold text-accent-soft-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
              )
            }
          >
            {label}
          </NavLink>
        ))}
      </nav>
    </>
  );
}
