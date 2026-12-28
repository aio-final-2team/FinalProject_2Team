export const kst = (d: Date) => new Date(d.getTime() + 9 * 3600_000);
export const ymd = (d: Date) => kst(d).toISOString().slice(0, 10);
export const md = (d: Date) => { const k = kst(d); return `${k.getUTCMonth() + 1}/${k.getUTCDate()}`; };
export const addDays = (d: Date, n: number) => new Date(d.getTime() + n * 86400_000);

/** 쉬는 날을 읽어 오는 범위(오늘부터). 휴원 하나가 최대 60일이라 이어져도 남게 잡는다 */
export const HOLD_RANGE = 180;

/** 보류 날짜 세 칸: 다음 등원일 · 그다음 등원일 · 다음 주 첫 등원일. closed는 서버가 준 오늘부터 HOLD_RANGE일까지의 쉬는 날(주말·휴원·방학).
 *  그 범위 밖은 여는 날인지 모르므로 고르지 않고, 못 찾은 칸은 뺀다 */
export function holdDays(closed: Set<string>, now = new Date()) {
  const open = (from: number) => { for (let n = from; n <= HOLD_RANGE; n += 1) if (!closed.has(ymd(addDays(now, n)))) return n; return Infinity; };
  const first = open(1), second = open(first + 1), dow = kst(now).getUTCDay();
  const name = (n: number, other: string) => (n === 1 ? "내일" : n === 2 ? "모레" : other);
  return [
    { label: name(first, "다음 등원일"), n: first },
    { label: name(second, "그다음 등원일"), n: second },
    { label: "다음 주", n: open(((8 - dow) % 7) || 7) },
  ].filter((x, i, all) => x.n <= HOLD_RANGE && all.findIndex((y) => y.n === x.n) === i)
    .map((x) => ({ label: x.label, value: ymd(addDays(now, x.n)), sub: md(addDays(now, x.n)) }));
}
