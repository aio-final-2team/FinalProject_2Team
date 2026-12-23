/* 학부모 상담 화면이 같이 쓰는 문구 규칙 */
type Slot = { period: { start: string; end: string }; mode?: "in_person" | "video"; room?: string; expected_end_at?: string | null };

/** 확정 안내 한 줄. 방식은 지금 값(mode)을 보고 쓴다: 화상으로 바뀌면 상담실 장소를 말하지 않는다 */
export const confirmedLine = (b: Slot, when: string) =>
  b.mode === "video" ? `${when} 화상으로 상담이 확정됐어요.` : `${when}${b.room ? ` · ${b.room}` : ""}로 상담이 확정됐어요.`;
