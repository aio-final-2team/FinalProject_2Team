/** 안드로이드 앱에서만 도는 코드. 웹 브라우저에서는 아무 일도 하지 않는다 */
import { App } from "@capacitor/app";
import { Capacitor } from "@capacitor/core";
import { router } from "@/app/router";
import { HOME, savedUser } from "@/app/session";
import { getRefresh } from "@/api/client";
import { onPushTap, startPush } from "@/app/push";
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
    /* 화면의 쓰던 글 확인과 열린 시트가 먼저 뒤로 가기를 가져간다 */
    const guarded = !window.dispatchEvent(new Event("yuchion:back", { cancelable: true }));
    if (guarded) return;
    if (backAction(window.location.pathname, window.history.state) === "back") window.history.back();
    else void App.minimizeApp();
  });
  /* 카카오 로그인을 마친 바깥 브라우저가 앱을 다시 연다. 우리가 시작한 로그인이 아니면 버린다 */
  void App.addListener("appUrlOpen", ({ url }) => {
    const path = callbackPath(url);
    if (path) openAfterEntry(router, path);
  });
}

/* 폰 알림: 로그인해서 홈에 들어오면 허용을 묻고 토큰을 서버에 알린다. 알림을 눌러 켠 거라면 그 알림이 있는 목록으로 간다.
   알림 목록 화면이 `?push=번호`를 보고 목록에서 누른 것과 똑같이 연다(없으면 목록에 머문다) */
const HOMES = Object.values(HOME);
let pendingPush: string | null = null;
const pushList = (role: string, id: string) => `/${role}/notifications?push=${encodeURIComponent(id)}`;
if (Capacitor.isNativePlatform()) {
  const arrived = () => {
    const path = router.state.location.pathname;
    if (path === "/login") pendingPush = null;
    const u = savedUser();
    if (!u || !HOMES.includes(path)) return;
    void startPush(u.id);
    if (pendingPush) { const id = pendingPush; pendingPush = null; void router.navigate(pushList(u.role, id)); }
  };
  router.subscribe(arrived);
  onPushTap((id) => {
    const u = savedUser();
    if (u) return openAfterEntry(router, pushList(u.role, id));
    if (getRefresh()) pendingPush = id; /* 꺼져 있던 앱: 로그인이 복원돼 홈에 들어온 뒤에 연다. 로그아웃 상태면 그냥 로그인 화면 */
  });
}
