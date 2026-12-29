/** 고정 상태의 표시 용어에만 써요. 알림 제목과 본문에는 적용하지 않아요. */
export const term = <T extends string | null | undefined>(s: T): T =>
  s === "반려" ? "거절" as T : s;

/** 같은 글이 이미 보일 때만 한 번 접어요. 제목 뒤에 붙은 취소나 정정은 남겨요. */
export const showText = (value?: string, ...shown: (string | undefined)[]) => !!value && !shown.includes(value);

/** 받침이 있으면 '으로', 없거나 ㄹ이면 '로'. 끝의 괄호는 빼고 본다 */
export const ro = (w: string) => { const s = w.replace(/\s*\([^)]*\)$/, ""); const c = s.charCodeAt(s.length - 1) - 0xac00; return c >= 0 && c % 28 !== 0 && c % 28 !== 8 ? "으로" : "로"; };
