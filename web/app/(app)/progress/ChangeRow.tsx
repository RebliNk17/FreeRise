import { Amount } from "@/components/Amount";
import { categoryLabel } from "@/lib/format";

/** A category that moved: ▲ name, before ← now, +12% ("חדש" with nothing before). */
export function ChangeRow({ name, previous, current }: { name: string; previous: number; current: number }) {
  const up = current > previous;
  const pct = previous > 0 ? Math.round(((current - previous) / previous) * 100) : null;
  return (
    <li className="flex items-baseline gap-2">
      <span className={up ? "text-danger" : "text-positive"} role="img" aria-label={up ? "עלייה" : "ירידה"}>
        {up ? "▲" : "▼"}
      </span>
      <span className="flex-1 truncate">{categoryLabel(name)}</span>
      <span className="text-xs text-muted">
        <Amount value={previous} plain /> ← <Amount value={current} plain />
      </span>
      <span dir={pct == null ? "rtl" : "ltr"} className={`w-14 text-end font-semibold tabular-nums ${up ? "text-danger" : "text-positive"}`}>
        {pct == null ? "חדש" : `${up ? "+" : ""}${pct}%`}
      </span>
    </li>
  );
}
