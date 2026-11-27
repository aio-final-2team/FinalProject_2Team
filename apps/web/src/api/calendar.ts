import { useQuery } from "@tanstack/react-query";
import { api } from "./client";

export type CalendarItem = {
  date: string;
  end_date: string | null;
  title: string;
  document_id: string;
  document_title: string;
  location: string;
};

const ymd = (date: Date) => {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
};

/** 학부모도 조회할 수 있는 원 일정(API 63). 달력 기간은 한번에 90일까지만 연다. */
export function useCalendar(days = 60) {
  const from = new Date();
  const to = new Date(from);
  to.setDate(to.getDate() + Math.min(Math.max(days, 1), 90));
  const range = { from: ymd(from), to: ymd(to) };
  return useQuery({
    queryKey: ["calendar", range.from, range.to],
    queryFn: () => api<{ items: CalendarItem[] }>(`/api/v1/calendar?from=${range.from}&to=${range.to}`).then((r) => r.items),
    select: (items) => {
      const seen = new Set<string>();
      return items.filter((item) => {
        const key = `${item.date}|${item.end_date ?? ""}|${item.title.trim()}`;
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      });
    },
    staleTime: 5 * 60_000,
  });
}
