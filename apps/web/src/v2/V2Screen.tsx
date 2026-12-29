import { AppFeel } from "./live/AppFeel";
import { Suspense, lazy, useEffect, useLayoutEffect, useRef } from "react";
import { useLocation } from "react-router";
import { NoClass, useClassId } from "./live/media";
import meta from "./screens/meta.json";
import "./v2.css";
import "./weekplan.css";

/**
 * 기존 선생님 틀(StaffLayout: 유치온 로고·왼쪽 메뉴·아래 탭 바) 안에 캔버스 v2 화면 하나를 넣는다(홈과 전체).
 * 캔버스의 아래 탭은 그리지 않는다(틀의 탭 바를 쓴다). 파일을 이름으로 찾으니 screens의 파일 이름을 바꾸면 화면이 빈다.
 */
type Meta = Record<string, { cls: string }>;
const files = import.meta.glob("./screens/V2T*.tsx");
const cache: Record<string, React.LazyExoticComponent<React.ComponentType>> = {};
const load = (name: string) =>
  (cache[name] ??= lazy(files[`./screens/${name}.tsx`] as () => Promise<{ default: React.ComponentType }>));
const scrollPositions = new Map<string, number>();

/** v2 화면이 떠 있는 동안 html에 v2-on을 단다(아래 탭 막대 등 v2 전용 규칙). 다크는 v2.css 다크 색으로 따른다 */
function useV2On() {
  useEffect(() => {
    document.documentElement.classList.add("v2-on");
    return () => document.documentElement.classList.remove("v2-on");
  }, []);
}

/** 캔버스에 없는 화면(오늘 케어·보낸 알림장 등)을 같은 v2 틀에 넣을 때 */
export function V2Frame({ children, cls = "scr", needsClass = false }: { children: React.ReactNode; cls?: string; needsClass?: boolean }) {
  useV2On();
  const { pathname } = useLocation();
  const frame = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const scroller = frame.current?.querySelector<HTMLElement>(".main");
    if (!scroller) return;
    const target = scrollPositions.get(pathname) ?? 0;
    let observer: MutationObserver | undefined;
    const restore = () => {
      scroller.scrollTop = target;
      if (Math.abs(scroller.scrollTop - target) < 2) observer?.disconnect();
    };
    if (target > 0) {
      observer = new MutationObserver(restore);
      observer.observe(scroller, { childList: true, subtree: true });
    }
    const frameId = requestAnimationFrame(restore);
    const timer = window.setTimeout(() => observer?.disconnect(), 1200);
    const save = () => scrollPositions.set(pathname, scroller.scrollTop);
    scroller.addEventListener("scroll", save, { passive: true });
    return () => {
      scroller.removeEventListener("scroll", save);
      cancelAnimationFrame(frameId);
      window.clearTimeout(timer);
      observer?.disconnect();
    };
  }, [pathname]);
  const noClass = needsClass && !useClassId(); /* 반 화면인데 맡은 반이 없으면 반 자료를 부르지 않는다 */
  return (
    <div ref={frame} className="v2 v2-in">
      <div className={cls}>{noClass ? <main className="main"><NoClass /></main> : children}</div>
      <AppFeel />
    </div>
  );
}

export function V2Screen({ name }: { name: string }) {
  const Screen = load(name);
  useV2On();
  return (
    <div className="v2 v2-in">
      <div className={(meta as Meta)[name]?.cls ?? "scr"}>
        <Suspense fallback={<main className="main" />}>
          <Screen />
        </Suspense>
      </div>
      <AppFeel />
    </div>
  );
}
