/* 앱다운 손짓(#740 F14): 당겨서 새로고침, 왼쪽 끝에서 밀어서 뒤로 가기. 선생님 화면 틀에서 한 번만 쓴다.
   당겨서 새로고침은 학부모 화면(parent/AppFeel)과 같은 거리·움직임·문구다. 다시 읽기만 하고 보내는 것은 없다 */
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useLocation } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { useSheetBack } from "@/components/useSheetBack";

const PULL = 64;
const PULL_ON = ["/teacher/home", "/teacher/inbox", "/teacher/consults", "/teacher/care"];
const EDGE = 24;
/* 창·사진 크게 보기·화상 통화가 떠 있을 때는 두 손짓 모두 쉰다 */
const busyScreen = () => !!document.querySelector('.v2 :is([role="dialog"],[role="alertdialog"],[role="menu"],.sheet,.cs-sheet),html.v2-call');
const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

function PullRefresh() {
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
      const box = t.closest?.(".v2 .scr");
      on = !busyRef.current && e.touches.length === 1 && !!box && window.scrollY <= 0 && (box.querySelector(".main")?.scrollTop ?? 0) <= 0
        && !t.closest("input,textarea") && !busyScreen();
      y0 = e.touches[0].clientY; x0 = e.touches[0].clientX; dy = 0;
    };
    const move = (e: TouchEvent) => {
      if (!on) return;
      const raw = e.touches[0].clientY - y0, side = Math.abs(e.touches[0].clientX - x0);
      if (dy === 0 && (raw < 0 || side > Math.abs(raw))) { if (Math.abs(raw) > 6 || side > 6) on = false; return; }
      dy = Math.max(0, raw - 8) * 0.5; /* 손가락의 절반만 따라와 무게가 느껴지게 */
      draw(Math.min(dy, PULL + 24), false);
    };
    const stop = () => { if (on) { on = false; draw(0, true); } };
    const end = () => {
      if (!on) return;
      if (dy < PULL) { stop(); return; }
      on = false;
      busyRef.current = true;
      setBusy(true);
      draw(PULL, true);
      const least = new Promise((r) => setTimeout(r, 500));
      void Promise.all([qc.refetchQueries({ type: "active", predicate: (q) => q.queryKey[0] !== "photo" }), least]).finally(() => { busyRef.current = false; setBusy(false); draw(0, true); });
    };
    addEventListener("touchstart", start, { passive: true });
    addEventListener("touchmove", move, { passive: true });
    addEventListener("touchend", end);
    addEventListener("touchcancel", stop);
    return () => { removeEventListener("touchstart", start); removeEventListener("touchmove", move); removeEventListener("touchend", end); removeEventListener("touchcancel", stop); };
  }, [qc]);
  return (
    <>
      <div ref={el} className={`ptr${busy ? " busy" : ""}`} aria-hidden="true"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round"><path d="M20 12a8 8 0 1 1-2.3-5.6M20 3v4h-4" /></svg></div>
      <span className="sr-only" role="status">{busy ? "새로 불러오고 있어요" : ""}</span>
    </>
  );
}

/* 쓰던 글: 사람이 직접 친 칸 가운데 아직 화면에 있고, 처음 값과 다른 것. 찾기 칸과 저절로 저장되는 칸은 data-nodraft로 뺀다 */
type Field = HTMLInputElement | HTMLTextAreaElement;
const TEXT = 'textarea:not([data-nodraft]),input:not([data-nodraft],[type="checkbox"],[type="radio"],[type="file"],[type="range"],[type="date"],[type="time"],[type="search"])';

/** 화면 왼쪽 끝에서 오른쪽으로 밀면 그 화면의 뒤로 단추를 누른 것과 같다. 뒤로 단추가 없는 화면(탭 다섯 곳)에서는 아무 일도 없다 */
function EdgeBack() {
  const { pathname } = useLocation();
  const [ask, setAsk] = useState(false);
  useSheetBack(ask, () => setAsk(false)); /* 휴대폰 뒤로 단추는 묻는 창만 닫는다 */
  const moved = useRef<HTMLElement | null>(null);
  const leave = useRef<() => void>(() => {});
  const reset = () => { const n = moved.current; moved.current = null; if (n) { n.style.transition = "none"; n.style.transform = ""; n.style.opacity = ""; } };
  /* 틀(.scr)은 화면이 바뀌어도 그대로 쓰이므로, 새 화면이 그려지기 직전에 제자리로 돌린다 */
  useLayoutEffect(() => { reset(); setAsk(false); }, [pathname]);
  useEffect(() => {
    const first = new Map<Field, string>();
    const focus = (e: FocusEvent) => { const t = e.target as Field; if (t.matches?.(TEXT) && !first.has(t)) first.set(t, t.value); };
    const dirty = () => { let d = false; for (const [n, v] of first) { if (!n.isConnected) first.delete(n); else if (n.value.trim() && n.value !== v) d = true; } return d; };

    let box: HTMLElement | null = null, back: HTMLElement | null = null, allowBack: HTMLElement | null = null, x0 = 0, y0 = 0, dx = 0, on = false, t0 = 0, tp = 0, v = 0;
    let path: [number, number][] = []; /* 마지막 0.1초 동안 지나온 [시각, 자리]. 한 번 늦게 온 점 때문에 튕긴 것을 놓치지 않게 */
    const put = (x: number, anim: boolean) => {
      if (!box || reduced()) return;
      moved.current = box;
      box.style.transition = anim ? "transform var(--dur-move) var(--ease-out)" : "none";
      box.style.transform = x ? `translateX(${x}px)` : "";
    };
    const go = () => {
      const b = back, w = box;
      if (!b?.isConnected) return;
      put(w?.offsetWidth ?? innerWidth, true);
      window.setTimeout(() => {
        allowBack = b;
        b.click();
        /* 같은 주소 안에서 단계만 돌아가는 화면은 주소가 바뀌지 않는다. 늦게 열리는 화면도 빈 채로 두지 않는다 */
        window.setTimeout(reset, b.tagName === "BUTTON" ? 0 : 700);
      }, reduced() ? 60 : 200); /* 묻는 창이 쌓은 기록이 먼저 걷힌 뒤에 옮긴다 */
    };
    const askBeforeLeaving = (leaveBack: () => void, button?: HTMLElement | null) => {
      if (button?.dataset.keepsDraft === "true" || !dirty() || busyScreen()) return false;
      leave.current = leaveBack;
      setAsk(true);
      return true;
    };
    /* 헤더 뒤로 단추는 Link·a·button 모두 여기서 같은 확인을 거친다 */
    const click = (e: MouseEvent) => {
      const target = (e.target as Element | null)?.closest<HTMLElement>(".v2.v2-in:not(.split)>.scr .hd .back:not(:disabled)");
      if (!target) return;
      if (allowBack === target) { allowBack = null; return; }
      if (askBeforeLeaving(() => { back = target; box = target.closest<HTMLElement>(".v2.v2-in:not(.split)>.scr"); go(); }, target)) {
        e.preventDefault();
        e.stopImmediatePropagation();
      }
    };
    /* native.ts는 이 취소 가능 이벤트를 먼저 보내 시트와 기존 뒤로 처리를 보존한다 */
    const nativeBack = (e: Event) => {
      if (busyScreen()) return;
      askBeforeLeaving(() => window.history.back()) && e.preventDefault();
    };
    const off = () => { removeEventListener("touchmove", move); on = false; };
    const start = (e: TouchEvent) => {
      off();
      const t = e.target as Element;
      if (e.touches.length !== 1 || e.touches[0].clientX > EDGE || moved.current || busyScreen()) return;
      box = t.closest?.<HTMLElement>(".v2.v2-in:not(.split)>.scr") ?? null;
      back = box?.querySelector<HTMLElement>(".hd .back:not(:disabled)") ?? null;
      if (!box || !back || t.closest("[data-noswipe]") || box.querySelector("[data-noswipe]")) return;
      /* 이미 옆으로 넘긴 사진·탭 줄은 그 줄이 먼저다 */
      for (let n: Element | null = t; n && n !== box; n = n.parentElement) if (n.scrollLeft > 0) return;
      x0 = e.touches[0].clientX; y0 = e.touches[0].clientY; t0 = tp = e.timeStamp; dx = v = 0; path = [[t0, x0]];
      addEventListener("touchmove", move, { passive: false });
    };
    const move = (e: TouchEvent) => {
      const x = e.touches[0].clientX, y = e.touches[0].clientY;
      if (e.touches.length > 1) { cancel(); return; }
      if (!on) {
        const a = x - x0, b = Math.abs(y - y0);
        if (Math.max(Math.abs(a), b) < 8) return;
        if (a <= 0 || b > a) { off(); return; } /* 위아래로 내리는 중이면 놓아 준다 */
        on = true;
      }
      if (e.cancelable) e.preventDefault();
      dx = Math.max(0, x - x0);
      tp = e.timeStamp;
      path = [...path.filter(([t]) => tp - t <= 100), [tp, x]];
      v = tp > path[0][0] ? (x - path[0][1]) / (tp - path[0][0]) : 0;
      put(dx, false);
    };
    const home = () => { put(0, true); moved.current = null; };
    const cancel = () => { const was = on; off(); if (was) home(); };
    const end = (e: TouchEvent) => {
      const was = on;
      off();
      if (!was) return;
      const quick = v > 0.4 && dx > 40 && e.timeStamp - tp < 80 && e.timeStamp - t0 < 600;
      if (dx < innerWidth * 0.35 && !quick) { home(); return; }
      if (askBeforeLeaving(go, back)) { home(); return; }
      go();
    };
    document.addEventListener("click", click, true);
    window.addEventListener("yuchion:back", nativeBack);
    addEventListener("focusin", focus);
    addEventListener("touchstart", start, { passive: true });
    addEventListener("touchend", end);
    addEventListener("touchcancel", cancel);
    return () => { off(); document.removeEventListener("click", click, true); window.removeEventListener("yuchion:back", nativeBack); removeEventListener("focusin", focus); removeEventListener("touchstart", start); removeEventListener("touchend", end); removeEventListener("touchcancel", cancel); };
  }, []);
  if (!ask) return null;
  return (
    <>
      <div className="scrim" onClick={() => setAsk(false)} />
      <div className="sheet" role="alertdialog" aria-modal="true" aria-label="쓰던 글 지우기">
        <div className="drop" style={{ boxShadow: "none", padding: "10px 0 0" }}>
          <p>쓰던 글을 지우고 나갈까요?</p>
          <div className="row" style={{ gap: 8 }}>
            <button type="button" className="btn f1" autoFocus onClick={() => setAsk(false)}>계속 쓰기</button>
            <button type="button" className="btn danger f1" onClick={() => { setAsk(false); leave.current(); }}>지우고 나가기</button>
          </div>
        </div>
      </div>
    </>
  );
}

export function AppFeel() {
  const { pathname } = useLocation();
  return <>{PULL_ON.includes(pathname) && <PullRefresh />}<EdgeBack /></>;
}
