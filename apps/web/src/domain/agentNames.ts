/** 업무 담당과 작성·검사를 돕는 역할의 화면 이름. 서버의 배정·이력 코드는 그대로 둔다. */
export const AGENT = {
  photo: "포토 에이전트",
  note: "알림장 에이전트",
  schedule: "스케줄 에이전트",
  reply: "답변 에이전트",
  checker: "체크 에이전트",
  supervisor: "슈퍼바이저 에이전트",
  memory: "메모리 에이전트",
} as const;

export const ASK_TITLE = `${AGENT.reply}에게 묻기`;
export const MEMORY_TITLE = "에이전트가 기억한 내용";
