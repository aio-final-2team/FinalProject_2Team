/** 얼굴 등록이 실패한 이유(서버 응답의 reason). 이유를 모르는 옛 응답이면 없다 */
export type FailureReason = "few" | "directions" | "mismatch" | "error";

/** 보호자가 바로 할 수 있는 행동으로 안내한다. 아이를 의심하는 말은 쓰지 않는다 */
export function failureLine(reason: FailureReason | undefined, used: number, total: number) {
  switch (reason) {
    case "few": return `${total ? `${total}장 중 ${used}장만 ` : ""}얼굴이 또렷하게 찍혔어요. 밝은 곳에서 아이 얼굴이 크게 나오게 다시 찍어 주세요`;
    case "directions": return "여러 방향의 얼굴이 고르게 모이지 않았어요. 별을 따라 천천히, 더 크게 돌려서 다시 찍어 주세요";
    case "mismatch": return "등록해 둔 얼굴과 달라 보여요. 아이 얼굴만 나오게 다시 찍어 주세요";
    case "error": return "등록을 마치지 못했어요. 잠시 뒤 다시 시도해 주세요";
    default: return "얼굴이 잘 안 보인 사진이 많아요. 밝은 곳에서 다시 찍어 주세요";
  }
}
