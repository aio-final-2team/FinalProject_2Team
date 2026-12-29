import type { CalendarItem } from "@/api/staff";
import type { Role } from "@/domain/types";

/** 원이 쉬는 날(휴원·방학)은 모든 반의 상담 후보·다음 등원일·통학버스를 바꿔서 원장님만 정하고 취소해요(12/28).
 *  담임도 하게 되돌리려면 여기와 서버의 CLOSED_DAY_ROLES(apps/api/app/core/calendar.py)에 "teacher"를 더하면 돼요. */
export const CLOSED_DAY_ROLES: ReadonlySet<Role> = new Set<Role>(["director"]);
export const canSetClosedDay = (role: Role | null) => !!role && CLOSED_DAY_ROLES.has(role);

/** 통신문끼리 날짜가 달라 같은 일정이 두 줄로 오면(겨울방학 24일·26일) 앞 날짜 한 줄로 합친다. 다른 날짜는 안내 줄에 남는다 */
export function mergeEvents(items: CalendarItem[]): CalendarItem[] {
  const kept = new Map<string, CalendarItem>();
  const out: CalendarItem[] = [];
  for (const e of items) {
    if (!e.conflict || !e.conflict_dates?.length) { out.push(e); continue; }
    const k = `${e.title}|${[...e.conflict_dates].sort().join(",")}`;
    const first = kept.get(k);
    if (!first) { const c = { ...e, sources: [...(e.sources ?? [])] }; kept.set(k, c); out.push(c); continue; }
    for (const src of e.sources ?? []) if (!first.sources.some((x) => x.document_id === src.document_id)) first.sources.push(src);
  }
  return out;
}
