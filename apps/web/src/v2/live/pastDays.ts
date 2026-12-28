/** 지난 알림장에 보일 날. 주말은 빼고, 원 쉬는 날(서버 closed_days)은 표시해 둔다(방학 첫날처럼 쉬는 날에 보낸 알림장도 있다) */
export const PAGE = 5; /* 한 번에 더 보이는 날 수. 하루에 요청 하나라 적게 부른다 */
export const SPAN = 60; /* 원 일정을 한 번에 읽는 날 수(서버: 화면은 한두 달씩 묻는다) */
/** count일을 채우려면 읽어야 할 구간 수. 주말과 긴 방학이 있어 넉넉히 센다 */
export const spanOf = (count: number) => Math.ceil((count * 2) / SPAN);
/** today 전날부터 거꾸로, 원이 연 날 count개와 그 사이의 쉬는 평일. 쉬는 날을 읽은 데(within일)까지만 센다 */
export function daysBefore(today: string, count: number, within: number, closed: ReadonlySet<string>) {
  const out: { date: string; closed: boolean }[] = [];
  for (let n = 1, open = 0; n <= within && open < count; n++) {
    const d = new Date(Date.parse(`${today}T00:00:00Z`) - n * 86_400_000), day = d.toISOString().slice(0, 10);
    if (d.getUTCDay() % 6 === 0) continue;
    if (!closed.has(day)) open++;
    out.push({ date: day, closed: closed.has(day) });
  }
  return out;
}
