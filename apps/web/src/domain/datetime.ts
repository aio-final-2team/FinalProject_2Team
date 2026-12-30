/** 화면에 보이는 날짜 표기. 날짜는 "11월 25일", 날짜와 시간은 "11월 25일 00:11" 한 가지로 쓴다 */
type DateInput = string | number | Date;
/** 날짜와 오프셋 없는 시각은 원의 한국 날짜·시각으로 읽는다. */
export const parseKST = (v: DateInput): Date => new Date(v instanceof Date ? v.getTime() : typeof v === "string" && /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?$/.test(v) ? `${v}${v.length === 10 ? "T00:00:00" : ""}+09:00` : v);
export const formatKST = (v: DateInput, options: Intl.DateTimeFormatOptions = {}) => new Intl.DateTimeFormat("ko-KR", { ...options, timeZone: "Asia/Seoul" }).format(parseKST(v));
const clock = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
const parts = (v: DateInput) => Object.fromEntries(clock.formatToParts(parseKST(v)).map((p) => [p.type, p.value]));
export const dayKST = (v: DateInput = Date.now()) => { const p = parts(v); return `${p.year}-${p.month}-${p.day}`; };
export const hourKST = (v: DateInput = Date.now()) => Number(parts(v).hour);
export const isoKST = (v: DateInput) => { const p = parts(v); return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}:${p.second}+09:00`; };

export const fmtDate = (iso: string) => {
  const d = parts(iso);
  return `${Number(d.month)}월 ${Number(d.day)}일`;
};

export const fmtDateTime = (iso: string) => {
  const d = parts(iso);
  return `${Number(d.month)}월 ${Number(d.day)}일 ${d.hour}:${d.minute}`;
};

/** KST 달력의 날짜를 더한다. 기기 타임존과 일광절약시간을 통과하지 않는다. */
export const addDaysKST = (day: string, n: number) => new Date(Date.parse(`${day}T00:00:00Z`) + n * 86400_000).toISOString().slice(0, 10);
export const hmKST = (v: DateInput) => { const p = parts(v); return `${p.hour}:${p.minute}`; };
export const minuteKST = (v: DateInput = Date.now()) => { const p = parts(v); return Number(p.hour) * 60 + Number(p.minute); };
export const weekdayKST = (v: DateInput) => new Date(`${dayKST(v)}T00:00:00Z`).getUTCDay();
export const isTodayKST = (v: DateInput, now: DateInput = Date.now()) => Number.isFinite(parseKST(v).getTime()) && dayKST(v) === dayKST(now);
export const weekRangeKST = (now: DateInput = Date.now()) => {
  const today = dayKST(now), dow = (weekdayKST(now) + 6) % 7;
  return { today, from: addDaysKST(today, -dow), to: addDaysKST(today, 4 - dow) };
};
