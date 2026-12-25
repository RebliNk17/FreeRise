// /subscriptions (GET /subscriptions): what renews on its own and what it costs a year.

/** old, new: in the merchant's currency; yearly: shekels it adds a year. */
export type PriceRise = { old: number; new: number; currency: string; since: string; yearly: number };

export type Subscription = {
  id: number; // of the recurring item
  merchant_key: string;
  label: string;
  category_name: string | null;
  cadence: string;
  status: "pending" | "confirmed";
  amount: number; // one charge
  estimated: boolean; // it changes from bill to bill: the past year's average
  yearly: number;
  last_date: string;
  next_date: string;
  late: boolean; // next_date has passed
  account_label: string | null;
  rise: PriceRise | null; // in the past year
};

export type Subscriptions = {
  yearly: number;
  subscriptions: Subscription[];
  bills_yearly: number;
  bills: Subscription[]; // the other fixed charges
  stopped: Subscription[]; // not charged lately, in no total
};

const CADENCE: Record<string, string> = { monthly: "בחודש", bimonthly: "כל חודשיים", quarterly: "כל 3 חודשים", semiannual: "כל חצי שנה", annual: "פעם בשנה" };
export const cadenceLabel = (c: string) => CADENCE[c] ?? "";

/** A price in the merchant's own currency: "54.9 ₪", "20 $". */
export function formatPrice(n: number, currency: string): string {
  const digits = { minimumFractionDigits: 0, maximumFractionDigits: 2 };
  try {
    return new Intl.NumberFormat("he-IL", { style: "currency", currency, currencyDisplay: "narrowSymbol", ...digits }).format(n).replace(/[‎‏]/g, "");
  } catch {
    return `${new Intl.NumberFormat("he-IL", digits).format(n)} ${currency}`; // not an ISO code
  }
}

/** What got more expensive, the most expensive rise first. */
export const risen = (d: Pick<Subscriptions, "subscriptions" | "bills">) =>
  [...d.subscriptions, ...d.bills].flatMap((x) => (x.rise ? [{ ...x, rise: x.rise }] : [])).sort((a, b) => b.rise.yearly - a.rise.yearly);

/** "מנוי אחד", "7 מנויים". */
export const subscriptionCount = (n: number) => (n === 1 ? "מנוי אחד" : `${n} מנויים`);
