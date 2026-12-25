// /progress/year (GET /progress/year): a year by month and category, beside the year before.
import { monthName } from "./format";

export type YearTotals = { income: number; spending: number; savings: number; net: number };
/** total: the year's; shared, before: this year's and last year's, in the months compared. */
export type YearCategory = { category_id: number | null; name: string; total: number; shared: number; before: number };
export type YearSummary = {
  year: number;
  years: number[]; // to choose from; empty: no complete month yet
  in_progress: boolean;
  months: ({ month: number; before: number | null } & YearTotals)[]; // complete ones; before: last year's spending
  totals: YearTotals;
  shared_months: number[]; // compared: both years have them, from all the main accounts
  shared: YearTotals;
  before: YearTotals;
  categories: YearCategory[]; // largest first
  limited_by: { label: string; since: string } | null; // why earlier months aren't compared
  start: string;
  end: string;
};

/** [4, 5, 6, 9] → "אפריל עד יוני וספטמבר". */
export function monthRanges(months: number[]): string {
  const runs: number[][] = [];
  for (const m of months) {
    const last = runs.at(-1);
    if (last && last[1] === m - 1) last[1] = m;
    else runs.push([m, m]);
  }
  const parts = runs.map(([a, b]) => (a === b ? monthName(a) : `${monthName(a)} עד ${monthName(b)}`));
  return parts.length < 2 ? (parts[0] ?? "") : `${parts.slice(0, -1).join(", ")} ו${parts.at(-1)}`;
}

/** Fraction changed (0.05 = 5% more), or null with nothing to compare to. */
export const changeOf = (now: number, before: number) => (before > 0 ? (now - before) / before : null);

/** Categories that moved the most in shekels, at least `min`. */
export function biggestChanges(cats: YearCategory[], n = 3, min = 100) {
  const diff = (c: YearCategory) => c.shared - c.before;
  return {
    ups: cats.filter((c) => diff(c) >= min).sort((a, b) => diff(b) - diff(a)).slice(0, n),
    downs: cats.filter((c) => diff(c) <= -min).sort((a, b) => diff(a) - diff(b)).slice(0, n),
  };
}

export const monthCount = (n: number) => (n === 1 ? "חודש אחד" : n === 2 ? "חודשיים" : `${n} חודשים`);
