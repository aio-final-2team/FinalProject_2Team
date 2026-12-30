import type { ReactNode } from "react";
import { Link } from "react-router";
import { Chev } from "./Icons";
import { Face, useKidPhotos } from "./media";

/** 목록 한 줄(12/25 두 화면 통일). 받은함·상담·오늘 케어·알림이 같이 쓴다.
    왼쪽 아이 얼굴 → 위 작은 글자(누가 · 종류 · 때) → 아래 굵은 글자(무슨 일) → 오른쪽 상태 하나.
    제목은 두 줄까지. wrap: 투약·하원처럼 잘리면 안 되는 글. mine: 내가 할 일이라 파랑 */
export function ListRow({ to, onClick, onWarm, current, name, childId, lead, meta, title, wrap, light, note, state, mine, end }: {
  to?: string; onClick?: () => void; onWarm?: () => void; current?: boolean; name?: string | null; childId?: string | null; lead?: ReactNode;
  meta?: ReactNode; title: ReactNode; wrap?: boolean; light?: boolean; note?: ReactNode; state?: string; mine?: boolean; end?: ReactNode;
}) {
  const photoOf = useKidPhotos();
  const small = meta && <span className="rst num">{meta}</span>;
  const inner = (
    <>
      {lead ?? <Face name={name || "?"} photo={photoOf(childId)} size={32} />}
      <span className="rmain">{small}<b className={`${wrap ? "wrap" : "two"}${light ? " light" : ""}`}>{title}</b>{note}</span>
      {state && <span className={`rend${mine ? " mine" : ""}`}>{state}</span>}
      {end === undefined ? <span className="chev"><Chev /></span> : end}
    </>
  );
  return to
    ? <Link to={to} className="rrow" aria-current={current ? "page" : undefined} onPointerEnter={onWarm} onFocus={onWarm}>{inner}</Link>
    : <button type="button" className="rrow" onClick={onClick}>{inner}</button>;
}
