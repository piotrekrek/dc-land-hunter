import { cn } from "@/lib/utils";

/** One number of a site with its unit and what it means; goes inside a <dl>. */
export function Fact({ value, unit, label, warn, testId }: { value: string; unit: string; label: string; warn?: boolean; testId?: string }) {
  return (
    <div className="flex flex-col-reverse justify-end" data-testid={testId}>
      <dt className="text-[13px] leading-snug text-muted-foreground">{label}</dt>
      <dd className={cn("text-2xl font-semibold tracking-tight tabular-nums", warn && "text-warn")}>
        {value} <span className="text-sm font-normal tracking-normal">{unit}</span>
      </dd>
    </div>
  );
}
