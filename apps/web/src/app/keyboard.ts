import { useEffect } from "react";

/** 글을 쓰는 동안 화상 키보드가 올라와 있는지. 올라와 있으면 아래 탭 막대를 숨겨 입력칸과 [보내기]를 키보드 바로 위에 둔다 */
export const KEYBOARD_GAP = 150;

const EDITABLE = /^(INPUT|TEXTAREA|SELECT)$/;

/** viewport가 평소(입력칸을 안 누른 때)보다 KEYBOARD_GAP 넘게 줄었고 입력칸에 커서가 있으면 키보드가 올라온 것 */
export function keyboardOpen(base: number, height: number, editing: boolean) {
  return editing && base - height > KEYBOARD_GAP;
}

export function watchKeyboard() {
  const viewport = window.visualViewport;
  if (!viewport) return;
  let base = viewport.height;
  const update = () => {
    const el = document.activeElement as HTMLElement | null;
    const editing = !!el && (EDITABLE.test(el.tagName) || el.isContentEditable);
    /* 입력칸에 커서가 없을 때의 높이를 평소 높이로 삼는다(가로로 돌리거나 창 크기가 바뀌어도 따라감) */
    if (!editing) base = viewport.height;
    document.documentElement.toggleAttribute("data-keyboard", keyboardOpen(base, viewport.height, editing));
  };
  viewport.addEventListener("resize", update);
  window.addEventListener("focusin", update);
  update();
}

/** 얼굴 등록처럼 화면 전체를 쓰는 화면이 떠 있는 동안 아래 탭 막대를 숨긴다 */
export function useHideTabBar() {
  useEffect(() => {
    const html = document.documentElement;
    html.setAttribute("data-hide-tabs", "");
    return () => html.removeAttribute("data-hide-tabs");
  }, []);
}
