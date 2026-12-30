import { useCallback, useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { useLocation, useNavigationType } from "react-router";

/* 12/30 두 화면 통일 5: 다른 화면에 들어갈 때만 맨 위에서 시작하고, 뒤로 오면 보던 자리로 돌아온다 */
const ROOTS = ["/teacher/home", "/teacher/notes", "/teacher/ask", "/teacher/inbox", "/teacher/all", "/director/overview", "/director/inbox", "/director/reviews", "/director/feed"];
const depth = (p: string) => p.split("/").length;

/** 안쪽으로 들어가는지(push), 돌아오는지(pop), 탭끼리 옮기는지(tab). 화면이 바뀌는 움직임과 자리 되돌리기가 같이 쓴다 */
export function navKind(from: string, to: string): "tab" | "push" | "pop" {
  const root = (p: string) => ROOTS.includes(p);
  return root(from) && root(to) ? "tab" : root(from) ? "push" : root(to) || depth(to) < depth(from) ? "pop" : "push";
}

const spots = new Map<string, number>();
let path: string[] = []; /* 지나온 화면. 바로 앞 화면으로 가면 돌아온 것이다(주소 깊이가 같은 날짜 목록과 그날 알림장도 구분한다) */
let last = { from: "", to: "", back: false };
/* 같은 주소로 여러 번 불려도 값이 같다 */
const step = (to: string) => {
  if (last.to === to) return last;
  const from = last.to, kind = from ? navKind(from, to) : "push";
  const back = kind !== "tab" && (kind === "pop" || path.at(-2) === to);
  path = path.at(-2) === to ? path.slice(0, -1) : [...path, to].slice(-30);
  return (last = { from, to, back });
};
const HANDS = ["wheel", "touchstart", "pointerdown", "keydown"] as const;
/* 대화 화면은 최신 말이 기준이라 스스로 자리를 잡는다 */
const TALK = /\/(ask|inbox\/[^/]+)$/;

/**
 * 틀 안 스크롤 칸(sel)의 자리를 주소마다 기억한다.
 * 내용이 늦게 와도 자리를 찾아가지만, 손을 대면 그 순간 멈춘다. list는 넓은 화면 받은함처럼 상세를 열어도 그대로 있는 목록.
 */
export function useKeepScroll(frame: RefObject<HTMLElement | null>, sel = ".main", list = false) {
  const { pathname } = useLocation();
  const type = useNavigationType();
  const key = list ? `list:${pathname.split("/").slice(0, 3).join("/")}` : pathname;
  useLayoutEffect(() => {
    const box = frame.current;
    const { from, back: returned } = step(pathname);
    if (!box || (!list && TALK.test(pathname))) return;
    const back = !!from && (type === "POP" || returned || (list && from.startsWith(key.slice(5))));
    const target = back ? spots.get(key) ?? 0 : 0;
    let moving = true;
    const put = () => {
      const el = box.querySelector<HTMLElement>(sel);
      if (!el || !moving) return;
      if (Math.abs(el.scrollTop - target) >= 1) el.scrollTop = target;
      if (Math.abs(el.scrollTop - target) < 2) end();
    };
    const mo = new MutationObserver(put);
    const end = () => { moving = false; mo.disconnect(); HANDS.forEach((e) => window.removeEventListener(e, end)); };
    const save = (e: Event) => { const el = e.target as HTMLElement; if (!moving && el.matches?.(sel)) spots.set(key, el.scrollTop); };
    mo.observe(box, { childList: true, subtree: true });
    HANDS.forEach((e) => window.addEventListener(e, end, { passive: true }));
    box.addEventListener("scroll", save, { passive: true, capture: true });
    put();
    const timer = window.setTimeout(end, 4000);
    return () => { end(); window.clearTimeout(timer); box.removeEventListener("scroll", save, { capture: true }); };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 주소(목록은 목록 주소)가 바뀔 때만 자리를 잡는다
  }, [key]);
  useLayoutEffect(() => { step(pathname); }, [pathname]);
}

/**
 * 대화 화면: 들어가면 최신 말이 보이고, 새 말이 오면 따라 내려간다. 위로 올려 읽는 중이면 끌어내리지 않고 새 말이 왔다고만 알린다.
 * 손을 대기 전에는 늦게 오는 카드까지 맨 아래를 따라간다. id = 글, count = 대화 속 말의 수
 */
export function useLatest(main: RefObject<HTMLElement | null>, ready: boolean, id: string, count: number) {
  const near = useRef(true);
  const seen = useRef(count);
  const [fresh, setFresh] = useState(false);
  const down = useCallback((smooth = false) => {
    const el = main.current;
    if (!el) return;
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    for (const box of [el, document.scrollingElement]) box?.scrollTo({ top: box.scrollHeight, behavior: smooth && !calm ? "smooth" : "auto" });
    setFresh(false);
  }, [main]);
  useEffect(() => {
    const el = main.current;
    if (!ready || !el) return;
    near.current = true;
    setFresh(false);
    down();
    let touched = false;
    const read = () => { near.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120; if (near.current) setFresh(false); };
    const mo = new MutationObserver(() => { if (!touched) down(); });
    mo.observe(el, { childList: true, subtree: true, attributes: true, attributeFilter: ["style"] });
    const stop = () => { touched = true; mo.disconnect(); };
    HANDS.forEach((e) => window.addEventListener(e, stop, { passive: true }));
    el.addEventListener("scroll", read, { passive: true });
    return () => { stop(); HANDS.forEach((e) => window.removeEventListener(e, stop)); el.removeEventListener("scroll", read); };
  }, [ready, id, down, main]);
  useEffect(() => {
    const more = ready && seen.current > 0 && count > seen.current;
    seen.current = count;
    if (!more) return;
    if (near.current) down(true); else setFresh(true);
  }, [count, ready, down]);
  return { fresh, down };
}
