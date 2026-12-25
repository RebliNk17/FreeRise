"use client";

import { createElement, useState } from "react";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { MonthBars } from "@/components/charts/MonthBars";
import { Money } from "@/components/Amount";
import { Card, ProgressBar, Status } from "@/components/Card";
import { categoryIcon } from "@/components/CategoryIcon";
import { categoryLabel, formatDate, formatILS, monthName } from "@/lib/format";
import { searchHref } from "@/lib/search";
import { useApi } from "@/lib/useApi";
import { biggestChanges, changeOf, monthCount, monthRanges, type YearCategory, type YearSummary } from "@/lib/year";
import { ChangeRow } from "../ChangeRow";

export default function YearPage() {
  const [picked, setPicked] = useState<number | null>(null);
  const { data, error } = useApi<YearSummary>(`/progress/year${picked ? `?year=${picked}` : ""}`);
  const [seen, setSeen] = useState<YearSummary>(); // keeps the year buttons in place while another year loads
  if (data && data !== seen) setSeen(data);
  const years = seen?.years ?? [];
  const current = picked ?? seen?.year;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-2.5">
        <Link href="/progress" className="icon-btn" aria-label="חזרה למגמות שלי">
          <ArrowRight size={18} />
        </Link>
        <h1 className="page-title">סיכום שנתי</h1>
      </div>
      {years.length > 1 && (
        <div role="group" aria-label="שנה" className="flex flex-wrap gap-1.5">
          {years.toReversed().map((y) => (
            <button key={y} type="button" aria-pressed={y === current} className={`chip min-h-11 px-4 text-sm ${y === current ? "bg-brand-fill text-brand-fg" : "bg-sunken text-text"}`} onClick={() => setPicked(y)}>
              {y}
            </button>
          ))}
        </div>
      )}
      <Status loading={!data && !error} error={error} />
      {data && (data.months.length ? <YearView key={data.year} y={data} /> : <p className="card p-5 text-muted">עוד אין חודש שלם לסכם. הסיכום יתחיל כשהחודש הנוכחי יסתיים.</p>)}
    </div>
  );
}

function YearView({ y }: { y: YearSummary }) {
  const last = y.year - 1;
  const compared = y.shared_months.length > 0;
  const allCompared = compared && y.shared_months.length === y.months.length;
  const better = y.shared.net - y.before.net;
  const { ups, downs } = biggestChanges(y.categories);
  const bars = y.months.map((m) => ({ key: String(m.month), label: monthName(m.month).slice(0, 3), full: `${monthName(m.month)} ${y.year}`, value: m.spending, expected: m.before ?? undefined }));
  const alt = `הוצאות לפי חודש: ${bars.map((b) => `${b.full} ${formatILS(b.value)}${b.expected != null ? ` (ב־${last}: ${formatILS(b.expected)})` : ""}`).join(", ")}`;
  const dearest = y.months.reduce((a, b) => (b.spending > a.spending ? b : a));
  const best = y.months.reduce((a, b) => (b.net > a.net ? b : a));

  return (
    <>
      <p className="-mt-1 px-1 text-sm text-muted">
        {y.in_progress && `${y.year} עד עכשיו: `}
        {monthCount(y.months.length)} {y.months.length === 1 ? "שהסתיים" : "שהסתיימו"}
        {allCompared ? `, לעומת אותם חודשים ב־${last}.` : compared ? `. ההשוואה ל־${last} היא על ${monthRanges(y.shared_months)}.` : `. אין נתונים מ־${last} להשוואה.`}
        {y.limited_by && ` הנתונים של ${y.limited_by.label} מתחילים ב־${formatDate(y.limited_by.since)}.`}
      </p>

      <div className="grid grid-cols-2 gap-3">
        <Stat label="הכנסות" value={y.totals.income} change={compared ? changeOf(y.shared.income, y.before.income) : null} upIsGood year={last} />
        <Stat label="הוצאות" value={y.totals.spending} change={compared ? changeOf(y.shared.spending, y.before.spending) : null} year={last} />
        <Stat label="הפקדות לחיסכון" value={y.totals.savings} change={compared ? changeOf(y.shared.savings, y.before.savings) : null} upIsGood year={last} />
        <Stat label={y.totals.net < 0 ? "חסר בסוף" : "נשאר אחרי הכול"} value={y.totals.net} danger={y.totals.net < 0}>
          {compared && Math.abs(better) >= 1 && (
            <>
              <b className={better > 0 ? "text-positive" : "text-danger"}>
                <Money value={Math.round(Math.abs(better))} /> {better > 0 ? "יותר" : "פחות"}
              </b>{" "}
              מ־{last}
            </>
          )}
        </Stat>
      </div>

      <Card title="הוצאות לפי חודש">
        <MonthBars data={bars} valueLabel="יצא" expectedLabel={`ב־${last}`} expectedFill="var(--border)" ariaLabel={alt} />
        {compared && <p className="text-xs text-muted">העמודה שמאחור היא אותו חודש ב־{last}. באדום: חודש שיצא בו יותר.</p>}
        {y.months.length > 2 && (
          <dl className="grid grid-cols-2 gap-3 border-t border-hairline pt-3 text-sm">
            <Fact label="החודש היקר ביותר" month={dearest.month} value={dearest.spending} />
            <Fact label={best.net < 0 ? "החודש עם המינוס הקטן ביותר" : "החודש שנשאר בו הכי הרבה"} month={best.month} value={best.net} />
          </dl>
        )}
      </Card>

      {ups.length + downs.length > 0 && (
        <Card title={`מה השתנה לעומת ${last}`}>
          <p className="text-xs text-muted">סך ההוצאות על {monthRanges(y.shared_months)}, בכל אחת מהשנים</p>
          <ul className="flex flex-col gap-2 text-sm">
            {[...ups, ...downs].map((c) => (
              <ChangeRow key={c.category_id ?? "none"} name={c.name} previous={c.before} current={c.shared} />
            ))}
          </ul>
        </Card>
      )}

      <Categories y={y} />
    </>
  );
}

/** up/down against last year; red when it's the bad direction. */
function Stat({ label, value, change = null, upIsGood = false, danger = false, year, children }: { label: string; value: number; change?: number | null; upIsGood?: boolean; danger?: boolean; year?: number; children?: React.ReactNode }) {
  const pct = change == null ? null : Math.round(Math.abs(change) * 100);
  return (
    <section className="card flex flex-col gap-1 p-4">
      <span className="text-xs text-muted">{label}</span>
      <Money value={value} className={`self-start text-xl font-bold ${danger ? "text-danger" : ""}`} />
      <span className="text-xs text-muted">
        {pct == null ? (
          children
        ) : pct === 0 ? (
          `כמו ב־${year}`
        ) : (
          <>
            <b className={change! > 0 === upIsGood ? "text-positive" : "text-danger"}>
              {pct}% {change! > 0 ? "יותר" : "פחות"}
            </b>{" "}
            מ־{year}
          </>
        )}
      </span>
    </section>
  );
}

const Fact = ({ label, month, value }: { label: string; month: number; value: number }) => (
  <div>
    <dt className="text-xs text-muted">{label}</dt>
    <dd>
      <b>{monthName(month)}</b> · <Money value={value} />
    </dd>
  </div>
);

const SHOWN = 8;

/** Where the money went, largest first; a row opens the year's transactions of that category. */
function Categories({ y }: { y: YearSummary }) {
  const [all, setAll] = useState(false);
  const cats = y.categories.filter((c) => c.total > 0);
  if (!cats.length) return null;
  return (
    <Card title="לאן הלך הכסף">
      <ul className="flex flex-col divide-y divide-hairline">
        {(all ? cats : cats.slice(0, SHOWN)).map((c) => (
          <li key={c.category_id ?? "none"}>
            <CategoryRow c={c} y={y} max={cats[0].total} />
          </li>
        ))}
      </ul>
      {cats.length > SHOWN && (
        <button type="button" className="btn-ghost" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? "פחות" : `עוד ${cats.length - SHOWN} קטגוריות`}
        </button>
      )}
    </Card>
  );
}

function CategoryRow({ c, y, max }: { c: YearCategory; y: YearSummary; max: number }) {
  const row = (
    <span className="flex items-center gap-3 px-1 py-2.5">
      <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-brand-soft text-brand">{createElement(categoryIcon(c.name), { size: 17, "aria-hidden": true })}</span>
      <span className="flex min-w-0 flex-1 flex-col gap-1.5">
        <span className="flex items-baseline justify-between gap-2 text-sm">
          <b className="truncate">{categoryLabel(c.name)}</b>
          <Money value={c.total} className="font-bold" />
        </span>
        <ProgressBar percent={(c.total / max) * 100} label={`${Math.round((c.total / y.totals.spending) * 100)}% מההוצאות`} />
        <span className="flex justify-between gap-2 text-xs text-muted">
          <span>
            בממוצע <Money value={Math.round(c.total / y.months.length)} /> בחודש
          </span>
          <span>{Math.round((c.total / y.totals.spending) * 100)}% מההוצאות</span>
        </span>
      </span>
    </span>
  );
  if (c.category_id == null) return row;
  return (
    <Link href={searchHref({ category_id: c.category_id, from: y.start, to: y.end })} className="block rounded-xl hover:bg-sunken/50">
      {row}
    </Link>
  );
}
