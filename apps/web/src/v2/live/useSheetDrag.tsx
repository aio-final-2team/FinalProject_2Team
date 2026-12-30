import { useEffect, useRef, useState } from "react";
import { useDragDismiss } from "../parent/motion";

const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** 창이 닫히면 눌렀던 단추로 초점이 돌아간다(12/30). 다른 곳을 이미 쓰고 있으면 빼앗지 않고, 화면도 움직이지 않는다 */
function FocusBack() {
  const [from] = useState(() => document.activeElement as HTMLElement | null);
  useEffect(() => () => {
    requestAnimationFrame(() => {
      const now = document.activeElement;
      if (from?.isConnected && (!now || now === document.body)) from.focus({ preventScroll: true });
    });
  }, [from]);
  return null;
}

/** 아래에서 올라오는 창의 손잡이와 닫기(12/24 두 화면 통일). 손잡이를 끌어 내리면 닫히고, 쓰던 글이 있으면 먼저 묻는다.
    끌기 계산은 학부모 화면과 같은 것을 쓴다. 뒷배경·닫기 단추에는 close, 손잡이 자리에는 grab을 넣는다 */
export function useSheetDrag(onClose: () => void, dirty = false) {
  const [ask, setAsk] = useState(false);
  const zone = useRef<HTMLSpanElement>(null);
  const going = useRef(false);
  const leave = () => {
    if (going.current) return;
    const el = zone.current?.closest<HTMLElement>(".sheet");
    if (!el || reduced()) { setAsk(false); onClose(); return; }
    going.current = true;
    el.style.transform = "";
    el.classList.add("closing");
    el.previousElementSibling?.classList.add("closing");
    window.setTimeout(() => { going.current = false; setAsk(false); onClose(); }, 240);
  };
  const close = () => {
    if (!dirty) { leave(); return true; }
    setAsk(true);
    /* 끌어 내리다 묻게 되면 창을 제자리로 돌린다 */
    requestAnimationFrame(() => { const el = zone.current?.closest<HTMLElement>(".sheet"); if (el) { el.style.transform = ""; el.scrollTop = 0; } });
    return false;
  };
  const { panel, grab: on } = useDragDismiss(close);
  const grab = (
    <>
      <FocusBack />
      <span ref={zone} className="grabz" {...on} onPointerDown={(e) => { panel.current = e.currentTarget.closest<HTMLElement>(".sheet"); on.onPointerDown(e); }}><i className="grab" /></span>
      {ask && dirty && (
        <div className="drop" role="alertdialog" aria-label="쓰던 글 지우기">
          <p>쓰던 글을 지우고 닫을까요?</p>
          <div className="row" style={{ gap: 8 }}>
            <button type="button" className="btn f1" autoFocus onClick={() => setAsk(false)}>계속 쓰기</button>
            <button type="button" className="btn danger f1" onClick={leave}>지우고 닫기</button>
          </div>
        </div>
      )}
    </>
  );
  /* leave: 저장이 끝났을 때처럼 묻지 않고 내려보낸다 */
  return { close, grab, leave };
}
