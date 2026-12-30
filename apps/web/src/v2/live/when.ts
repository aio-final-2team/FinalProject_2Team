import { addDaysKST, dayKST, fmtDate, hmKST, parseKST, weekdayKST } from "@/domain/datetime";
export { isTodayKST } from "@/domain/datetime";
/* 선생님 화면의 날짜·시각 적는 법은 여기 한곳(12/25 두 화면 통일): 16:00, 12월 29일 (화), 오늘·내일·어제. 모두 한국 시간.
   보호자가 글로 쓴 때("오후 2시 30분", "점심 먹은 뒤")는 바꾸지 않고 그대로 보인다 */
/** 16:00 */
export const hm = (iso?: string | null) => iso && Number.isFinite(parseKST(iso).getTime()) ? hmKST(iso) : "";
/** 2026-12-29 */
export const ymd = dayKST;
/** 12월 29일 */
export const mdText = fmtDate;
/** 12월 29일 (화) */
export const mdDow = (iso: string) => `${mdText(iso)} (${"일월화수목금토"[weekdayKST(iso)]})`;
/** 오늘 · 내일 · 어제, 그 밖은 12월 29일 (화) */
export const dayWord = (iso: string) => {
  const at = (n: number) => addDaysKST(dayKST(), n);
  const d = ymd(iso);
  return d === at(0) ? "오늘" : d === at(1) ? "내일" : d === at(-1) ? "어제" : mdDow(iso);
};
/** 12월 21일~27일, 달이 바뀌면 12월 28일~1월 3일. 날짜만 있는 글(YYYY-MM-DD)을 받는다 */
export const range = (a: string, b: string) => `${Number(a.slice(5, 7))}월 ${Number(a.slice(8))}일~${a.slice(0, 7) === b.slice(0, 7) ? "" : `${Number(b.slice(5, 7))}월 `}${Number(b.slice(8))}일`;
