import { addDays } from "@/api/meals";

/** 그 주 월요일 */
export const mondayOf = (day: string) => addDays(day, -((new Date(day).getUTCDay() + 6) % 7));

/** 기간·종류 고르기. 선생님 식단표·가정통신문의 WeekTabs와 같은 모양(12/21 성주) */
export function WeekTabs({ label, items, value, onPick }: { label: string; items: { k: string; label: string; sub?: string }[]; value: string; onPick: (k: string) => void }) {
  return (
    <div role="tablist" aria-label={label} style={{ display: "grid", gridTemplateColumns: `repeat(${items.length}, 1fr)`, gap: 4, padding: 4, borderRadius: 14, boxShadow: "inset 0 0 0 1px var(--line)" }}>
      {items.map((t) => {
        const on = value === t.k;
        return (
          <button key={t.k} type="button" role="tab" aria-selected={on} onClick={() => onPick(t.k)}
            style={{ minHeight: 40, padding: "7px 0", border: 0, borderRadius: 10, font: "inherit", cursor: "pointer", background: on ? "var(--surface)" : "transparent", boxShadow: on ? "var(--shadow)" : "none", color: "var(--ink)", display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: 1 }}>
            <span style={{ fontSize: 14, fontWeight: 700 }}>{t.label}</span>
            {t.sub && <span style={{ fontSize: 11, color: "var(--ink2)" }}>{t.sub}</span>}
          </button>
        );
      })}
    </div>
  );
}
