import { useSyncExternalStore } from "react";

const subscribe = (cb: () => void) => {
  window.addEventListener("online", cb);
  window.addEventListener("offline", cb);
  return () => { window.removeEventListener("online", cb); window.removeEventListener("offline", cb); };
};

/** 인터넷이 끊긴 동안만 맨 위에 뜨는 표시. 아무 말 없이 옛 내용이 남아 있으면 최신으로 알기 쉽다. 누름은 막지 않는다 */
export function OfflineBar() {
  const online = useSyncExternalStore(subscribe, () => navigator.onLine, () => true);
  return (
    <div role="status" className="pointer-events-none fixed inset-x-0 top-[calc(6px+env(safe-area-inset-top))] z-50 flex justify-center">
      {!online && <span className="rounded-full bg-ink px-3 py-1.5 text-footnote font-semibold text-card shadow-card">인터넷이 끊겼어요</span>}
    </div>
  );
}
