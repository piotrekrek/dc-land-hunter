/**
 * What securing a grid connection ties up, per the Prawo energetyczne amendment of 30.04.2026 (CLAUDE.md section 3).
 * These are legal interpretations that need verification (risk R8), so every figure is data in `ConnectionRules`,
 * never inline arithmetic, and the UI labels the result "wymaga weryfikacji prawnej".
 */
export interface ConnectionRules {
  /** Application fee, PLN per kW of requested power, and its cap. */
  feePlnPerKw: number;
  feeCapPln: number;
  /** Connection advance, PLN per kW, and its cap. */
  advancePlnPerKw: number;
  advanceCapPln: number;
  /** Security, PLN per kW, charged on at most this many MW ("30 PLN/kW up to 100 MW"). */
  securityPlnPerKw: number;
  securityMaxMw: number;
  /** Indicative cost of building a 110 kV line, PLN per km (grid expert call, 04.12.2026). */
  linePlnPerKm: number;
  /** Indicative cost of an 800 mm² aluminium cable, PLN per km (grid expert meeting, 07.12.2026). */
  cablePlnPerKm: number;
}

export const DEFAULT_CONNECTION_RULES: ConnectionRules = {
  feePlnPerKw: 1,
  feeCapPln: 100_000,
  advancePlnPerKw: 60,
  advanceCapPln: 6_000_000,
  securityPlnPerKw: 30,
  securityMaxMw: 100,
  linePlnPerKm: 4_000_000,
  cablePlnPerKm: 6_700_000,
};

/** Indicative connection timing (grid expert meetings 07.12 and 10.12.2026). Same as `connection_timing` in scoring.yaml. */
export interface ConnectionTiming {
  conditionsDays: number;
  buildMonthsMin: number;
  buildMonthsMax: number;
  designPermitsMonths: number;
  mpzpChangeMonthsMax: number;
  transformerLeadMonths: number;
  cableLeadMonths: number;
  switchgearLeadMonths: number;
}

export const DEFAULT_CONNECTION_TIMING: ConnectionTiming = {
  conditionsDays: 150,
  buildMonthsMin: 6,
  buildMonthsMax: 12,
  designPermitsMonths: 12,
  mpzpChangeMonthsMax: 36,
  transformerLeadMonths: 24,
  cableLeadMonths: 18,
  switchgearLeadMonths: 18,
};

export interface ConnectionCost {
  fee: number;
  advance: number;
  security: number;
  /** Advance plus security: the money tied up while the project waits. The fee is spent, not frozen. */
  frozen: number;
  /** Fee plus frozen money. */
  total: number;
}

/** Costs for `mw` megawatts. A non-finite or non-positive power costs nothing. */
export function connectionCost(mw: number, rules: ConnectionRules = DEFAULT_CONNECTION_RULES): ConnectionCost {
  const kw = Number.isFinite(mw) && mw > 0 ? mw * 1000 : 0;
  const fee = Math.min(kw * rules.feePlnPerKw, rules.feeCapPln);
  const advance = Math.min(kw * rules.advancePlnPerKw, rules.advanceCapPln);
  const security = Math.min(kw, rules.securityMaxMw * 1000) * rules.securityPlnPerKw;
  return { fee, advance, security, frozen: advance + security, total: fee + advance + security };
}

/** Feature keys the line estimate measures from, with the Polish name of each target. Same as `LINE_TARGETS` in
 * api/dclh_api/mcp/tools_costs.py. */
export const LINE_TARGETS = {
  dist_line110_km: "najbliższej linii 110 kV",
  dist_gpz110_operator_km: "najbliższego GPZ operatora",
} as const;

export interface LineBuild {
  km: number;
  target: keyof typeof LINE_TARGETS;
  /** Overhead line: the lower end of the range. */
  pln: number;
  /** Aluminium cable: the upper end of the range. */
  plnCable: number;
}

/**
 * Indicative cost of building a 110 kV connection to the nearer of the 110 kV line and the operator GPZ: straight-line
 * distance × PLN/km for an overhead line and for an aluminium cable, so it underestimates the real route. Null when
 * neither distance is known.
 */
export function lineBuild(
  features: Record<string, { value: unknown } | undefined>,
  rules: ConnectionRules = DEFAULT_CONNECTION_RULES,
): LineBuild | null {
  let best: LineBuild | null = null;
  for (const target of Object.keys(LINE_TARGETS) as (keyof typeof LINE_TARGETS)[]) {
    const value = features[target]?.value;
    if (typeof value !== "number" || !Number.isFinite(value) || value < 0) continue;
    if (best === null || value < best.km) best = { km: value, target, pln: value * rules.linePlnPerKm, plnCable: value * rules.cablePlnPerKm };
  }
  return best;
}
