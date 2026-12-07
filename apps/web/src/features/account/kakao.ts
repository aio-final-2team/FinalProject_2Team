/** 카카오 로그인은 카카오 화면에 갔다 돌아오는 길이라, 무엇을 하려던 건지(로그인·연결)와 서버가 준 state를 잠깐 기억한다 */
const KEY = "yuchion.kakao";
export type KakaoIntent = { intent: "login" | "link"; state: string; redirect: string };
export const kakaoIntent = {
  read(): KakaoIntent | null {
    try {
      const v = sessionStorage.getItem(KEY);
      return v ? (JSON.parse(v) as KakaoIntent) : null;
    } catch {
      return null;
    }
  },
  write(v: KakaoIntent | null) {
    try {
      if (v) sessionStorage.setItem(KEY, JSON.stringify(v));
      else sessionStorage.removeItem(KEY);
    } catch {
      /* 돌아왔을 때 처음부터 다시 하면 된다 */
    }
  },
};
