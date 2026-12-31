import { useCallback, useRef, useState, type MouseEvent as RMouseEvent, type PointerEvent as RPointerEvent } from "react";

/* 사진 크게 보기의 손동작(학부모·선생님 같이 씀). 두 손가락으로 벌리거나 두 번 눌러 키우고, 키운 채로 끌어 본다. 안 키웠을 때 옆으로 밀면 다음 사진.
   stage에 붙인 상자 안에서 photo에 붙인 것 하나를 style의 transform으로 통째로 옮긴다. */
type View = { s: number; x: number; y: number };
type P = { x: number; y: number };
const FIT: View = { s: 1, x: 0, y: 0 };
const MAX = 4;
const TAP = 10;
const dist = (a: P, b: P) => Math.hypot(a.x - b.x, a.y - b.y);

export function usePhotoZoom<T extends HTMLElement>(swipe: (k: 1 | -1) => void) {
  const [v, setV] = useState<View>(FIT);
  const [moving, setMoving] = useState(false);
  const stage = useRef<HTMLDivElement>(null);
  const photo = useRef<T>(null);
  const pts = useRef(new Map<number, P>());
  const g = useRef<{ v: View; mid: P; d: number; multi: boolean; at: P } | null>(null);
  const tap = useRef({ t: 0, x: 0, y: 0 });
  const dragged = useRef(false);
  const now = useRef(v);
  now.current = v;
  const reset = useCallback(() => setV(FIT), []);

  /** 사진이 화면 밖으로 다 나가지 않게 붙잡는다 */
  const hold = (n: View): View => {
    const s = Math.max(1, Math.min(MAX, n.s));
    const b = stage.current, m = photo.current;
    if (!b || !m || s === 1) return { ...FIT, s };
    const mx = Math.max(0, (m.offsetWidth * s - b.clientWidth) / 2), my = Math.max(0, (m.offsetHeight * s - b.clientHeight) / 2);
    return { s, x: Math.max(-mx, Math.min(mx, n.x)), y: Math.max(-my, Math.min(my, n.y)) };
  };
  /** 화면 가운데를 0으로 본 자리 */
  const at = (e: { clientX: number; clientY: number }): P => { const r = stage.current!.getBoundingClientRect(); return { x: e.clientX - r.left - r.width / 2, y: e.clientY - r.top - r.height / 2 }; };
  /** 누른 곳(c)이 제자리에 남게 배율만 바꾼다 */
  const zoomAt = (from: View, s: number, c: P) => { const k = Math.max(1, Math.min(MAX, s)) / from.s; return hold({ s: from.s * k, x: c.x - (c.x - from.x) * k, y: c.y - (c.y - from.y) * k }); };
  const begin = (multi: boolean) => {
    const [a, b] = [...pts.current.values()];
    g.current = a ? { v: now.current, mid: b ? { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 } : a, d: b ? dist(a, b) : 0, multi, at: a } : null;
  };
  const onPointerDown = (e: RPointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    if (e.isPrimary) { pts.current.clear(); g.current = null; dragged.current = false; }
    pts.current.set(e.pointerId, at(e));
    setMoving(true);
    begin(pts.current.size > 1 || !!g.current?.multi);
    if (pts.current.size > 1) dragged.current = true;
  };
  const onPointerMove = (e: RPointerEvent<HTMLDivElement>) => {
    const s = g.current;
    if (!s || !pts.current.has(e.pointerId)) return;
    pts.current.set(e.pointerId, at(e));
    const [a, b] = [...pts.current.values()];
    /* 움직인 뒤에만 붙잡는다. 누르자마자 붙잡으면 사진 위 얼굴 링크가 눌리지 않는다 */
    if (b || dist(a, s.at) > TAP) dragged.current = true;
    if (dragged.current && !e.currentTarget.hasPointerCapture(e.pointerId)) e.currentTarget.setPointerCapture(e.pointerId);
    if (b) {
      const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
      const n = zoomAt(s.v, s.v.s * (dist(a, b) / (s.d || 1)), s.mid);
      setV(hold({ s: n.s, x: n.x + mid.x - s.mid.x, y: n.y + mid.y - s.mid.y }));
    } else if (s.v.s > 1) setV(hold({ s: s.v.s, x: s.v.x + a.x - s.mid.x, y: s.v.y + a.y - s.mid.y }));
    else if (!s.multi) setV({ s: 1, x: a.x - s.mid.x, y: 0 });
  };
  const onPointerUp = (e: RPointerEvent<HTMLDivElement>) => {
    const s = g.current;
    if (!s || !pts.current.has(e.pointerId)) return;
    const end = at(e);
    pts.current.delete(e.pointerId);
    if (pts.current.size) { begin(true); return; }
    g.current = null;
    setMoving(false);
    const dx = end.x - s.at.x;
    if (s.v.s === 1 && !s.multi) {
      setV(FIT);
      if (e.type === "pointerup" && Math.abs(dx) > 48) { swipe(dx < 0 ? 1 : -1); return; }
    }
    if (e.type !== "pointerup" || s.multi || dist(end, s.at) > TAP) return;
    const last = tap.current;
    if (e.timeStamp - last.t < 300 && dist(end, last) < 30) { tap.current = { t: 0, x: 0, y: 0 }; setV(s.v.s > 1 ? FIT : zoomAt(FIT, 2.5, end)); }
    else tap.current = { t: e.timeStamp, ...end };
  };
  /** 끌거나 벌린 손을 뗄 때 그 아래 링크가 눌리지 않게 한다(글쇠로 누른 것은 detail이 0) */
  const onClickCapture = (e: RMouseEvent<HTMLDivElement>) => { if (dragged.current && e.detail !== 0) { e.preventDefault(); e.stopPropagation(); } };
  const big = v.s > 1;
  return {
    stage, photo, big, scale: v.s, reset,
    toggle: () => setV(big ? FIT : hold({ s: 2.5, x: 0, y: 0 })),
    style: { transform: `translate(${v.x}px,${v.y}px) scale(${v.s})`, transition: moving ? "none" : undefined },
    hands: { onPointerDown, onPointerMove, onPointerUp, onPointerCancel: onPointerUp, onClickCapture },
  };
}
