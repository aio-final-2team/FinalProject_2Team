/** 담임 아이 화면의 지난 관찰 기록 날짜 계산·묶기(순수 함수). */
export const PAST_WINDOW_DAYS = 31;

export type PastRec = {
  id: string;
  child_id: string;
  body: string;
  note_date: string;
  created_at: string;
};

export type PastRecordsPage = {
  items: PastRec[];
  previous_date?: string | null;
};

export type PastRecordGroup = {
  date: string;
  label: string;
  items: PastRec[];
};

const DAY_MS = 86_400_000;
const DOW = ["일", "월", "화", "수", "목", "금", "토"];

/** YYYY-MM-DD 하루 전 날짜. 달력 계산만 한다. */
export function prevDay(ymd: string): string {
  return new Date(Date.parse(`${ymd}T00:00:00Z`) - DAY_MS).toISOString().slice(0, 10);
}

/** 지난 기록 날짜 제목. 어제는 "어제 · ", 다른 해는 연도까지 함께 표시한다. */
export function recordDateLabel(noteDate: string, today: string): string {
  const d = new Date(`${noteDate}T00:00:00Z`);
  const md = `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일 (${DOW[d.getUTCDay()]})`;
  const full = noteDate.slice(0, 4) !== today.slice(0, 4) ? `${d.getUTCFullYear()}년 ${md}` : md;
  return noteDate === prevDay(today) ? `어제 · ${full}` : full;
}

/** 오늘 이후 기록과 중복 id를 빼고 최신 날짜 순, 같은 날은 작성 순으로 묶는다. */
export function groupPastRecords(items: PastRec[], today: string): PastRecordGroup[] {
  const seen = new Set<string>();
  const byDate = new Map<string, PastRec[]>();
  for (const item of items) {
    if (!item.note_date || item.note_date >= today || seen.has(item.id)) continue;
    seen.add(item.id);
    const list = byDate.get(item.note_date);
    if (list) list.push(item);
    else byDate.set(item.note_date, [item]);
  }
  return [...byDate.entries()]
    .sort(([a], [b]) => b.localeCompare(a))
    .map(([date, list]) => ({
      date,
      label: recordDateLabel(date, today),
      items: list.sort((a, b) => a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id)),
    }));
}
