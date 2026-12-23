import { useEffect } from "react";

/** 글을 쓰는 동안 화상 키보드가 올라와 있는지. 올라와 있으면 아래 탭 막대를 숨겨 입력칸과 [보내기]를 키보드 바로 위에 둔다 */
export const KEYBOARD_GAP = 150;

const EDITABLE = /^(INPUT|TEXTAREA|SELECT)$/;

/** viewport가 평소(입력칸을 안 누른 때)보다 KEYBOARD_GAP 넘게 줄었고 입력칸에 커서가 있으면 키보드가 올라온 것 */
export function keyboardOpen(base: number, height: number, editing: boolean) {
  return editing && base - height > KEYBOARD_GAP;
}

/** 글 쓰는 중에 폰을 돌리면 새 방향의 평소 높이를 잴 수 없어서, 화면 긴 변과 짧은 변의 차이만큼 옮겨 어림한다 */
export function baseAfterTurn(base: number, wasLandscape: boolean, isLandscape: boolean, long: number, short: number) {
  if (wasLandscape === isLandscape) return base;
  return isLandscape ? Math.max(0, base - (long - short)) : base + (long - short);
}

const landscape = () => (window.screen.orientation?.type ?? "").startsWith("landscape") || (!window.screen.orientation && window.screen.width > window.screen.height);

export function watchKeyboard() {
  const viewport = window.visualViewport;
  if (!viewport) return;
  let base = viewport.height;
  let turned = landscape();
  const update = () => {
    const el = document.activeElement as HTMLElement | null;
    const editing = !!el && (EDITABLE.test(el.tagName) || el.isContentEditable);
    /* 입력칸에 커서가 없을 때의 높이를 평소 높이로 삼는다(가로로 돌리거나 창 크기가 바뀌어도 따라감) */
    if (!editing) base = viewport.height;
    document.documentElement.toggleAttribute("data-keyboard", keyboardOpen(base, viewport.height, editing));
  };
  const turn = () => {
    const now = landscape();
    const { width, height } = window.screen;
    base = baseAfterTurn(base, turned, now, Math.max(width, height), Math.min(width, height));
    turned = now;
    update();
  };
  viewport.addEventListener("resize", update);
  window.addEventListener("focusin", update);
  window.addEventListener("orientationchange", turn);
  window.screen.orientation?.addEventListener("change", turn);
  update();
}

/** 탭 막대를 숨기려는 화면이 몇 개 떠 있는지 센다. 하나라도 있으면 숨기고, 0이 될 때만 되돌린다 */
export function createTabHider(root: Pick<Element, "setAttribute" | "removeAttribute">) {
  let count = 0;
  return {
    hide() {
      if (count++ === 0) root.setAttribute("data-hide-tabs", "");
      let released = false;
      return () => {
        if (released) return;
        released = true;
        if (--count === 0) root.removeAttribute("data-hide-tabs");
      };
    },
  };
}

let hider: ReturnType<typeof createTabHider> | undefined;

/** 얼굴 등록처럼 화면 전체를 쓰는 화면이 떠 있는 동안 아래 탭 막대를 숨긴다. 여러 화면이 같이 써도 마지막 화면이 닫힐 때 되돌린다 */
export function useHideTabBar() {
  useEffect(() => (hider ??= createTabHider(document.documentElement)).hide(), []);
}
