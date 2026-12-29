/* 알레르기 번호 풀이(12/29 #740). 번호 이름은 서버(GET /meals의 names)가 정한 것만 쓴다.
   식단표 원문 화면에는 붙이지 않는다: 원이 번호를 다르게 쓰면 틀린 이름이 보일 수 있다. */
import type { MealDay } from "@/api/meals";

const num = (mark: string) => (/^\d/.test(mark) ? parseInt(mark, 10) : mark.charCodeAt(0) - 0x245f);

/** 음식 이름에 붙은 번호: 된장국⑤ · 된장국(5.6.) */
function marks(dishes: string) {
  const found = new Set<number>();
  for (const [part] of dishes.matchAll(/[①-⑳]|\(\s*\d{1,2}(?:\s*[.,]\s*\d{1,2})*\s*\.?\s*\)/g)) for (const [m] of part.matchAll(/[①-⑳]|\d+/g)) found.add(num(m));
  return [...found];
}

const line = (ns: number[], name: (n: number) => string) =>
  ns.length ? `알레르기 유발 식품 번호: ${ns.sort((a, b) => a - b).map((n) => `${n > 0 && n <= 20 ? String.fromCharCode(0x245f + n) : `(${n})`}${name(n)}`).join(" ")}` : null;

/** 주간 식단·알림장: 서버가 준 이름만 쓴다. 서버가 이름을 못 정했거나 자료마다 다르면 확인 중이라고 쓴다.
    meal은 알림장 식단 줄. 주면 그 줄에 적힌 번호를 모두 쓰고, 서버가 모르는 번호도 확인 중으로 남긴다 */
export function mealLegend(days: MealDay[], meal?: string) {
  const names = new Map<number, Set<string | null>>();
  for (const d of days.flatMap((x) => x.meals).flatMap((m) => m.dishes)) for (const [n, name] of Object.entries(d.names)) names.set(+n, (names.get(+n) ?? new Set()).add(name));
  const only = meal === undefined ? null : marks(meal);
  if (!names.size) return null;
  return line(only ?? [...names.keys()], (n) => { const [name, other] = names.get(n) ?? []; return name && other === undefined ? name : "(원에 확인 중)"; });
}
