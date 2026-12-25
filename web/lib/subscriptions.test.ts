import { expect, test } from "bun:test";
import { cadenceLabel, formatPrice, risen, subscriptionCount, type Subscription } from "./subscriptions";

const sub = (label: string, yearly: number | null): Subscription => ({
  id: 1, merchant_key: label, label, category_name: null, cadence: "monthly", status: "confirmed", amount: 10, estimated: false, yearly: 120,
  last_date: "2026-10-15", next_date: "2026-11-15", late: false, account_label: null,
  rise: yearly == null ? null : { old: 10, new: 12, currency: "ILS", since: "2026-10-15", yearly },
});

test("formatPrice", () => {
  expect(formatPrice(54.9, "ILS").replace(/\s/g, " ")).toBe("54.9 ₪");
  expect(formatPrice(20, "USD").replace(/\s/g, " ")).toBe("20 $");
  expect(formatPrice(1234.5, "not a code")).toBe("1,234.5 not a code");
});

test("risen: from both lists, the biggest rise first", () => {
  expect(risen({ subscriptions: [sub("a", 24), sub("b", null)], bills: [sub("c", 300)] }).map((x) => x.label)).toEqual(["c", "a"]);
});

test("labels", () => {
  expect(cadenceLabel("bimonthly")).toBe("כל חודשיים");
  expect(cadenceLabel("other")).toBe("");
  expect([subscriptionCount(1), subscriptionCount(4)]).toEqual(["מנוי אחד", "4 מנויים"]);
});
