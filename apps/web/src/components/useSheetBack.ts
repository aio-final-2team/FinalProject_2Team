import { useEffect, useRef } from "react";

/**
 * 시트가 열려 있는 동안 뒤로 가기(안드로이드 뒤로 버튼·브라우저 뒤로)는 화면을 나가지 않고 시트만 닫는다.
 * 여는 순간 방문 기록을 한 칸 쌓고, 버튼이나 바깥을 눌러 닫으면 그 칸을 되돌린다. app/native.ts가 이 기록(sheet)을 본다.
 * 시트 안에서 다른 화면으로 갈 때는 replace로 옮겨 쌓아 둔 칸을 그 화면으로 바꾼다. 그래야 뒤로 한 번에 앞 화면으로 간다.
 * stay: 뒤로 눌러도 닫지 않고 onBack만 부른다(화상 상담처럼 나갈지 먼저 물을 때)
 */
export function useSheetBack(open: boolean, onBack: () => void, stay = false) {
  const backRef = useRef(onBack);
  backRef.current = onBack;
  useEffect(() => {
    if (!open) return;
    const mark = `sheet-${Math.random()}`;
    let pushed = false;
    let popped = false;
    const push = () => {
      const state = window.history.state ?? {};
      window.history.pushState({ ...state, idx: (state.idx ?? 0) + 1, sheet: mark }, "");
    };
    const onPop = () => {
      if (window.history.state?.sheet === mark) return; /* 위에 겹친 시트가 닫힌 것 */
      if (stay) push();
      else popped = true;
      backRef.current();
    };
    /* 개발 모드의 이중 실행에서 기록이 어긋나지 않도록 한 박자 뒤에 쌓는다 */
    const t = window.setTimeout(() => {
      push();
      window.addEventListener("popstate", onPop);
      pushed = true;
    }, 0);
    return () => {
      window.clearTimeout(t);
      if (!pushed) return;
      window.removeEventListener("popstate", onPop);
      if (!popped && window.history.state?.sheet === mark) window.history.back();
    };
  }, [open, stay]);
}
