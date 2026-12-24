/** 안드로이드 앱에서 상태 표시줄·아래 제스처 막대를 화면 모드(라이트·다크)에 맞춘다. 브라우저에서는 아무 일도 하지 않는다 */
import { Capacitor, SystemBars, SystemBarsStyle, registerPlugin } from "@capacitor/core";

/** 막대 뒤 바탕색을 칠하는 앱 껍데기 플러그인(android/…/BarColorPlugin.java) */
const BarColor = registerPlugin<{ set(options: { color: string }): Promise<void> }>("BarColor");

const hex = (rgb: string) => {
  const m = rgb.match(/\d+/g);
  return m && m.length >= 3 ? `#${m.slice(0, 3).map((n) => Number(n).toString(16).padStart(2, "0")).join("")}` : null;
};

/** 화면 바탕색 그대로 막대 뒤를 칠하고, 막대 위 글자·아이콘은 어두운 바탕이면 밝게, 밝은 바탕이면 어둡게 */
export function syncSystemBars() {
  const color = hex(getComputedStyle(document.body).backgroundColor);
  const dark = document.documentElement.dataset.theme === "dark" || (!document.documentElement.dataset.theme && matchMedia("(prefers-color-scheme: dark)").matches);
  void SystemBars.setStyle({ style: dark ? SystemBarsStyle.Dark : SystemBarsStyle.Light }).catch(() => {});
  if (color) void BarColor.set({ color }).catch(() => {});
}

if (Capacitor.isNativePlatform()) {
  /* 화면 모드를 바꾸면 <html data-theme>이 바뀐다. 기기 설정을 따르는 경우도 같이 본다 */
  new MutationObserver(syncSystemBars).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", syncSystemBars);
  addEventListener("load", syncSystemBars);
  syncSystemBars();
}
