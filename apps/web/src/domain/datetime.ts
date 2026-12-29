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
