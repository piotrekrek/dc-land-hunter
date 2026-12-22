import { Check, ChevronDown, CircleHelp, TriangleAlert, X } from "lucide-react";

import type { ProfileVerdict } from "@/api/client";
import { ReasonList } from "@/components/site/ProfileCards";
import { Badge } from "@/components/ui/badge";
import { shortHeadline } from "@/lib/verdict";

const CATEGORY = {
  green: { icon: Check, variant: "ok", word: "Warto" },
  yellow: { icon: TriangleAlert, variant: "warn", word: "Warunkowo" },
  red: { icon: X, variant: "bad", word: "Odpada" },
  manual: { icon: CircleHelp, variant: "neutral", word: "Do weryfikacji" },
} as const;

const PROFILES = [
  ["built", "DC budowane"],
  ["container", "DC kontenerowe"],
  ["pse100", "Kampus PSE 100+"],
] as const;

function Row({ label, profile }: { label: string; profile: ProfileVerdict }) {
  const { icon: Icon, variant, word } = CATEGORY[profile.category];
  return (
    <li className="border-b" data-testid={`profile-${profile.profile}`} data-category={profile.category}>
      <details className="group text-sm">
        <summary className="grid cursor-pointer list-none grid-cols-[minmax(0,1fr)_auto_16px] items-start gap-x-3 gap-y-1 py-2.5 hover:bg-surface-2 @md:grid-cols-[128px_120px_minmax(0,1fr)_16px] [&::-webkit-details-marker]:hidden">
          <span className="font-medium">{label}</span>
          <span>
            <Badge variant={variant}>
              <Icon aria-hidden /> {word}
            </Badge>
          </span>
          <span className="row-start-2 line-clamp-2 text-muted-foreground group-open:line-clamp-none @max-md:col-span-3 @md:row-start-auto">{shortHeadline(profile)}</span>
          <ChevronDown className="mt-0.5 size-4 text-muted-foreground transition-transform group-open:rotate-180 @max-md:col-start-3 @max-md:row-start-1" aria-hidden />
        </summary>
        <div className="pb-3 @md:pl-[140px]">
          <ReasonList title="Co wyklucza" kind="bad" items={profile.blockers} />
          <ReasonList title="Czerwone flagi (decyzja zespołu)" kind="bad" items={profile.red_flags} />
          <ReasonList title="Co przemawia za" kind="ok" items={profile.positives} />
          <p className="mt-2 text-xs text-muted-foreground">
            Punktacja cząstkowa {Math.round(profile.score)} z 100. Progi to założenia robocze, a moc z sieci to szacunek.
          </p>
        </div>
      </details>
    </li>
  );
}

/** The investor profiles as a short table: the verdict and its reason in one line, the full list of reasons on a tap. */
export function ProfileRows({ profiles }: { profiles?: Record<string, ProfileVerdict> | null }) {
  const rows = PROFILES.flatMap(([key, label]) => (profiles?.[key] ? [{ label, profile: profiles[key] }] : []));
  if (rows.length === 0) return null;
  return (
    <ul className="@container mt-4 border-t" aria-label="Profile inwestora" data-testid="profiles">
      {rows.map(({ label, profile }) => (
        <Row key={profile.profile} label={label} profile={profile} />
      ))}
    </ul>
  );
}
