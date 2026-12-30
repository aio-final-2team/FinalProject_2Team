import type { Role } from "@/domain/types";
import type { CalendarItem } from "@/api/staff";

/** 번호 없는 옛 행은 각각 남겨요. 행 순서는 이 응답 안의 화면 키로만 써요. */
export function calendarConflicts<T extends Pick<CalendarItem, "conflict" | "conflict_group_id" | "event_id" | "candidate_id">>(items: T[]) {
  const groups = new Map<string, { event: T; items: T[] }>();
  items.forEach((event, index) => {
    if (!event.conflict) return;
    const key = event.conflict_group_id ? `conflict:${event.conflict_group_id}`
      : event.event_id ? `event:${event.event_id}` : event.candidate_id ? `candidate:${event.candidate_id}` : `row:${index}`;
    const group = groups.get(key);
    if (group) group.items.push(event);
    else groups.set(key, { event, items: [event] });
  });
  return [...groups].map(([key, group]) => ({ key, ...group }));
}

/** 원이 쉬는 날(휴원·방학)은 모든 반의 상담 후보·다음 등원일·통학버스를 바꿔서 원장님만 정하고 취소해요(12/28).
 *  담임도 하게 되돌리려면 여기와 서버의 CLOSED_DAY_ROLES(apps/api/app/core/calendar.py)에 "teacher"를 더하면 돼요. */
export const CLOSED_DAY_ROLES: ReadonlySet<Role> = new Set<Role>(["director"]);
export const canSetClosedDay = (role: Role | null) => !!role && CLOSED_DAY_ROLES.has(role);

/** 출처가 넘긴 달력 날짜. 없는 날이나 다른 형식은 오늘로 여는 기본 흐름을 쓴다. */
export const calendarDate = (value: string | null) => value && /^\d{4}-\d{2}-\d{2}$/.test(value)
  && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0, 10) === value ? value : null;
