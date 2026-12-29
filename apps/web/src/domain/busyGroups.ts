import type { BusyBlock, BusyKind } from "../api/staff";

/** 바쁜 시간을 알람처럼 한 줄로(12/29 성주). 서버는 날짜마다 한 건씩 주므로 시각·종류가 같은 것을 묶는다 */
export type BusyAlarm = { key: string; start: string; end: string; kind: BusyKind; days: { date: string; ids: number[] }[] };
const kst = (iso: string) => new Date(new Date(iso).getTime() + 9 * 3600e3).toISOString();
export function busyAlarms(blocks: BusyBlock[]): BusyAlarm[] {
  const map = new Map<string, BusyAlarm>();
  for (const b of [...blocks].sort((x, y) => x.start_at.localeCompare(y.start_at))) {
    const [s, e] = [kst(b.start_at), kst(b.end_at)];
    const [start, end, date] = [s.slice(11, 16), e.slice(11, 16), s.slice(0, 10)];
    const key = `${start}-${end}-${b.kind}`;
    const g = map.get(key) ?? { key, start, end, kind: b.kind, days: [] };
    const day = g.days.find((d) => d.date === date);
    if (day) day.ids.push(b.id); else g.days.push({ date, ids: [b.id] });
    map.set(key, g);
  }
  return [...map.values()].sort((a, b) => a.start.localeCompare(b.start) || a.end.localeCompare(b.end));
}
/** 저장할 때 새로 만들 날짜와 지울 것. 시각이나 종류를 바꾸면 고른 날 모두 새로 만들고 옛것을 지운다 */
export function busyChanges(old: BusyAlarm | null, next: { start: string; end: string; kind: BusyKind; dates: string[] }) {
  const same = !!old && old.start === next.start && old.end === next.end && old.kind === next.kind;
  const had = old?.days ?? [];
  return {
    add: next.dates.filter((d) => !same || !had.some((h) => h.date === d)),
    /* after: 이 날짜를 새로 만든 뒤에만 지운다. null이면 날짜를 뺀 것이라 바로 지운다 */
    remove: had.flatMap((h) => { const kept = next.dates.includes(h.date); return same && kept ? [] : h.ids.map((id) => ({ id, after: kept ? h.date : null })); }),
  };
}

/** 꺼 둔 바쁜 시간. 서버에 '끔'이 없어 끄면 서버에서 지우고, 다시 켤 수 있게 이 기기에만 적어 둔다. ids가 비어 있으면 꺼진 날이다 */
export type BusyOff = { start: string; end: string; kind: BusyKind; dates: string[] };
export const isOff = (a: BusyAlarm) => a.days.every((d) => !d.ids.length);
const same = (a: { start: string; end: string; kind: BusyKind }, b: { start: string; end: string; kind: BusyKind }) => a.start === b.start && a.end === b.end && a.kind === b.kind;
/** 같은 시각·종류의 꺼 둔 날짜를 통째로 바꾼다. 날짜가 없으면 그 줄을 지운다 */
export function setOffDates(off: BusyOff[], at: { start: string; end: string; kind: BusyKind }, dates: string[]): BusyOff[] {
  const rest = off.filter((o) => !same(o, at));
  return dates.length ? [...rest, { start: at.start, end: at.end, kind: at.kind, dates: [...new Set(dates)].sort() }] : rest;
}
export const offDates = (off: BusyOff[], at: { start: string; end: string; kind: BusyKind }) => off.find((o) => same(o, at))?.dates ?? [];
/** 켠 것(서버)과 꺼 둔 것(기기)을 한 목록으로. 지난 날짜와 이미 켜져 있는 날짜는 꺼 둔 것에서 뺀다 */
export function withOff(on: BusyAlarm[], off: BusyOff[], today: string): BusyAlarm[] {
  const rows = off.flatMap((o) => {
    const live = on.find((a) => same(a, o))?.days.map((d) => d.date) ?? [];
    const days = o.dates.filter((d) => d >= today && !live.includes(d)).map((date) => ({ date, ids: [] }));
    return days.length ? [{ key: `off-${o.start}-${o.end}-${o.kind}`, start: o.start, end: o.end, kind: o.kind, days }] : [];
  });
  return [...on, ...rows].sort((a, b) => a.start.localeCompare(b.start) || a.end.localeCompare(b.end));
}
const KINDS = ["class", "meeting", "duty", "off", "other"];
const KEY = (user: string) => `yc:busy-off:${user}`;
export function readOff(user: string): BusyOff[] {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(KEY(user)) ?? "[]");
    return Array.isArray(v) ? v.filter((o): o is BusyOff => !!o && typeof o.start === "string" && typeof o.end === "string" && KINDS.includes(o.kind) && Array.isArray(o.dates) && o.dates.every((d: unknown) => typeof d === "string")) : [];
  } catch { return []; }
}
/** 적지 못하면 false. 이때는 끄지 않아야 설정해 둔 시간이 사라지지 않는다 */
export function writeOff(user: string, off: BusyOff[]): boolean {
  try { localStorage.setItem(KEY(user), JSON.stringify(off)); return true; } catch { return false; }
}
