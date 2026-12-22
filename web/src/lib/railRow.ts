import { cn } from "@/lib/utils";

/** The row of a site in the dark list; the current one is cut out in the colour of the page beside it. */
export const railRowClass = (current: boolean) =>
  cn("flex w-full items-center justify-between gap-3 px-5 py-2.5 text-left focus-visible:outline-offset-[-2px]", current ? "bg-surface text-foreground" : "hover:bg-rail-2");
