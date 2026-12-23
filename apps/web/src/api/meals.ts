import { useQueries } from "@tanstack/react-query";
import { api } from "./client";
import { useDocuments, type Doc } from "./documents";

/** 식단표 자료(API 29)의 본문 표에서 날짜별 점심·오후 간식을 읽는다. 표 모양: | 11-30(월) | 점심 | 간식 | */
export type MealDay = { date: string; label: string; lunch: string; snack: string };

const DAY = ["일", "월", "화", "수", "목", "금", "토"];
/** 마크다운 강조(**)와 겹친 공백을 걷어 낸다 */
export const plain = (s: string) => s.replace(/\*\*/g, "").replace(/\s+/g, " ").trim();

const addDays = (iso: string, n: number) => {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
};

export function parseMenu(content: string, year: number): MealDay[] {
  const out: MealDay[] = [];
  for (const line of content.split("\n")) {
    const m = line.match(/^\|\s*(\d{2})-(\d{2})\([월화수목금토일]\)\s*\|(.+)\|(.*)\|\s*$/);
    if (!m) continue;
    const date = `${year}-${m[1]}-${m[2]}`;
    const dow = DAY[new Date(`${date}T00:00:00Z`).getUTCDay()];
    out.push({ date, label: `${Number(m[1])}/${Number(m[2])}(${dow})`, lunch: plain(m[3]), snack: plain(m[4]) });
  }
  return out;
}

/** 목록은 서버에서 등록 최신순으로 받는다. 같은 날짜에 두 자료가 있으면 앞쪽 자료가 우선이다. */
export function weekMeals(docs: Doc[], from: string, to: string) {
  const meals = new Map<string, MealDay>();
  const morning = new Map<string, string>();
  for (const doc of docs) {
    const year = Number(doc.effective_from.slice(0, 4));
    const morningByDay = new Map<string, string>();
    for (const chunk of doc.chunks ?? []) {
      for (const meal of parseMenu(chunk.content, year)) {
        const date = doc.effective_from.slice(5, 7) === "12" && meal.date.slice(5, 7) === "01"
          ? `${year + 1}${meal.date.slice(4)}` : meal.date;
        if (date < from || date > to || meals.has(date)) continue;
        const day = DAY[new Date(`${date}T00:00:00Z`).getUTCDay()];
        meals.set(date, { ...meal, date, label: `${Number(date.slice(5, 7))}/${Number(date.slice(8))}(${day})` });
      }
      if (doc.title.includes("오전 간식")) {
        for (const row of chunk.content.matchAll(/^\|\s*([월화수목금])(?:요일)?\s*\|([^|]+)\|\s*$/gm)) {
          if (!morningByDay.has(row[1])) morningByDay.set(row[1], plain(row[2]));
        }
      }
    }
    const last = doc.title.match(/~\s*(\d{1,2})\/(\d{1,2})\)/);
    const endYear = last && Number(last[1]) < Number(doc.effective_from.slice(5, 7)) ? year + 1 : year;
    const end = doc.effective_to ?? (last ? `${endYear}-${last[1].padStart(2, "0")}-${last[2].padStart(2, "0")}` : to);
    for (let date = from > doc.effective_from ? from : doc.effective_from; date <= end && date <= to; date = addDays(date, 1)) {
      const weekday = DAY[new Date(`${date}T00:00:00Z`).getUTCDay()];
      const snack = morningByDay.get(weekday);
      if (snack && !morning.has(date)) morning.set(date, snack);
    }
  }
  return [...meals.values()].sort((a, b) => a.date.localeCompare(b.date)).map((meal) => ({ ...meal, morning: morning.get(meal.date) }));
}

/**
 * 오늘 식단, 없으면 가장 가까이 돌아오는 날짜의 식단.
 * 적용 시작일이 2주 안에 오는 자료의 본문 식단 날짜를 확인한다.
 */
export function useNextMeal(today: string) {
  const docs = useDocuments(true);
  const to = addDays(today, 14);
  const picked = (docs.data ?? []).filter((d) => d.doc_type === "menu" && d.status === "active" && !d.title.startsWith("가상") && d.effective_from <= to && (!d.effective_to || d.effective_to >= today));
  const details = useQueries({
    queries: picked.map((d) => ({ queryKey: ["document", d.id], queryFn: () => api<{ document: Doc }>(`/api/v1/documents/${d.id}`).then((r) => r.document), staleTime: 5 * 60_000 })),
  });
  const [next] = weekMeals(details.flatMap((q) => q.data ? [q.data] : []), today, to);
  return { data: next ? { ...next, today: next.date === today } : null, isLoading: docs.isLoading || details.some((q) => q.isLoading) };
}

/** 주차별 식단표의 기간. 제목의 (11/23~11/27)에서 읽고, 없으면 null(간식표·알레르기 안내 같은 식단 안내) */
export function menuWeek(d: Doc): { start: string; end: string } | null {
  const m = d.title.match(/\((\d{1,2})\/(\d{1,2})\s*~\s*(\d{1,2})\/(\d{1,2})\)/);
  if (!m || !d.title.includes("식단표")) return null;
  const y = Number(d.effective_from.slice(0, 4));
  const p2 = (n: string) => n.padStart(2, "0");
  const endYear = Number(m[3]) < Number(m[1]) ? y + 1 : y;
  return { start: `${y}-${p2(m[1])}-${p2(m[2])}`, end: `${endYear}-${p2(m[3])}-${p2(m[4])}` };
}

/** 가정통신문 한 줄: 적용 중인 통신문 중 오늘 기준 7일 뒤까지 시작한 것 가운데 가장 최근 것 */
export function pickNotice(docs: Doc[] | undefined, today: string): Doc | undefined {
  return (docs ?? [])
    .filter((d) => d.doc_type === "notice" && d.status === "active" && d.effective_from <= addDays(today, 7) && !d.title.startsWith("가상"))
    .sort((a, b) => b.effective_from.localeCompare(a.effective_from))[0];
}
