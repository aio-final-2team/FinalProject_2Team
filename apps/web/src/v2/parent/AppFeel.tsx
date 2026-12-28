/* 앱다운 움직임(12/24 #740): 당겨서 새로고침. 학부모 틀에서 한 번만 쓴다. 다시 읽기만 하고 보내는 것은 없다 */
import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

const PULL = 64;

/** 맨 위에서 아래로 당기면 지금 화면의 내용을 다시 읽는다. 창이 떠 있거나 입력 칸이 아래에 붙은 화면(묻고 전하기·요청 대화·화상)에서는 쉰다 */
export function PullRefresh() {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const el = useRef<HTMLDivElement>(null);
  const busyRef = useRef(false);
  useEffect(() => {
    let y0 = 0, x0 = 0, dy = 0, on = false;
    const draw = (d: number, anim: boolean) => {
      const n = el.current;
      if (!n) return;
      n.style.transition = anim ? "" : "none";
      n.style.transform = `translate(-50%,${d}px) rotate(${d * 3}deg)`;
      n.style.opacity = String(Math.min(1, d / PULL));
    };
    const start = (e: TouchEvent) => {
      const t = e.target as Element;
      on = !busyRef.current && e.touches.length === 1 && window.scrollY <= 0
        && !document.querySelector('.pv2 [role="dialog"],.pv2 .csheet-bg,.pv2 .psheet-bg,.pv2 .dock,.pv2 .ccall,.pv2 .thread [data-bottom-bar]') && !t.closest?.("input,textarea");
      y0 = e.touches[0].clientY; x0 = e.touches[0].clientX; dy = 0;
    };
    const move = (e: TouchEvent) => {
      if (!on) return;
      const raw = e.touches[0].clientY - y0;
      if (dy === 0 && (raw < 0 || Math.abs(e.touches[0].clientX - x0) > Math.abs(raw))) { if (Math.abs(raw) > 6 || Math.abs(e.touches[0].clientX - x0) > 6) on = false; return; }
      dy = Math.max(0, raw - 8) * 0.5; /* 손가락의 절반만 따라와 무게가 느껴지게 */
      draw(Math.min(dy, PULL + 24), false);
    };
    const end = () => {
      if (!on) return;
      on = false;
      if (dy < PULL) { draw(0, true); return; }
      busyRef.current = true;
      setBusy(true);
      draw(PULL, true);
      const least = new Promise((r) => setTimeout(r, 500));
      void Promise.all([qc.refetchQueries({ type: "active", predicate: (q) => q.queryKey[0] !== "photo" }), least]).finally(() => { busyRef.current = false; setBusy(false); draw(0, true); });
    };
    addEventListener("touchstart", start, { passive: true });
    addEventListener("touchmove", move, { passive: true });
    addEventListener("touchend", end);
    addEventListener("touchcancel", end);
    return () => { removeEventListener("touchstart", start); removeEventListener("touchmove", move); removeEventListener("touchend", end); removeEventListener("touchcancel", end); };
  }, [qc]);
  return (
    <>
      <div ref={el} className={`ptr${busy ? " busy" : ""}`} aria-hidden="true"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round"><path d="M20 12a8 8 0 1 1-2.3-5.6M20 3v4h-4" /></svg></div>
      <span className="sr-only" role="status">{busy ? "새로 불러오고 있어요" : ""}</span>
    </>
  );
}
