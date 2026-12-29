import { addDays, mondayOf } from "@/api/meals";
import { range } from "@/v2/live/when";

/** 자료 목록 묶음(12/29 성주): 이번 주 → 다음 주 → 이전. 적용 시작일로 나누고 묶음 안은 최신순, 한 자료는 한 묶음에만.
    다음 주보다 뒤에 시작하는 자료가 있으면 '다음 주 이후'라고 쓴다 */
export function docSpans<T extends { effective_from: string }>(docs: T[], today: string) {
  const mon = mondayOf(today), next = addDays(mon, 7), later = addDays(mon, 14);
  const rows = [...docs].sort((a, b) => b.effective_from.localeCompare(a.effective_from));
  const ahead = rows.filter((d) => d.effective_from >= next);
  return [
    { key: "this", label: `이번 주 (${range(mon, addDays(next, -1))})`, rows: rows.filter((d) => d.effective_from >= mon && d.effective_from < next) },
    { key: "next", label: ahead.some((d) => d.effective_from >= later) ? "다음 주 이후" : `다음 주 (${range(next, addDays(later, -1))})`, rows: ahead },
    { key: "before", label: "이전", rows: rows.filter((d) => d.effective_from < mon) },
  ].filter((s) => s.rows.length > 0);
}
/** '이전'에서 먼저 보이는 수 */
export const BEFORE_FIRST = 5;
