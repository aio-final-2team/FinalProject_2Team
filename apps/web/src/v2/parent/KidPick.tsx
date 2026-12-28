/* 아이 고르기 버튼(12/25 성주: 형제는 아이별 화면마다 따로 버튼). 한 명이면 그리지 않는다. 고른 아이는 모든 학부모 화면이 같이 쓴다 */
import { useEffect, useRef } from "react";
import { useChild } from "./data";

export function KidPick({ hero = false, disabled, onPick }: { hero?: boolean; disabled?: boolean; onPick?: () => void }) {
  const { kids, child, pick } = useChild();
  const box = useRef<HTMLDivElement>(null);
  /* 아이가 여럿이라 옆으로 밀리는 폭이면 고른 아이가 보이게 한다 */
  useEffect(() => {
    const el = box.current, on = el?.querySelector<HTMLElement>('[aria-pressed="true"]');
    if (el && on) el.scrollLeft = on.offsetLeft - (el.clientWidth - on.offsetWidth) / 2;
  }, [child?.id, kids.length]);
  if (kids.length < 2) return null;
  return (
    <div ref={box} className={`kidpick ${hero ? "hero-kids" : "chips scroll"}`} role="group" aria-label="아이 고르기">
      {kids.map((k) => {
        const on = k.id === child?.id;
        return <button key={k.id} type="button" className={`${hero ? "" : "chip"}${on ? " on" : ""}`} aria-pressed={on} disabled={disabled} onClick={() => { if (!on) { onPick?.(); pick(k.id); } }}><span>{k.display_name}</span></button>;
      })}
    </div>
  );
}
