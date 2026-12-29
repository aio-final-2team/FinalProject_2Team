import { lazy, Suspense, useLayoutEffect, useRef, useSyncExternalStore } from "react";
import { useParams } from "react-router";
import { V2Frame } from "../V2Screen";
import { AppFeel } from "./AppFeel";

const InboxV2 = lazy(() => import("./InboxV2"));
const ThreadV2 = lazy(() => import("./ThreadV2"));

/* 12/24 성주: 오른쪽 빈 칸은 카드 없이 배경 위 한 줄로(떠 보이는 상자 뺌) */
/* 12/23 성주: PC(1024 이상)에서는 옛 받은함처럼 왼쪽 목록 + 오른쪽 상세를 함께 보인다. 폰·태블릿은 지금처럼 목록 → 상세로 넘어간다.
   주소는 그대로 /teacher/inbox, /teacher/inbox/:cardId라 새로 고쳐도 같은 글이 열린다 */
const Q = "(min-width: 1024px)";
const subscribe = (cb: () => void) => { const m = window.matchMedia(Q); m.addEventListener("change", cb); return () => m.removeEventListener("change", cb); };
const useWide = () => useSyncExternalStore(subscribe, () => window.matchMedia(Q).matches, () => false);
let listScroll = 0;

export default function InboxSplit() {
  const { cardId } = useParams();
  const wide = useWide();
  const split = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!wide) return;
    const scroller = split.current?.querySelector<HTMLElement>(".list .main");
    if (!scroller) return;
    const restore = () => { scroller.scrollTop = listScroll; };
    const save = () => { listScroll = scroller.scrollTop; };
    scroller.addEventListener("scroll", save, { passive: true });
    const frame = requestAnimationFrame(restore);
    const observer = new MutationObserver(restore);
    observer.observe(scroller, { childList: true, subtree: true });
    const timer = window.setTimeout(() => observer.disconnect(), 1200);
    return () => {
      scroller.removeEventListener("scroll", save);
      cancelAnimationFrame(frame);
      window.clearTimeout(timer);
      observer.disconnect();
    };
  }, [wide]);
  if (!wide) return <V2Frame>{cardId ? <ThreadV2 key={cardId} /> : <InboxV2 />}</V2Frame>;
  return (
    <div ref={split} className="v2 v2-in split">
      <div className="scr list"><Suspense fallback={null}><InboxV2 /></Suspense></div>
      <div className="scr detail">
        <Suspense fallback={null}>
          {cardId ? <ThreadV2 key={cardId} /> : <div className="pick-hint"><img src="/v2/on.svg" alt="" width={28} height={28} /><p>글을 고르면 여기에 열려요</p></div>}
        </Suspense>
      </div>
      <AppFeel />
    </div>
  );
}
