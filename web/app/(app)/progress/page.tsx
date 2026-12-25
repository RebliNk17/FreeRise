"use client";

import Link from "next/link";
import { CalendarRange, ChevronLeft } from "lucide-react";
import { MonthBars } from "@/components/charts/MonthBars";
import { Amount } from "@/components/Amount";
import { Card, Status } from "@/components/Card";
import type { Progress } from "@/lib/api";
import { formatDate, formatILS, monthName } from "@/lib/format";
import { useApi } from "@/lib/useApi";
import { ChangeRow } from "./ChangeRow";
import { HistoryChart } from "./HistoryChart";

export default function ProgressPage() {
  const { data, error } = useApi<Progress>("/progress");
  return (
    <div className="flex flex-col gap-4">
      <h1 className="page-title">המגמות שלי</h1>
      <Status loading={!data} error={error} empty={data && data.cycles.length === 0} />
      {data && data.cycles.length > 0 && <YearLink />}
      {data && data.cycles.length > 0 && <ProgressView p={data} />}
      {data && data.cycles.length > 0 && <HistoryChart />}
    </div>
  );
}

const YearLink = () => (
  <Link href="/progress/year" className="card flex min-h-16 items-center gap-3 p-4 hover:bg-sunken/50">
    <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-brand-soft text-brand">
      <CalendarRange size={19} aria-hidden />
    </span>
    <span className="min-w-0 flex-1">
      <span className="block font-bold">סיכום שנתי</span>
      <span className="block text-xs text-muted">לאן הלך הכסף השנה, לעומת השנה הקודמת</span>
    </span>
    <ChevronLeft size={18} className="shrink-0 text-muted" aria-hidden />
  </Link>
);

function ProgressView({ p }: { p: Progress }) {
  const n = p.cycles.length;
  const bars = p.cycles.map((c) => ({ key: c.cycle.start, label: monthName(c.cycle.label_month).slice(0, 3), full: `${monthName(c.cycle.label_month)} ${c.cycle.label_year}`, value: c.net }));
  const alt = `נשאר בסוף החודש: ${bars.map((b) => `${b.full} ${formatILS(b.value)}`).join(", ")}`;

  return (
    <>
      <div className="grid grid-cols-2 gap-3">
        <Stat label="ממוצע לחודש (נכנס פחות יצא)">
          <Amount value={p.avg_net} className={p.avg_net < 0 ? "text-danger" : ""} />
        </Stat>
        <Stat label="חודשים שנגמרו בפלוס">
          <span>
            {p.positive_cycles} מתוך {n}
          </span>
        </Stat>
        <Stat label="הפקדות לחיסכון בממוצע">
          <Amount value={p.savings_avg} plain />
          <span className="text-xs text-muted">
            סה״כ <Amount value={p.savings_total} plain />
          </span>
        </Stat>
        <Stat label={p.since ? `מצטבר מאז ${formatDate(p.since)}` : "מצטבר"}>
          <Amount value={p.cumulative_net} className={p.cumulative_net < 0 ? "text-danger" : ""} />
        </Stat>
      </div>

      <Card title={`איך נגמרו ${n} החודשים האחרונים`}>
        <MonthBars data={bars} kind="net" valueLabel="נשאר בסוף החודש" average={p.avg_net} ariaLabel={alt} />
      </Card>

      {p.increases.length + p.decreases.length > 0 && (
        <Card title="מה השתנה בהוצאות">
          <p className="text-xs text-muted">ממוצע חודשי ב-3 החודשים האחרונים לעומת 3 החודשים שלפניהם</p>
          <ul className="flex flex-col gap-2 text-sm">
            {[...p.increases, ...p.decreases].map((c) => (
              <ChangeRow key={c.category_id ?? "none"} {...c} />
            ))}
          </ul>
        </Card>
      )}
    </>
  );
}

function Stat({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <section className="card flex flex-col gap-1 p-4">
      <span className="text-xs text-muted">{label}</span>
      <span className="flex flex-col text-xl font-bold">{children}</span>
    </section>
  );
}
