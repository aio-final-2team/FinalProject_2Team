import { useQuery } from "@tanstack/react-query";
import { useSession } from "@/app/session";
import { api } from "./client";

export type Dish = { name: string; marks: string; numbers: number[]; names: Record<string, string | null> };
export type Meal = { meal: string; dishes: Dish[]; status?: "confirmed" | "pending" };
export type MealDay = { date: string; meals: Meal[]; missing: string[] };

export const addDays = (iso: string, n: number) => {
  const d = new Date(iso);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
};

/** 그 주 월요일 */
export const mondayOf = (day: string) => addDays(day, -((new Date(day).getUTCDay() + 6) % 7));

export function useMeals(from: string, to: string, child?: string) {
  const { role, user } = useSession();
  const room = user?.classroom_ids?.[0];
  const target = role === "parent" ? child && `child_id=${child}` : room && `classroom_id=${room}`;
  const query = useQuery({
    enabled: !!target || role === "director",
    queryKey: ["meals", user?.id, target, from, to],
    queryFn: () => api<{ items: MealDay[] }>(`/api/v1/meals?from=${from}&to=${to}&${target ?? ""}`).then(r => r.items),
  });
  return { ...query, data: query.data ?? [] };
}

export function mealSummary(day: MealDay) {
  const text = (meal: string) => day.meals.find(m => m.meal === meal)?.dishes.map(d => d.name + d.marks).join(", ");
  const d = new Date(day.date);
  return { date: day.date, label: `${d.getUTCMonth() + 1}/${d.getUTCDate()}(${"일월화수목금토"[d.getUTCDay()]})`,
    lunch: text("점심") ?? "점심 확인 중", morning: text("오전 간식"), snack: text("오후 간식") ?? "" };
}

export function useNextMeal(today: string) {
  const q = useMeals(today, addDays(today, 14));
  const next = q.data[0];
  return { ...q, data: next ? { ...mealSummary(next), today: next.date === today } : null };
}

/** 번호가 하나도 없는 끼니. 아무 말이 없으면 알레르기 재료가 없다고 읽히니 표시가 없다고 적는다 */
export const NO_MARK = "알레르기 표시 없음";
export const noMark = (m: Meal) => m.dishes.length > 0 && !m.dishes.some((d) => d.numbers.length > 0);
