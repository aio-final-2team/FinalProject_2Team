/** 실제 투약 일시만 표시한다. 누른 시각을 투약 시각으로 쓰지 않는다. */
export function actualTimeLabel(c: { actual_time?: string | null; actual_at?: string | null }, today = new Date(Date.now() + 9 * 3600_000).toISOString().slice(0, 10)) {
  if (!c.actual_time) return "";
  if (!c.actual_at) return `${c.actual_time} (날짜 미기록)`;
  const at = Date.parse(c.actual_at);
  if (!Number.isFinite(at)) return `${c.actual_time} (날짜 미기록)`;
  const day = new Date(at + 9 * 3600_000).toISOString().slice(0, 10);
  return day === today ? c.actual_time : `${Number(day.slice(5, 7))}월 ${Number(day.slice(8, 10))}일 ${c.actual_time}`;
}
