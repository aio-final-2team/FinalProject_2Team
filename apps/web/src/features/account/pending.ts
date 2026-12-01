/** 이 기기에서 방금 보낸 보호자 연결 요청(담임 승인 대기)을 기억한다. 서버에는 보호자가 자기 요청을 읽는 길이 없어서, 안내 문장용으로만 쓴다 */
const KEY = "yuchion.joinPending";
export type PendingInfo = { child_name: string; at: string };
export const pendingRequest = {
  read(): PendingInfo | null {
    try {
      const v = sessionStorage.getItem(KEY);
      return v ? (JSON.parse(v) as PendingInfo) : null;
    } catch {
      return null;
    }
  },
  write(p: PendingInfo | null) {
    try {
      if (p) sessionStorage.setItem(KEY, JSON.stringify(p));
      else sessionStorage.removeItem(KEY);
    } catch {
      /* 안내 문장만 사라진다 */
    }
  },
};
