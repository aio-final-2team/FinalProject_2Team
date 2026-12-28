import type { Role } from "@/domain/types";

/** 원이 쉬는 날(휴원·방학)은 모든 반의 상담 후보·다음 등원일·통학버스를 바꿔서 원장님만 정하고 취소해요(12/28).
 *  담임도 하게 되돌리려면 여기와 서버의 CLOSED_DAY_ROLES(apps/api/app/core/calendar.py)에 "teacher"를 더하면 돼요. */
export const CLOSED_DAY_ROLES: ReadonlySet<Role> = new Set<Role>(["director"]);
export const canSetClosedDay = (role: Role | null) => !!role && CLOSED_DAY_ROLES.has(role);
