import { Capacitor } from "@capacitor/core";
import { kakaoAuthorizeUrl } from "@/api/account";

/** 카카오 로그인은 카카오 화면에 갔다 돌아오는 길이라, 무엇을 하려던 건지(로그인·연결)와 서버가 준 state를 잠깐 기억한다 */
const KEY = "yuchion.kakao";
const CALLBACK = "/auth/kakao/callback";
/** 앱에서는 카카오가 바깥 브라우저에서 열린다. 돌아온 웹이 앱에서 온 줄 알도록 카카오에 보내는 state 앞에만 붙인다(서버에는 떼고 보낸다) */
const APP_MARK = "app.";
/** android/app/src/main/AndroidManifest.xml의 intent-filter와 같은 주소 */
const APP_CALLBACK = `kr.co.yuchion.app:/${CALLBACK}`;
export type KakaoIntent = { intent: "login" | "link"; state: string; redirect: string };
/* 카카오 화면에 가 있는 동안 휴대폰이 앱을 정리해도 이어지도록 앱은 localStorage에 둔다 */
const store = () => (Capacitor.isNativePlatform() ? localStorage : sessionStorage);
export const kakaoIntent = {
  read(): KakaoIntent | null {
    try {
      const v = store().getItem(KEY);
      return v ? (JSON.parse(v) as KakaoIntent) : null;
    } catch {
      return null;
    }
  },
  write(v: KakaoIntent | null) {
    try {
      if (v) store().setItem(KEY, JSON.stringify(v));
      else store().removeItem(KEY);
    } catch {
      /* 돌아왔을 때 처음부터 다시 하면 된다 */
    }
  },
};

/** 카카오 화면을 연다. 앱은 카카오에 등록된 웹 주소로 돌아오게 하고, 그 웹이 다시 앱을 연다 */
export async function startKakao(intent: KakaoIntent["intent"]) {
  const app = Capacitor.isNativePlatform();
  const redirect = `${app ? import.meta.env.VITE_API_BASE_URL : window.location.origin}${CALLBACK}`;
  const r = await kakaoAuthorizeUrl(redirect);
  kakaoIntent.write({ intent, state: r.state, redirect });
  const url = new URL(r.authorize_url);
  if (app) url.searchParams.set("state", APP_MARK + r.state);
  window.location.href = app ? url.href : r.authorize_url;
}

/** 웹 콜백: 앱에서 시작한 로그인이면 앱을 여는 주소, 아니면 null */
export const appReturnUrl = (sp: URLSearchParams) => (sp.get("state")?.startsWith(APP_MARK) ? `${APP_CALLBACK}?${sp}` : null);

/** 앱: 받은 주소의 state가 저장해 둔 것과 같을 때만 앱 안 콜백 주소를 돌려준다. 다르면 버린다 */
export function callbackPath(url: string, saved = kakaoIntent.read()) {
  const [base, query] = url.split("?");
  const sp = new URLSearchParams(query);
  if (base !== APP_CALLBACK || !saved || sp.get("state") !== APP_MARK + saved.state) return null;
  sp.set("state", saved.state);
  return `${CALLBACK}?${sp}`;
}
