import type { CapacitorConfig } from "@capacitor/cli";

/**
 * 안드로이드 앱(WBS T69). 같은 React 앱(dist)을 앱 껍데기에 넣는다.
 * - 서버 주소·키·비밀값은 여기에 쓰지 않는다. 서버 주소는 빌드 때 VITE_API_BASE_URL로 넣는다(infra/DEPLOY.md 8장).
 * - server.url(개발용 라이브 주소)은 커밋하지 않는다.
 */
const config: CapacitorConfig = {
  appId: "kr.co.yuchion.app",
  appName: "유치온",
  webDir: "dist",
  server: {
    // 앱 안 화면의 주소를 https://localhost로 고정한다(서버 CORS에 이 주소를 허용해야 한다)
    androidScheme: "https",
  },
  android: {
    allowMixedContent: false,
    // 앱 껍데기가 화면과 주고받은 값을 휴대폰 로그에 적지 않게 한다(카카오 로그인 code·state가 그대로 찍힌다)
    loggingBehavior: "none",
  },
};

export default config;
