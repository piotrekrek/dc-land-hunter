/// <reference types="node" />
import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

// Read from disk: Vitest replaces CSS imports with an empty string (`css: false`).
const css = readFileSync("src/index.css", "utf8");

/** The `--name: oklch(L C H)` tokens of one block; the dark theme overrides only some of the light ones. */
function tokens(selector: string): Record<string, string> {
  const block = css.slice(css.indexOf(`\n${selector} {`)).split("\n}")[0]!;
  return Object.fromEntries([...block.matchAll(/--([\w-]+): oklch\(([^)]+)\)/g)].map((m) => [m[1]!, m[2]!]));
}

/** Relative luminance (WCAG) of "L C H". */
function luminance(value: string): number {
  const [l, c, h] = value.split(" ").map(Number) as [number, number, number];
  const a = c * Math.cos((h * Math.PI) / 180);
  const b = c * Math.sin((h * Math.PI) / 180);
  const L = (l + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const M = (l - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const S = (l - 0.0894841775 * a - 1.291485548 * b) ** 3;
  const linear = [
    4.0767416621 * L - 3.3077115913 * M + 0.2309699292 * S,
    -1.2684380046 * L + 2.6097574011 * M - 0.3413193965 * S,
    -0.0041960863 * L - 0.7034186147 * M + 1.707614701 * S,
  ].map((v) => Math.min(Math.max(v, 0), 1)) as [number, number, number];
  return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
}

function contrast(one: string, two: string): number {
  const [low, high] = [luminance(one), luminance(two)].sort((x, y) => x - y) as [number, number];
  return (high + 0.05) / (low + 0.05);
}

const TEXT: [string, string][] = [
  ...["background", "surface", "surface-2"].flatMap((ground): [string, string][] =>
    ["foreground", "muted-foreground", "accent", "ok", "warn", "bad"].map((ink) => [ink, ground]),
  ),
  ["accent-foreground", "accent"],
  ["accent-soft-foreground", "accent-soft"],
  ["ok", "ok-soft"],
  ["warn", "warn-soft"],
  ["bad", "bad-soft"],
  ["rail-foreground", "rail"],
  ["rail-muted", "rail"],
  ["rail-count", "rail"],
  ["rail-foreground", "rail-2"],
  ["rail-muted", "rail-2"],
  ["rail-count", "rail-2"],
  ["muted-foreground", "range"],
  ["muted-foreground", "range-near"],
];

const light = tokens(":root");
const themes = { light, dark: { ...light, ...tokens(".dark") } };

describe.each(Object.entries(themes))("%s theme", (_, theme) => {
  it.each(TEXT)("%s is readable on %s (4.5:1)", (ink, ground) => {
    expect(contrast(theme[ink]!, theme[ground]!)).toBeGreaterThanOrEqual(4.5);
  });
});
