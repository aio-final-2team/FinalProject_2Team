/* 학부모 사진 크게 보기(12/24 #740). 손동작은 선생님 화면(v2/live/PhotoViewer)과 같은 usePhotoZoom을 쓴다. */
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { usePhotoUrl } from "@/api/feed";
import { useSheetBack } from "@/components/useSheetBack";
import { usePhotoZoom } from "../usePhotoZoom";
import { SAVED, SAVE_FAILED, useSavePhoto } from "../useSavePhoto";
import { Ic } from "./ParentV2Layout";

/** foot: 사진 아래에 붙는 일(아이 앨범의 '우리 반에 올리기'). back=false: 여는 화면이 이미 뒤로 칸을 쓰고 있을 때 */
export default function PhotoZoom({ photos, start, onClose, caption, foot, back = true }: { photos: { id: string; file_url: string }[]; start: number; onClose: () => void; caption?: (i: number) => ReactNode; foot?: (i: number) => ReactNode; back?: boolean }) {
  useSheetBack(back, onClose);
  const [i, setI] = useState(start);
  const p = photos[Math.min(i, photos.length - 1)];
  const url = usePhotoUrl(p?.file_url ?? "").data;
  const { save, saving, saved, failed } = useSavePhoto(p?.id);

  const go = useCallback((k: number) => setI((c) => Math.max(0, Math.min(photos.length - 1, c + k))), [photos.length]);
  const { stage, photo, big, reset, toggle, style, hands } = usePhotoZoom<HTMLImageElement>(go);
  useEffect(reset, [reset, i]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); if (e.key === "ArrowRight") go(1); if (e.key === "ArrowLeft") go(-1); };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [go, onClose]);

  if (!p) return null;
  const note = caption?.(i);
  return (
    <div className="pz" role="dialog" aria-modal="true" aria-label="사진 크게 보기">
      <div className="pz-top">
        <button type="button" className="pz-b" onClick={onClose} aria-label="닫기" autoFocus>{Ic.close}</button>
        <span className="pz-n">{photos.length > 1 ? `${i + 1} / ${photos.length}` : ""}</span>
        <span className="pz-r">
          <button type="button" className="pz-b" onClick={toggle} aria-label={big ? "원래 크기로" : "크게"}>{big ? Out : In}</button>
          <button type="button" className="pz-b" disabled={!url || saving} aria-label="사진 저장" onClick={() => void save(url!, `유치온_사진_${Date.now()}`)}>{Down}</button>
        </span>
      </div>
      {saved && <p className="pz-ok" role="status">{SAVED}</p>}
      {failed && <p className="pz-err" role="alert">{SAVE_FAILED}</p>}
      <div ref={stage} className="pz-stage" {...hands}>
        {url ? <img ref={photo} key={p.id} src={url} alt={`사진 ${i + 1}`} draggable={false} style={style} /> : <span className="pz-wait" aria-busy="true" />}
      </div>
      {i > 0 && !big && <button type="button" className="pz-b pz-nav l" aria-label="이전 사진" onClick={() => go(-1)}>{Ic.prev}</button>}
      {i < photos.length - 1 && !big && <button type="button" className="pz-b pz-nav r" aria-label="다음 사진" onClick={() => go(1)}>{Ic.next}</button>}
      {note && <p className="pz-cap">{note}</p>}
      {foot && <div className="pz-foot">{foot(i)}</div>}
    </div>
  );
}

const S = { width: 22, height: 22, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.9, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true };
const In = <svg {...S}><circle cx="11" cy="11" r="7" /><path d="m20 20-4-4M11 8v6M8 11h6" /></svg>;
const Out = <svg {...S}><circle cx="11" cy="11" r="7" /><path d="m20 20-4-4M8 11h6" /></svg>;
const Down = <svg {...S}><path d="M12 4v11M7 10.5l5 5 5-5M5 20h14" /></svg>;
