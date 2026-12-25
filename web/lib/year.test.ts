import { expect, test } from "bun:test";
import { biggestChanges, changeOf, monthCount, monthRanges, type YearCategory } from "./year";

const cat = (name: string, shared: number, before: number): YearCategory => ({ category_id: 1, name, total: shared, shared, before });

test("monthRanges", () => {
  expect(monthRanges([])).toBe("");
  expect(monthRanges([3])).toBe("מרץ");
  expect(monthRanges([1, 2, 3])).toBe("ינואר עד מרץ");
  expect(monthRanges([4, 5, 6, 9])).toBe("אפריל עד יוני וספטמבר");
  expect(monthRanges([1, 3, 5, 6])).toBe("ינואר, מרץ ומאי עד יוני");
});

test("changeOf", () => {
  expect(changeOf(1050, 1000)).toBeCloseTo(0.05);
  expect(changeOf(500, 0)).toBeNull();
  expect(changeOf(500, -20)).toBeNull();
});

test("biggestChanges: by shekels, small ones left out", () => {
  const cats = [cat("rent", 40000, 38000), cat("food", 9000, 4000), cat("new", 1500, 0), cat("trips", 0, 7000), cat("gym", 150, 100), cat("toys", 100, 260), cat("fuel", 900, 700)];
  const { ups, downs } = biggestChanges(cats);
  expect(ups.map((c) => c.name)).toEqual(["food", "rent", "new"]);
  expect(downs.map((c) => c.name)).toEqual(["trips", "toys"]);
});

test("monthCount", () => {
  expect([1, 2, 11].map(monthCount)).toEqual(["חודש אחד", "חודשיים", "11 חודשים"]);
});
