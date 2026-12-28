import { careDay, type CareItem } from "@/api/care";

/** 'HH:MM'을 하루 중 몇 분째인지로. 시각이 아닌 글('점심 식후')이나 없으면 null */
export const clockMinutes = (time: string | null | undefined) => {
  const match = time?.trim().match(/^([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?$/);
  return match ? Number(match[1]) * 60 + Number(match[2]) : null;
};

/**
 * 줄 세우기용 시각(화면에는 보호자가 쓴 글 그대로 보인다). '오후 2시 30분'처럼 시각이 하나로 정해지는 글만 읽는다.
 * 오전·오후를 모르는 '2시', 시각이 둘 이상이거나 '10분 전'이 붙은 글은 null
 */
export const orderMinutes = (time: string | null | undefined) => {
  const exact = clockMinutes(time);
  if (exact !== null || !time) return exact;
  const found = [...time.matchAll(/(오전|오후)?\s*(\d{1,2})\s*시(?!간)(?:\s*(\d{1,2})\s*분|\s*(반))?/g)];
  if (found.length !== 1 || /\d\s*분\s*전|시\s*전|:/.test(time)) return null;
  const [, half, h, m, ban] = found[0];
  const hour = Number(h), minute = ban ? 30 : Number(m ?? 0);
  if (hour > 23 || minute > 59 || (half && (hour < 1 || hour > 12)) || (!half && hour < 12)) return null;
  return (half ? (hour % 12) + (half === "오후" ? 12 : 0) : hour) * 60 + minute;
};

/** 한국 시각으로 지금이 하루 중 몇 분째인지 */
export const kstMinutes = (now = Date.now()) => {
  const d = new Date(now + 9 * 3600_000);
  return d.getUTCHours() * 60 + d.getUTCMinutes();
};

/**
 * 시각이 지났는데 아직 안 끝난 일인가. 숫자 시각이 있고 할 날(care_date)이 오늘인 건만 본다. 어제 부탁한 오늘 약도 센다(12/24).
 * 시각이 없는 투약('점심 식후')은 언제까지인지 알 수 없어서 지났다고 하지 않는다.
 */
export const isLate = (c: Pick<CareItem, "status" | "care_date" | "created_at" | "updated_at">, time: string | null, now = Date.now()) => {
  const minutes = clockMinutes(time);
  const open = c.status === "received" || c.status === "assigned";
  const today = new Date(now + 9 * 3600_000).toISOString().slice(0, 10);
  return open && minutes !== null && careDay(c) === today && minutes < kstMinutes(now);
};

/* 사람 말 시각 읽기. 묻고 전하기 확인 카드와 보낸 뒤 고치기가 같은 읽기를 써요(서버는 귀가 시간을 HH:MM으로만 받아요) */
const KO_HOUR: Record<string, number> = { 한: 1, 두: 2, 세: 3, 네: 4, 다섯: 5, 여섯: 6, 일곱: 7, 여덟: 8, 아홉: 9, 열한: 11, 열두: 12, 열: 10 };
const HOUR = "(\\d{1,2}|열한|열두|다섯|여섯|일곱|여덟|아홉|한|두|세|네|열)";
/** 시간 말 하나: 시·분·반과 바로 뒤의 '전·후'까지("4시 10분 전"). 약 양(2.5ml)은 시간으로 보지 않는다 */
const TIME_SRC = `(오전|오후)?\\s*${HOUR}\\s*(시(?!간)(\\s*(반|\\d{1,2}\\s*분?))?|[:：.]\\d{2}(?!\\s*(ml|밀리|㎖)))(\\s*(am|pm))?(\\s*[전후])?`;
/** 귀가 시간 글을 서버가 받는 HH:MM으로. 시간 말을 끝까지 다 읽었을 때만 답하고, 남은 말이 시간을 더 말하면
 *  ("4시 10분 전", "3시에서 4시 사이") 앞부분만 맞는 답처럼 채우지 않고 null. 뒤의 '쯤·에·까지·데리러 가요'는 시간이 아니라 둔다.
 *  오전·오후가 없으면 한 자리로 쓴 1~7시는 하원 시간이라 오후로 본다("4:30"·"4시 반"·"4시45" → 16:30·16:30·16:45, "07:30"은 그대로) */
export function toHHMM(raw: string): string | null {
  let s = raw.replace(/\s+/g, "").toLowerCase();
  s = s.replace(/^(오전|오후)?(열한|열두|다섯|여섯|일곱|여덟|아홉|한|두|세|네|열)시/, (_, ap = "", k: string) => `${ap}${KO_HOUR[k]}시`);
  let h: number, mi: number, ap: string | undefined, one = false;
  let m = s.match(/^(오전|오후)?(\d{1,2})[:：.](\d{2})(am|pm)?/);
  if (m) { ap = m[1] ?? (m[4] === "pm" ? "오후" : m[4] === "am" ? "오전" : undefined); h = +m[2]; mi = +m[3]; one = m[2].length === 1; }
  else if ((m = s.match(/^(\d{2})(\d{2})$/))) { h = +m[1]; mi = +m[2]; }
  else if ((m = s.match(/^(오전|오후)?(\d{1,2})시(반|(\d{1,2})분?)?/))) { ap = m[1]; h = +m[2]; mi = m[3] === "반" ? 30 : m[4] ? +m[4] : 0; one = h <= 9; }
  else return null;
  const rest = s.slice(m[0].length);
  if (/^[\d분전후~\-]/.test(rest) || new RegExp(TIME_SRC, "i").test(rest)) return null;
  if (ap === "오후" && h < 12) h += 12;
  else if (ap === "오전" && h === 12) h = 0;
  else if (!ap && one && h >= 1 && h <= 7) h += 12;
  if (h > 23 || mi > 59) return null;
  return `${String(h).padStart(2, "0")}:${String(mi).padStart(2, "0")}`;
}

/** 보호자 글 안의 시간 말("할머니가 4시 반쯤 데리러 가요" → "4시 반"). 없으면 undefined, 시간이 둘 이상이면 null */
export function findTime(text: string): string | null | undefined {
  const all = [...text.matchAll(new RegExp(TIME_SRC, "gi"))];
  return all.length === 0 ? undefined : all.length === 1 ? all[0][0].trim() : null;
}
