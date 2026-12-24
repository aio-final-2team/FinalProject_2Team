/** 앱이 꺼져 있어도 폰에 뜨는 알림(FCM). 안드로이드 앱에서만 돈다. 웹 브라우저나 키 파일(google-services.json)이 없는 빌드에서는 아무 일도 하지 않는다 */
import { Capacitor } from "@capacitor/core";
import { PushNotifications } from "@capacitor/push-notifications";
import { api, getToken, sendQuietly } from "@/api/client";

/** 서버가 보내는 알림의 채널 이름(계약). 매니페스트의 기본 채널과 같아야 한다 */
export const CHANNEL = "yuchion_default";
/** 허용 창은 이 폰에서 한 번만 띄운다. 거절하면 다시 조르지 않는다 */
const ASKED = "yuchion.push.asked";
/** 마지막으로 받은 폰 토큰. 로그아웃 때 서버에서 지울 때 쓴다 */
const TOKEN = "yuchion.push.token";

const on = () => Capacitor.isNativePlatform() && Capacitor.isPluginAvailable("PushNotifications");
const mem = (k: string) => { try { return localStorage.getItem(k); } catch { return null; } };
const keep = (k: string, v: string | null) => { try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch { /* 저장이 막혀도 이번에는 동작한다 */ } };

let userId: string | null = null; /* 지금 로그인한 사람(홈에 들어온 뒤부터) */
let told = ""; /* 서버에 알린 "사람:토큰" */
let ready = false;

/** 알림을 눌러 앱을 켠 일. 알림 목록에서 찾을 notification_id를 넘긴다 */
export function onPushTap(open: (notificationId: string) => void) {
  if (!on()) return;
  void PushNotifications.addListener("pushNotificationActionPerformed", (a) => {
    const id = a.notification?.data?.notification_id;
    if (id !== undefined && id !== null && id !== "") open(String(id));
  });
}

/** 토큰을 서버에 알린다. 실패해도 앱은 그대로 쓴다(다음 로그인·토큰 변경 때 다시) */
async function tell() {
  const token = mem(TOKEN);
  if (!token || !userId || told === `${userId}:${token}`) return;
  const key = `${userId}:${token}`;
  try {
    await api<void>("/api/v1/push/devices", { method: "PUT", body: JSON.stringify({ token, platform: "android" }) });
    told = key;
  } catch { /* 무시 */ }
}

function init() {
  if (ready) return;
  ready = true;
  void PushNotifications.addListener("registration", (t) => { keep(TOKEN, t.value); void tell(); });
  /* 키 파일이 없는 빌드에서는 토큰이 오지 않는다. 알림만 안 올 뿐 앱은 그대로다 */
  void PushNotifications.addListener("registrationError", () => {});
  /* 앱을 보고 있을 때는 폰 알림 대신 앱 안 목록·숫자만 새로고침한다(session.tsx가 듣는다) */
  void PushNotifications.addListener("pushNotificationReceived", () => window.dispatchEvent(new Event("yuchion:push-received")));
  PushNotifications.createChannel({ id: CHANNEL, name: "유치온 알림", description: "알림장·상담·투약·귀가 소식", importance: 4 }).catch(() => {});
}

/** 로그인해서 홈에 들어온 뒤 부른다. 허용을 한 번 묻고, 허용돼 있으면 토큰을 서버에 알린다 */
export async function startPush(id: string) {
  if (!on()) return;
  init();
  if (userId !== id) { userId = id; told = ""; void tell(); } /* 계정을 바꾸면 같은 토큰을 새 사람 것으로 다시 알린다 */
  try {
    let state = (await PushNotifications.checkPermissions()).receive; /* 안드로이드 12 이하는 묻지 않고 granted */
    if (state !== "granted") {
      if (state === "denied" || mem(ASKED)) return;
      keep(ASKED, "1");
      state = (await PushNotifications.requestPermissions()).receive;
      if (state !== "granted") return;
    }
    await PushNotifications.register();
  } catch { /* 키 파일이 없는 빌드 등 */ }
}

/** 로그아웃·탈퇴·로그인 만료 때 부른다. 서버에서 이 폰을 먼저 지우고(실패해도 로그아웃은 된다), 폰 토큰도 버려서 앞 사람 알림이 더 오지 않게 한다 */
export function dropPush() {
  if (!on()) return;
  const token = mem(TOKEN);
  const auth = getToken();
  if (token && auth) sendQuietly("/api/v1/push/devices/remove", { token }, auth);
  userId = null;
  told = "";
  keep(TOKEN, null);
  if (ready) PushNotifications.unregister().catch(() => {});
}
