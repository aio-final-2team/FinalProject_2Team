/* 학부모 v2 움직임 도구(12/23). 애플 화면처럼: 시트는 올라온 길로 내려가고, 손잡이를 끌면 손가락을 따라오며,
   빠르게 튕기거나 30% 넘게 내리면 닫힌다. 움직임 줄이기를 켠 사람에게는 바로 닫는다. */
import { useCallback, useEffect, useRef, useState, type PointerEvent as RPointerEvent } from "react";

const reduced = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

/** 화면을 조금이라도 내렸는지. 안쪽 화면 머리 막대에 재질과 작은 제목을 띄울 때 쓴다 */
export function useScrolled(at = 28) {
  const [on, setOn] = useState(false);
  useEffect(() => {
    let raf = 0;
    const read = () => { raf = 0; setOn(window.scrollY > at); };
    const onScroll = () => { if (!raf) raf = requestAnimationFrame(read); };
    read();
    addEventListener("scroll", onScroll, { passive: true });
    return () => { removeEventListener("scroll", onScroll); if (raf) cancelAnimationFrame(raf); };
  }, [at]);
  return on;
}

/** 닫기를 한 박자 늦춘다: closing을 먼저 켜서 내려가는 움직임을 보여 준 뒤 onClose */
export function useSheetClose(onClose: () => void, ms = 240) {
  const [closing, setClosing] = useState(false);
  const fn = useRef(onClose);
  fn.current = onClose;
  const timer = useRef(0);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const close = useCallback(() => {
    if (timer.current) return;
    if (reduced()) { fn.current(); return; }
    setClosing(true);
    timer.current = window.setTimeout(() => fn.current(), ms);
  }, [ms]);
  return { closing, close };
}

/** 손잡이 끌어 닫기. 손가락과 1:1로 따라오고, 위로 당기면 고무줄처럼 버틴다 */
/** close가 false를 돌려주면(쓰던 글이 있어 묻는 창을 띄운 경우) 내리지 않고 제자리로 돌아온다 */
export function useDragDismiss(close: () => void | boolean) {
  const panel = useRef<HTMLElement | null>(null);
  const st = useRef<{ y0: number; hist: { y: number; t: number }[]; id: number } | null>(null);
  const set = (dy: number, anim: boolean) => {
    const el = panel.current;
    if (!el) return;
    el.style.transition = anim ? "" : "none";
    el.style.transform = dy ? `translateY(${dy}px)` : "";
  };
  const onPointerDown = (e: RPointerEvent<HTMLElement>) => {
    if (e.button !== 0) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    st.current = { y0: e.clientY, hist: [{ y: e.clientY, t: e.timeStamp }], id: e.pointerId };
  };
  const onPointerMove = (e: RPointerEvent<HTMLElement>) => {
    const s = st.current;
    if (!s || s.id !== e.pointerId) return;
    const raw = e.clientY - s.y0;
    const dy = raw >= 0 ? raw : -((-raw * 60 * 0.55) / (60 + 0.55 * -raw)); /* 위로는 고무줄 */
    s.hist.push({ y: e.clientY, t: e.timeStamp });
    if (s.hist.length > 5) s.hist.shift();
    set(dy, false);
  };
  const onPointerUp = (e: RPointerEvent<HTMLElement>) => {
    const s = st.current;
    st.current = null;
    if (!s || s.id !== e.pointerId) return;
    const dy = e.clientY - s.y0;
    const a = s.hist[0], b = s.hist[s.hist.length - 1];
    const v = b.t > a.t ? (b.y - a.y) / (b.t - a.t) : 0; /* px/ms, 아래가 + */
    const h = panel.current?.offsetHeight ?? 400;
    if (dy > 8 && (dy > h * 0.3 || v > 0.5)) {
      /* 지금 자리에서 이어서 끝까지 내려간다(처음부터 다시 움직이지 않게) */
      if (close() === false) { set(0, true); return; }
      const el = panel.current;
      if (el) { el.style.transition = ""; el.style.transform = "translateY(100%)"; }
    } else set(0, true);
  };
  return { panel, grab: { onPointerDown, onPointerMove, onPointerUp, onPointerCancel: onPointerUp } };
}

/** 넓은 화면(웹)인지. 요청 탭을 목록+대화 두 칸으로 나눌 때 쓴다 */
export function useWide(q = "(min-width: 1024px)") {
  const [on, setOn] = useState(() => typeof matchMedia === "function" && matchMedia(q).matches);
  useEffect(() => {
    const m = matchMedia(q);
    const f = () => setOn(m.matches);
    m.addEventListener("change", f);
    return () => m.removeEventListener("change", f);
  }, [q]);
  return on;
}
