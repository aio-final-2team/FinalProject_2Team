/* 날짜가 해마다 같은 공휴일만. 음력 공휴일과 대체공휴일은 여기서 추측하지 않는다 */
const HOLIDAYS: Record<string, string> = { "01-01": "신정", "03-01": "삼일절", "05-05": "어린이날", "06-06": "현충일", "08-15": "광복절", "10-03": "개천절", "10-09": "한글날", "12-25": "성탄절" };
type ClosedItem = { date: string; end_date: string | null; title: string; closed: boolean };

/** 쉬는 날의 이름. 쉬는 날인지는 서버(closed_days)가 정하고, 여기서는 이름만 찾는다. 모르면 "쉬는 날" */
export const closedName = (day: string, items: ClosedItem[] = []) =>
  HOLIDAYS[day.slice(5)] ?? items.find((e) => e.closed && e.date <= day && day <= (e.end_date ?? e.date))?.title ?? "쉬는 날";
