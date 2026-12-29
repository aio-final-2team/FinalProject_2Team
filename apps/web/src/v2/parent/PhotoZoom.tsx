/* 학부모 사진 크게 보기(12/24 #740). 두 손가락으로 벌리거나 두 번 눌러 키우고, 키운 채로 끌어 본다. 안 키웠을 때 옆으로 밀면 다음 사진.
   선생님 화면과 같이 쓰는 PhotoViewer는 그대로 두고 학부모 화면만 이것을 쓴다. */
import { useCallback, useEffect, useRef, useState, type PointerEvent as RPointerEvent, type ReactNode } from "react";
import { Capacitor } from "@capacitor/core";
import { usePhotoUrl } from "@/api/feed";
import { useSheetBack } from "@/components/useSheetBack";
import { Ic } from "./ParentV2Layout";

type View = { s: number; x: number; y: number };
const FIT: View = { s: 1, x: 0, y: 0 };
const MAX = 4;
type P = { x: number; y: number };
const dist = (a: P, b: P) => Math.hypot(a.x - b.x, a.y - b.y);

/** 앱 안에서는 브라우저의 내려받기가 되지 않아 저장 버튼을 보이지 않는다(앱은 저장 기능을 따로 넣어야 한다) */
const CAN_SAVE = !Capacitor.isNativePlatform();

async function savePhoto(url: string) {
  const blob = await fetch(url).then((r) => r.blob());
  const ext = blob.type === "image/png" ? "png" : blob.type === "image/webp" ? "webp" : "jpg";
  const file = new File([blob], `유치온_사진.${ext}`, { type: blob.type || "image/jpeg" });
  /* 폰 브라우저는 공유 창의 '이미지 저장'이 사진첩에 바로 들어간다. 컴퓨터는 파일로 받는다 */
  if (matchMedia("(pointer: coarse)").matches && navigator.canShare?.({ files: [file] })) return navigator.share({ files: [file] });
  const a = document.createElement("a");
  a.href = url;
  a.download = file.name;
  a.click();
}

/** foot: 사진 아래에 붙는 일(아이 앨범의 '우리 반에 올리기'). back=false: 여는 화면이 이미 뒤로 칸을 쓰고 있을 때 */
export default function PhotoZoom({ photos, start, onClose, caption, foot, back = true }: { photos: { id: string; file_url: string }[]; start: number; onClose: () => void; caption?: (i: number) => ReactNode; foot?: (i: number) => ReactNode; back?: boolean }) {
  useSheetBack(back, onClose);
  const [i, setI] = useState(start);
  const [v, setV] = useState<View>(FIT);
  const [moving, setMoving] = useState(false);
  const [fail, setFail] = useState(false);
  const stage = useRef<HTMLDivElement>(null);
  const img = useRef<HTMLImageElement>(null);
  const pts = useRef(new Map<number, P>());
  const g = useRef<{ v: View; mid: P; d: number; multi: boolean; at: P } | null>(null);
  const tap = useRef({ t: 0, x: 0, y: 0 });
  const now = useRef(v);
  now.current = v;
  const p = photos[Math.min(i, photos.length - 1)];
  const url = usePhotoUrl(p?.file_url ?? "").data;

  const go = useCallback((k: number) => { setI((c) => Math.max(0, Math.min(photos.length - 1, c + k))); setV(FIT); setFail(false); }, [photos.length]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); if (e.key === "ArrowRight") go(1); if (e.key === "ArrowLeft") go(-1); };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [go, onClose]);

  /** 사진이 화면 밖으로 다 나가지 않게 붙잡는다 */
  const hold = (n: View): View => {
    const s = Math.max(1, Math.min(MAX, n.s));
    const b = stage.current, m = img.current;
    if (!b || !m || s === 1) return { ...FIT, s };
    const mx = Math.max(0, (m.offsetWidth * s - b.clientWidth) / 2), my = Math.max(0, (m.offsetHeight * s - b.clientHeight) / 2);
    return { s, x: Math.max(-mx, Math.min(mx, n.x)), y: Math.max(-my, Math.min(my, n.y)) };
  };
  /** 화면 가운데를 0으로 본 자리 */
  const at = (e: { clientX: number; clientY: number }): P => { const r = stage.current!.getBoundingClientRect(); return { x: e.clientX - r.left - r.width / 2, y: e.clientY - r.top - r.height / 2 }; };
  /** 누른 곳(c)이 제자리에 남게 배율만 바꾼다 */
  const zoomAt = (from: View, s: number, c: P) => { const k = Math.max(1, Math.min(MAX, s)) / from.s; return hold({ s: from.s * k, x: c.x - (c.x - from.x) * k, y: c.y - (c.y - from.y) * k }); };
  const begin = (multi: boolean) => {
    const [a, b] = [...pts.current.values()];
    g.current = a ? { v: now.current, mid: b ? { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 } : a, d: b ? dist(a, b) : 0, multi, at: a } : null;
  };
  const down = (e: RPointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    pts.current.set(e.pointerId, at(e));
    setMoving(true);
    begin(pts.current.size > 1 || !!g.current?.multi);
  };
  const move = (e: RPointerEvent<HTMLDivElement>) => {
    const s = g.current;
    if (!s || !pts.current.has(e.pointerId)) return;
    pts.current.set(e.pointerId, at(e));
    const [a, b] = [...pts.current.values()];
    if (b) {
      const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
      const n = zoomAt(s.v, s.v.s * (dist(a, b) / (s.d || 1)), s.mid);
      setV(hold({ s: n.s, x: n.x + mid.x - s.mid.x, y: n.y + mid.y - s.mid.y }));
    } else if (s.v.s > 1) setV(hold({ s: s.v.s, x: s.v.x + a.x - s.mid.x, y: s.v.y + a.y - s.mid.y }));
    else if (!s.multi) setV({ s: 1, x: a.x - s.mid.x, y: 0 });
  };
  const up = (e: RPointerEvent<HTMLDivElement>) => {
    const s = g.current;
    if (!s || !pts.current.has(e.pointerId)) return;
    const end = at(e);
    pts.current.delete(e.pointerId);
    if (pts.current.size) { begin(true); return; }
    g.current = null;
    setMoving(false);
    const dx = end.x - s.at.x;
    if (s.v.s === 1 && !s.multi) {
      if (e.type === "pointerup" && Math.abs(dx) > 48) { go(dx < 0 ? 1 : -1); return; }
      setV(FIT);
    }
    if (e.type !== "pointerup" || s.multi || dist(end, s.at) > 10) return;
    const last = tap.current;
    if (e.timeStamp - last.t < 300 && dist(end, last) < 30) { tap.current = { t: 0, x: 0, y: 0 }; setV(s.v.s > 1 ? FIT : zoomAt(FIT, 2.5, end)); }
    else tap.current = { t: e.timeStamp, ...end };
  };
  if (!p) return null;
  const big = v.s > 1;
  const note = caption?.(i);
  return (
    <div className="pz" role="dialog" aria-modal="true" aria-label="사진 크게 보기">
      <div className="pz-top">
        <button type="button" className="pz-b" onClick={onClose} aria-label="닫기" autoFocus>{Ic.close}</button>
        <span className="pz-n">{photos.length > 1 ? `${i + 1} / ${photos.length}` : ""}</span>
        <span className="pz-r">
          <button type="button" className="pz-b" onClick={() => setV(big ? FIT : hold({ s: 2.5, x: 0, y: 0 }))} aria-label={big ? "원래 크기로" : "크게"}>{big ? Out : In}</button>
          {CAN_SAVE && <button type="button" className="pz-b" disabled={!url} aria-label="사진 저장" onClick={() => { setFail(false); savePhoto(url!).catch((e: unknown) => { if ((e as Error)?.name !== "AbortError") setFail(true); }); }}>{Down}</button>}
        </span>
      </div>
      {fail && <p className="pz-err" role="alert">사진을 저장하지 못했어요. 다시 눌러 주세요.</p>}
      <div ref={stage} className="pz-stage" onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}>
        {url ? <img ref={img} key={p.id} src={url} alt={`사진 ${i + 1}`} draggable={false} style={{ transform: `translate(${v.x}px,${v.y}px) scale(${v.s})`, transition: moving ? "none" : undefined }} /> : <span className="pz-wait" aria-busy="true" />}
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
