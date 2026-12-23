import { AGENT } from "./agentNames";

/** API 3.7 warnings[] 코드를 교사가 읽는 말로 */
export const WARNING: Record<string, string> = {
  no_evidence: "답변할 근거 자료를 찾지 못했어요. 직접 답을 써 주세요",
  check_unavailable: `${AGENT.checker}가 이 초안을 확인하지 못했어요. 보내기 전에 직접 읽어 주세요`,
  stale_evidence: "옛 판 자료가 근거에 섞여 있어요. 최신 자료와 맞는지 확인해 주세요",
  partly_hidden: "보호자 글에 AI에게 시키는 말처럼 보이는 문장이 있어 AI가 그 부분을 읽지 않았어요. 글을 직접 확인해 주세요",
  law_unchecked: "법령 근거를 확인하지 못했어요. 법적 내용은 직접 확인해 주세요",
  notify_failed: "이 카드의 알림 가운데 보내지 못한 것이 있어요. 받아야 할 분께 직접 알려 주세요",
};
