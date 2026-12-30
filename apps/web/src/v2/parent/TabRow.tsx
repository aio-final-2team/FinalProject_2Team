/* 탭 줄: 고른 표시(밑줄·흰 판)가 고른 자리로 미끄러져 간다. 처음 그릴 때와 글자 폭이 바뀔 때는 움직이지 않고 바로 맞춘다 */
import { useLayoutEffect, useRef, type ReactNode } from "react";

export function TabRow({ look, label, picked, children }: { look: "under" | "segtabs"; label: string; picked: string; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const put = () => {
      const on = el.querySelector<HTMLElement>('[aria-selected="true"]');
      el.style.setProperty("--mx", `${on?.offsetLeft ?? 0}px`);
      el.style.setProperty("--mw", `${on?.offsetWidth ?? 0}px`);
    };
    put();
    const raf = requestAnimationFrame(() => { el.dataset.mark = ""; });
    const ro = new ResizeObserver(put);
    ro.observe(el);
    return () => { cancelAnimationFrame(raf); ro.disconnect(); };
  }, [picked]);
  return <div ref={box} className={look} role="tablist" aria-label={label}>{children}</div>;
}
