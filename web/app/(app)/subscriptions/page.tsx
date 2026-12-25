"use client";

import { createElement, useState } from "react";
import Link from "next/link";
import { Repeat, Search, Undo2 } from "lucide-react";
import { Money } from "@/components/Amount";
import { Card, EmptyState, Status } from "@/components/Card";
import { categoryIcon } from "@/components/CategoryIcon";
import { Expander } from "@/components/home/Expander";
import { send } from "@/lib/api";
import { categoryLabel, formatDate } from "@/lib/format";
import { searchHref } from "@/lib/search";
import { cadenceLabel, formatPrice, risen, subscriptionCount, type PriceRise, type Subscription, type Subscriptions } from "@/lib/subscriptions";
import { useApi } from "@/lib/useApi";

export default function SubscriptionsPage() {
  const { data, error, reload } = useApi<Subscriptions>("/subscriptions");
  const [removed, setRemoved] = useState<Subscription | null>(null);
  const [failed, setFailed] = useState(false);

  async function setStatus(x: Subscription, status: string, then: Subscription | null) {
    setFailed(false);
    try {
      await send("PUT", `/recurring/${x.id}`, { status });
      setRemoved(then);
    } catch {
      setFailed(true);
    }
    reload();
  }
  const remove = (x: Subscription) => setStatus(x, "dismissed", x);

  return (
    <div className="flex flex-col gap-4">
      <h1 className="page-title">מנויים</h1>
      <Status loading={!data && !error} error={error} />
      {failed && (
        <p className="rounded-2xl bg-danger-soft px-4 py-3 text-sm font-semibold text-danger-strong" role="alert">
          השמירה נכשלה. נסו שוב.
        </p>
      )}
      {removed && (
        <div className="card flex items-center gap-3 p-3 ps-4 text-sm" role="status">
          <span className="min-w-0 flex-1">
            <b>{removed.label}</b> כבר לא נחשב הוצאה קבועה.
          </span>
          <button type="button" className="btn-ghost" onClick={() => setStatus(removed, removed.status, null)}>
            <Undo2 size={16} aria-hidden /> ביטול
          </button>
        </div>
      )}
      {data && <View d={data} onRemove={remove} />}
    </div>
  );
}

function View({ d, onRemove }: { d: Subscriptions; onRemove: (x: Subscription) => void }) {
  const up = risen(d);
  if (!d.subscriptions.length && !d.bills.length && !d.stopped.length)
    return (
      <EmptyState text="עוד לא זיהינו חיובים קבועים. אחרי כמה חיובים דומים מאותו בית עסק הם יופיעו כאן.">
        <Link href="/accounts" className="btn">
          לחשבונות וחיבורים
        </Link>
      </EmptyState>
    );
  return (
    <>
      <Card>
        {d.subscriptions.length ? (
          <>
            <p className="text-sm text-muted">המנויים שלכם עולים בשנה</p>
            <Money value={d.yearly} className="self-start text-[40px] leading-tight font-extrabold" />
            <p className="text-sm text-muted">
              בערך <Money value={Math.round((d.yearly / 12) * 100) / 100} className="font-semibold text-text" /> בחודש · {subscriptionCount(d.subscriptions.length)}
            </p>
          </>
        ) : (
          <p className="text-sm text-muted">לא זיהינו מנויים. החיובים הקבועים האחרים למטה.</p>
        )}
      </Card>

      {up.length > 0 && (
        <Card title="מה התייקר בשנה האחרונה">
          <ul className="flex flex-col divide-y divide-hairline text-sm">
            {up.map((x) => (
              <li key={x.id} className="flex items-center gap-3 py-2.5">
                <span className="min-w-0 flex-1">
                  <span dir="auto" className="block w-fit max-w-full truncate font-bold">
                    {x.label}
                  </span>
                  <span className="block text-xs text-muted">
                    <Rise r={x.rise} />
                  </span>
                </span>
                <span className="flex shrink-0 flex-col items-end">
                  <Money value={x.rise.yearly} className="font-bold text-danger" />
                  <span className="text-[11px] text-muted">עוד בשנה</span>
                </span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {d.subscriptions.length > 0 && (
        <Card title="כל המנויים">
          <List items={d.subscriptions} onRemove={onRemove} />
        </Card>
      )}

      {d.bills.length > 0 && (
        <Folded title="חיובים קבועים אחרים" sub={<>משכנתא, ביטוחים, חשבונות הבית ועוד · <Money value={d.bills_yearly} /> בשנה</>} open={!d.subscriptions.length}>
          <List items={d.bills} onRemove={onRemove} />
        </Folded>
      )}

      {d.stopped.length > 0 && (
        <Folded title="לא חויבו לאחרונה" sub="אולי ביטלתם, או שהחיוב עבר לכרטיס שלא מחובר. לא נספרים בסכומים.">
          <List items={d.stopped} onRemove={onRemove} />
        </Folded>
      )}

      <Expander className="px-1" buttonClassName="flex min-h-11 px-2" label={<span className="text-sm font-semibold text-muted">איך חישבנו?</span>}>
        <ul className="flex list-disc flex-col gap-1.5 ps-7 pe-2 pb-2 text-xs text-muted">
          <li>מנוי הוא חיוב שחוזר על עצמו בקטגוריות דיגיטל ותקשורת, או חיוב חוזר בסכום קבוע בספורט, בפנאי, בקניות או בלי קטגוריה. כל השאר הם חיובים קבועים אחרים.</li>
          <li>העלות השנתית היא הסכום של חיוב אחד כפול מספר החיובים בשנה. כשהסכום משתנה מחיוב לחיוב (≈), לפי הממוצע של השנה האחרונה.</li>
          <li>&quot;התייקר&quot; הוא מחיר שהיה קבוע ועלה. במנוי במטבע חוץ משווים את המחיר במטבע המקורי, כך ששינוי בשער לא נחשב התייקרות.</li>
          <li>מנוי בקטגוריה הלא נכונה? פותחים אחד מהחיובים שלו ומשנים לו קטגוריה.</li>
        </ul>
      </Expander>
    </>
  );
}

function Folded({ title, sub, open = false, children }: { title: string; sub: React.ReactNode; open?: boolean; children: React.ReactNode }) {
  return (
    <section className="card p-2">
      <Expander
        defaultOpen={open}
        buttonClassName="flex min-h-14 px-2 py-2"
        label={
          <span className="block">
            <span className="block font-display text-[17px] font-bold">{title}</span>
            <span className="block text-xs text-muted">{sub}</span>
          </span>
        }
      >
        <div className="border-t border-hairline px-2 pt-1">{children}</div>
      </Expander>
    </section>
  );
}

const List = ({ items, onRemove }: { items: Subscription[]; onRemove: (x: Subscription) => void }) => (
  <ul className="flex flex-col divide-y divide-hairline">
    {items.map((x) => (
      <li key={x.id}>
        <Row x={x} onRemove={() => onRemove(x)} />
      </li>
    ))}
  </ul>
);

/** One charge: what it costs a year; opens to its dates, card and actions. */
function Row({ x, onRemove }: { x: Subscription; onRemove: () => void }) {
  const facts: [string, React.ReactNode][] = [
    [x.late ? "היה צפוי לרדת" : "החיוב הבא", <span key="n" dir="ltr">{formatDate(x.next_date)}</span>],
    [
      "חויב לאחרונה",
      <span key="l">
        <span dir="ltr">{formatDate(x.last_date)}</span>
        {x.account_label && ` · ${x.account_label}`}
      </span>,
    ],
    ["קטגוריה", categoryLabel(x.category_name)],
  ];
  return (
    <Expander
      buttonClassName="flex min-h-14 px-1 py-2.5"
      label={
        <span className="flex items-center gap-3">
          <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-brand-soft text-brand">
            {createElement(x.category_name ? categoryIcon(x.category_name) : Repeat, { size: 17, "aria-hidden": true })}
          </span>
          <span className="min-w-0 flex-1">
            <span className="flex items-center gap-2">
              {/* dir: a long English name loses its end, not its beginning */}
              <span dir="auto" className="truncate text-sm font-bold">
                {x.label}
              </span>
              {x.rise && <span className="shrink-0 rounded-full bg-danger-soft px-2 py-0.5 text-[11px] font-bold text-danger-strong">התייקר</span>}
            </span>
            <span className="block text-xs text-muted">
              {x.estimated && "≈ "}
              <Money value={x.amount} /> {cadenceLabel(x.cadence)}
            </span>
          </span>
          <span className="flex shrink-0 flex-col items-end">
            <Money value={x.yearly} className="text-sm font-bold" />
            <span className="text-[11px] text-muted">בשנה</span>
          </span>
        </span>
      }
    >
      <div className="mb-3 flex flex-col gap-3 rounded-2xl bg-bg p-3 text-sm">
        {x.rise && (
          <p>
            <Rise r={x.rise} />, עוד <Money value={x.rise.yearly} className="font-bold text-danger" /> בשנה.
          </p>
        )}
        <dl className="flex flex-col gap-1.5">
          {facts.map(([k, v]) => (
            <div key={k} className="flex justify-between gap-3">
              <dt className="text-muted">{k}</dt>
              <dd className="text-end font-semibold">{v}</dd>
            </div>
          ))}
        </dl>
        <div className="flex flex-wrap gap-2">
          <Link href={searchHref({ q: x.merchant_key })} className="btn-secondary flex-1">
            <Search size={16} aria-hidden /> כל החיובים
          </Link>
          <button type="button" className="btn-secondary flex-1 text-danger" onClick={onRemove}>
            זו לא הוצאה קבועה
          </button>
        </div>
      </div>
    </Expander>
  );
}

/** "עלה מ־54.9 ₪ ל־69.9 ₪ ב־15.10.26" */
const Rise = ({ r }: { r: PriceRise }) => (
  <>
    עלה מ־<Price n={r.old} currency={r.currency} /> ל־<Price n={r.new} currency={r.currency} /> ב־<span dir="ltr">{formatDate(r.since)}</span>
  </>
);

const Price = ({ n, currency }: { n: number; currency: string }) => (
  <span dir="ltr" className="font-display whitespace-nowrap tabular-nums">
    {formatPrice(n, currency)}
  </span>
);
