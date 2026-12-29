/* 학부모 상담 화면이 같이 쓰는 시간·문구 규칙. 서버가 화상 입장을 받아 주는 시간(끝 또는 예상 끝 + 30분)과 같게 맞춘다 */
import { ro } from "@/domain/wording";

const MIN = 60_000;

type Slot = { period: { start: string; end: string }; mode?: "in_person" | "video"; room?: string; expected_end_at?: string | null };

/** 상담이 끝나는 시각. 선생님이 늦어짐을 알렸으면 그 예상 끝 */
export const endOf = (b: Pick<Slot, "period" | "expected_end_at">) => new Date(b.expected_end_at ?? b.period.end).getTime();

/** 홈의 상담 카드를 보여 주는 마지막 시각: 화상은 서버가 입장을 받는 끝+30분, 대면은 끝 */
export const homeCardUntil = (b: Slot) => endOf(b) + (b.mode === "video" ? 30 * MIN : 0);

/** 확정 안내 한 줄. 방식은 지금 값(mode)을 보고 쓴다: 화상으로 바뀌면 상담실 장소를 말하지 않는다 */
export const confirmedLine = (b: Slot, when: string) =>
  b.mode === "video" ? `${when} 화상으로 상담이 확정됐어요.` : `${when}${b.room ? ` · ${b.room}${ro(b.room)}` : "로"} 상담이 확정됐어요.`;

/** 시작까지 남은 분을 사람이 읽는 말로: 60분이 넘으면 "13시간 56분 뒤"처럼 시간으로 */
export const untilLine = (min: number) => (min >= 60 ? `${Math.floor(min / 60)}시간${min % 60 ? ` ${min % 60}분` : ""}` : `${min}분`);
