import { kstDate } from "@/api/staff";

/** AI가 전할 일을 찾지 못한 때에만 쓰는, 단일 투약·하원 부탁의 좁은 대역. */
export function explicitCareRequest(text: string): { kind: "medication" | "pickup"; date: string | null } | null {
  const q = text.trim();
  // 질문·상담·취소가 섞인 글은 다른 요청이 함께 있을 수 있어 AI 판단을 덮지 않는다.
  if (/[?？]|뭐|언제|알려|문의|상담|민원|준비물|사진|알림장|취소|수정|바꿔|되돌|진단|질환|응급|다쳤/.test(q)) return null;
  // 날짜를 정확히 읽을 수 없는 글은 오늘 요청으로 바꾸지 않는다.
  if (/\d{1,2}\s*(?:월|\/)\s*\d{1,2}|모레|다음\s*주|다다음|주말|[월화수목금토일]요일/.test(q)) return null;
  const medication = /투약/.test(q) || /약\s*(?:을|를)?\s*(?:먹여|투여|보내)/.test(q);
  const pickup = /하원|귀가|데리러|데려\s*(?:가|와|오)/.test(q);
  if (medication === pickup) return null;
  if (!/요청|부탁|보내|먹여|투여|데리러|데려|하원할|귀가할/.test(q)) return null;
  const date = /내일/.test(q) ? kstDate(1) : /오늘/.test(q) ? kstDate(0) : null;
  return { kind: medication ? "medication" : "pickup", date };
}
