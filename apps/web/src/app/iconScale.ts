import { App } from "@capacitor/app";
import { Capacitor } from "@capacitor/core";

/** WebView가 실제로 키운 글자 높이로 UI 아이콘 배율을 맞춘다. 브라우저 확대는 CSS px를 바꾸지 않는다. */
export function watchIconScale() {
  const update = () => {
    if (document.hidden) return;
    const probe = document.createElement("span");
    probe.setAttribute("aria-hidden", "true");
    probe.textContent = "M";
    probe.style.cssText = "position:fixed;visibility:hidden;pointer-events:none;display:inline-block;font:100px/1 monospace;padding:0;border:0;white-space:nowrap";
    document.body.append(probe);
    const scale = Math.min(1.5, Math.max(1, probe.getBoundingClientRect().height / 100));
    probe.remove();
    const style = document.documentElement.style;
    if (scale > 1.01) style.setProperty("--ui-icon-scale", String(scale));
    else style.removeProperty("--ui-icon-scale");
  };
  update();
  document.addEventListener("visibilitychange", update);
  window.addEventListener("pageshow", update);
  if (Capacitor.isNativePlatform()) void App.addListener("appStateChange", ({ isActive }) => { if (isActive) update(); });
}
