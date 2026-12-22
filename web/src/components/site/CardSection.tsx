import { ChevronDown } from "lucide-react";
import type { ReactNode } from "react";

/** One collapsible part of the site card. The summary line gives the answer, so most parts can stay closed. */
export function CardSection({ title, summary, open = false, children }: { title: string; summary: string; open?: boolean; children: ReactNode }) {
  return (
    <details open={open} className="group/section border-t">
      <summary className="flex cursor-pointer list-none items-center gap-x-3 py-3.5 hover:bg-surface-2 [&::-webkit-details-marker]:hidden">
        <span className="flex min-w-0 flex-1 flex-col gap-x-3 sm:flex-row sm:items-baseline sm:justify-between">
          <h2 className="text-base font-semibold whitespace-nowrap">{title}</h2>
          <span className="text-sm text-muted-foreground sm:text-right">{summary}</span>
        </span>
        <ChevronDown className="size-4 shrink-0 transition-transform group-open/section:rotate-180" aria-hidden />
      </summary>
      <div className="pb-6 pt-1">{children}</div>
    </details>
  );
}
