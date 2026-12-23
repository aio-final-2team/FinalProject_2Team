/** 안드로이드 앱에서만 도는 코드. 웹 브라우저에서는 아무 일도 하지 않는다 */
import { App } from "@capacitor/app";
import { Capacitor } from "@capacitor/core";
import { router } from "@/app/router";
import { HOME } from "@/app/session";
import { callbackPath } from "@/features/account/kakao";

/** 더 돌아갈 곳이 없는 화면. 여기서 뒤로 가면 로그인 전이나 로그아웃 전 화면이 나오지 않고 앱이 내려간다 */
const ROOTS = ["/login", "/signup/start", ...Object.values(HOME)];

/** 휴대폰 뒤로 버튼: 열린 시트 닫기 → 앞 화면 → 앱 내려놓기. idx는 라우터가, sheet는 Sheet.tsx가 기록에 남긴다 */
export function backAction(path: string, state: { idx?: number; sheet?: string } | null): "back" | "minimize" {
  if (state?.sheet) return "back";
  return ROOTS.includes(path) || !state?.idx ? "minimize" : "back";
}

/** 꺼져 있던 앱이 콜백으로 켜지면 "/"의 첫 이동(로그인·홈)이 콜백 화면을 덮을 수 있다. 첫 이동이 끝난 뒤에 연다 */
export function openAfterEntry(r: Pick<typeof router, "state" | "subscribe" | "navigate">, path: string) {
  if (r.state.location.pathname !== "/") return void r.navigate(path);
  const off = r.subscribe((s) => {
    if (s.location.pathname === "/") return;
    off();
    void r.navigate(path);
  });
}

if (Capacitor.isNativePlatform()) {
  void App.addListener("backButton", () => {
    if (backAction(window.location.pathname, window.history.state) === "back") window.history.back();
    else void App.minimizeApp();
  });
  /* 카카오 로그인을 마친 바깥 브라우저가 앱을 다시 연다. 우리가 시작한 로그인이 아니면 버린다 */
  void App.addListener("appUrlOpen", ({ url }) => {
    const path = callbackPath(url);
    if (path) openAfterEntry(router, path);
  });
}
