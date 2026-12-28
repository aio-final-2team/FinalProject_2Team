/** 고정 상태의 표시 용어에만 써요. 알림 제목과 본문에는 적용하지 않아요. */
export const term = <T extends string | null | undefined>(s: T): T =>
  s === "반려" ? "거절" as T : s;
