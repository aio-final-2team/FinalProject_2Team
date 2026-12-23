import { lazy, Suspense, useSyncExternalStore } from "react";
import { useParams } from "react-router";
import { V2Frame } from "../V2Screen";
import { Empty } from "./InboxV2";

const InboxV2 = lazy(() => import("./InboxV2"));
const ThreadV2 = lazy(() => import("./ThreadV2"));

/* 12/23 성주: PC(1024 이상)에서는 옛 받은함처럼 왼쪽 목록 + 오른쪽 상세를 함께 보인다. 폰·태블릿은 지금처럼 목록 → 상세로 넘어간다.
   주소는 그대로 /teacher/inbox, /teacher/inbox/:cardId라 새로 고쳐도 같은 글이 열린다 */
const Q = "(min-width: 1024px)";
const subscribe = (cb: () => void) => { const m = window.matchMedia(Q); m.addEventListener("change", cb); return () => m.removeEventListener("change", cb); };
const useWide = () => useSyncExternalStore(subscribe, () => window.matchMedia(Q).matches, () => false);

export default function InboxSplit() {
  const { cardId } = useParams();
  const wide = useWide();
  if (!wide) return <V2Frame>{cardId ? <ThreadV2 /> : <InboxV2 />}</V2Frame>;
  return (
    <div className="v2 v2-in split">
      <div className="scr list"><Suspense fallback={null}><InboxV2 /></Suspense></div>
      <div className="scr detail">
        <Suspense fallback={null}>
          {cardId ? <ThreadV2 key={cardId} /> : <div className="main" style={{ justifyContent: "center" }}><Empty title="왼쪽에서 글을 골라 주세요" mood="empty" /></div>}
        </Suspense>
      </div>
    </div>
  );
}
