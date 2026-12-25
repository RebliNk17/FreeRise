"use client";

import { useState } from "react";
import Link from "next/link";
import { ChevronLeft } from "lucide-react";
import { Money } from "@/components/Amount";
import { send } from "@/lib/api";
import { monthName } from "@/lib/format";
import { forecastTone, type HomeData } from "@/lib/home";
import { useHome } from "./context";
import { Expander } from "./Expander";
import { Illustration } from "./illustrations";

const PILL = "flex w-fit items-center gap-1 rounded-xl border border-border px-3.5 py-2 text-sm font-bold hover:bg-sunken";

/** Current cycle only: the month-end forecast, this week's allowance, then the month-end goal card (editable). */
export function WeeklySummary({ s }: { s: NonNullable<HomeData["summary"]> }) {
  const over = s.week_left < 0;
  return (
    <>
      <ForecastCard s={s} />
      <section className="card overflow-hidden">
        <div className="flex flex-col gap-3 p-5">
          <h2 className="text-xl leading-snug font-bold">{over ? "בכמה חרגנו בהוצאות המשתנות השבוע?" : "כמה כסף נשאר להוציא על הוצאות משתנות השבוע?"}</h2>
          <Money value={Math.abs(s.week_left)} className={`self-start text-[44px] leading-none font-light ${over ? "text-danger" : ""}`} />
        </div>
        {s.next_week_allowance ? (
          <div className="border-t border-hairline px-5 py-3 text-sm">
            <p className="font-bold">הוצאות משתנות של שבוע הבא</p>
            <Money value={s.next_week_allowance} />
          </div>
        ) : null}
      </section>
      <GoalCard s={s} />
    </>
  );
}

// The big number is large text (3:1 is enough), so it takes the bright chart green, not the darker small-text one.
const TONE = { good: "text-positive-fill", short: "text-sun-strong", minus: "text-danger" } as const;

/** RiseUp's headline: where the cycle is heading (the same forecast as the Telegram report),
 * and what's left on the "הוצאות משתנות" card until the cycle ends. */
function ForecastCard({ s }: { s: NonNullable<HomeData["summary"]> }) {
  const { cycle, variable } = useHome().data;
  const month = monthName(cycle.label_month);
  const left = Math.max(0, variable.allowance - variable.spent);
  const tone = forecastTone(s.month_end, s.goal);
  const pace = s.month_end_pace === "mixed" ? "לפי קצב ההוצאות החודש ובחודשים הקודמים" : "בקצב ההוצאות הנוכחי";
  return (
    <section className="card overflow-hidden">
      <div className="flex flex-col gap-3 p-5">
        <h2 className="text-xl leading-snug font-bold">איך צפוי להסתיים התזרים של {month}?</h2>
        <Money value={s.month_end} className={`self-start text-[44px] leading-none font-light ${TONE[tone]}`} />
        <p className="-mt-1 text-sm text-muted">
          {tone === "minus" ? (
            `${pace}, ההוצאות יעלו על ההכנסות, והחודש ייגמר במינוס.`
          ) : tone === "short" ? (
            <>
              {pace}, החודש ייגמר בפלוס, אבל <Money value={s.goal - s.month_end} className="font-semibold text-text" /> מתחת ליעד.
            </>
          ) : s.goal > 0 ? (
            <>
              {pace}, החודש ייגמר בפלוס, מעל היעד של <Money value={s.goal} className="font-semibold text-text" />.
            </>
          ) : (
            `${pace}, ההכנסות יעלו על ההוצאות, והחודש ייגמר בפלוס.`
          )}
        </p>
        <Link href="/balance" className={PILL}>
          ומה מצב העו״ש? <ChevronLeft size={16} aria-hidden />
        </Link>
      </div>
      <ForecastMath s={s} />
      <div className="border-t border-hairline px-5 py-3 text-sm">
        <p className={`font-bold ${left > 0 ? "" : "text-danger"}`}>
          נשארו <Money value={left} className={left > 0 ? "text-positive" : ""} /> הוצאות משתנות
        </p>
        <p>להוציא עד סוף {month}</p>
      </div>
    </section>
  );
}

/** How the forecast is reached. Its variable line is the pace, so it differs from the plan the
 * other cards show (what may be spent to end at the goal); the plan's amount sits beside it. */
function ForecastMath({ s }: { s: NonNullable<HomeData["summary"]> }) {
  const rows: [React.ReactNode, number][] = [
    ["הכנסות צפויות", s.month_end_income],
    ["הוצאות קבועות ועמלות", -s.month_end_fixed],
    [
      <>
        הוצאות משתנות {s.month_end_pace === "mixed" ? "לפי הקצב החודש ובחודשים הקודמים" : "בקצב של החודש"}
        <span className="block text-xs text-muted">
          בתוכנית: <Money value={s.variable_allowance} />
        </span>
      </>,
      -s.month_end_variable,
    ],
  ];
  return (
    <Expander className="border-t border-hairline px-3" buttonClassName="flex min-h-12 px-2" label={<span className="text-sm font-bold">איך חישבנו?</span>}>
      <dl className="flex flex-col divide-y divide-hairline px-2 pb-2 text-sm">
        {rows.map(([label, value], i) => (
          <div key={i} className="flex min-h-11 items-center gap-3 py-1.5">
            <dt className="flex-1">{label}</dt>
            <dd>
              <Money value={value} className="font-semibold" />
            </dd>
          </div>
        ))}
        <div className="flex min-h-11 items-center gap-3 py-1.5 font-bold">
          <dt className="flex-1">סוף החודש</dt>
          <dd>
            <Money value={s.month_end} />
          </dd>
        </div>
      </dl>
      {s.month_end_pace === "mixed" && <p className="px-2 pb-3 text-xs text-muted">קנייה גדולה נספרת פעם אחת, ולא כאילו היא תחזור על עצמה עד סוף החודש.</p>}
    </Expander>
  );
}

function GoalCard({ s }: { s: NonNullable<HomeData["summary"]> }) {
  const { mutate } = useHome();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState("");
  const [bad, setBad] = useState(false);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    const amount = Number(value);
    if (value.trim() === "" || !Number.isFinite(amount) || amount < 0) return setBad(true);
    setEditing(false);
    setBad(false);
    mutate(
      (d) =>
        d.summary
          ? {
              ...d,
              summary: {
                ...d.summary,
                goal_personal: amount,
                goal: amount + d.summary.goal_plans,
              },
            }
          : d,
      () => send("PUT", "/plan/goal", { amount }),
    );
  }

  return (
    <section id="goal" className="card scroll-mt-20 overflow-hidden">
      <div className="flex flex-col gap-3 p-5">
        <p className="text-sm text-muted">היעד החודשי</p>
        <h2 className="text-xl leading-snug font-bold">כמה אני רוצה להשאיר בצד בסוף החודש?</h2>
        <div className="flex items-end gap-3">
          <div className="flex min-w-0 flex-1 flex-col gap-3">
            {editing ? (
              <form onSubmit={save} className="flex flex-wrap gap-2">
                {s.goal_plans > 0 && (
                  <p className="w-full text-[13px] text-muted">
                    בנוסף ל-
                    <Money value={s.goal_plans} /> של התוכניות
                  </p>
                )}
                <input
                  type="number"
                  required
                  min={0}
                  step="any"
                  inputMode="numeric"
                  dir="ltr"
                  className="input min-h-11 max-w-36 flex-1"
                  value={value}
                  onChange={(e) => setValue(e.target.value)}
                  aria-label="יעד אישי לסוף החודש"
                  autoFocus
                  onFocus={(e) => e.target.select()}
                />
                <button className="btn min-h-11">שמירה</button>
                <button type="button" className="btn-ghost" onClick={() => setEditing(false)}>
                  ביטול
                </button>
              </form>
            ) : (
              <>
                <Money value={s.goal} className="self-start text-3xl font-bold text-sun-strong" />
                {s.goal_plans > 0 && (
                  <p className="-mt-2 text-xs text-muted">
                    אישי <Money value={s.goal_personal} /> + תוכניות <Money value={s.goal_plans} />
                  </p>
                )}
                <button
                  type="button"
                  className="btn flex w-fit min-h-10 items-center gap-1 px-4"
                  onClick={() => {
                    setValue(String(s.goal_personal));
                    setEditing(true);
                  }}
                >
                  בחירת יעד <ChevronLeft size={16} aria-hidden />
                </button>
              </>
            )}
            {bad && (
              <p className="text-sm font-semibold text-danger" role="alert">
                יש להזין סכום חיובי.
              </p>
            )}
          </div>
          <div className="w-28 shrink-0">
            <Illustration name="coin" active />
          </div>
        </div>
      </div>
      <Expander className="border-t border-hairline px-3" buttonClassName="flex min-h-12 px-2" label={<span className="text-sm font-bold">לתכנן קדימה</span>}>
        <div className="flex flex-col gap-2 px-2 pb-4 text-sm">
          <p className="text-muted">התוכניות הגדולות עוזרות להבין כמה לשים בצד כל חודש כדי להגשים אותן, ולעקוב אחרי ההתקדמות בקלות.</p>
          <Link href="/plans" className="link flex items-center gap-1 font-bold">
            {s.goal_plans > 0 ? "לתוכניות הגדולות" : "להוספת תוכניות גדולות"} <ChevronLeft size={16} aria-hidden />
          </Link>
        </div>
      </Expander>
    </section>
  );
}
