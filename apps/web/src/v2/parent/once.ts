import { useRef } from "react";

/** 빠르게 두 번 눌러도 한 번만 보낸다. 누른 뒤 버튼이 '보내는 중'으로 잠기기까지 잠깐 비는 사이의 두 번째 누름을 버린다 */
export function useOnce(ms = 500) {
  const at = useRef(0);
  return (send: () => void) => {
    const now = Date.now();
    if (now - at.current < ms) return;
    at.current = now;
    send();
  };
}
