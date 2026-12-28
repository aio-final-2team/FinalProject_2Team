/** 정정 응답의 종류에 맞춰 다음 행동을 안내한다. */
export function correctionMessage(error: unknown): { title: string; sub: string; retry: boolean; close: boolean } {
  const status = typeof error === "object" && error !== null && "status" in error ? error.status : undefined;
  if (status === 409) return { title: "알림장이 방금 바뀌었어요", sub: "최신 내용으로 다시 불러왔어요.\n확인하고 다시 눌러 주세요", retry: false, close: true };
  if (status === 422) return { title: "정정 내용을 확인해 주세요", sub: "빈 칸이나 잘못된 내용을 고친 뒤 다시 눌러 주세요", retry: false, close: false };
  if (status === 403) return { title: "정정할 수 없어요", sub: "이 알림장을 고칠 권한을 확인해 주세요", retry: false, close: false };
  return { title: "정정하지 못했어요", sub: "연결을 확인하고 다시 눌러 주세요", retry: true, close: false };
}
