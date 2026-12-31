import { useCallback, useEffect, useState, type CSSProperties, type Ref } from "react";
import { Link, useLocation } from "react-router";
import { usePhotoUrl } from "@/api/feed";
import { useSheetBack } from "@/components/useSheetBack";
import { usePhotoZoom } from "../usePhotoZoom";
import { SAVED, SAVE_FAILED, useSavePhoto } from "../useSavePhoto";

/**
 * 사진 크게 보기(v2). 검은 바탕에서 넘겨 본다. 얼굴 상자가 있으면(반 사진 TeacherPhoto.faces, box = 원본 픽셀 x1,y1,x2,y2)
 * 이미지 크기에 꼭 맞춘 틀 위에 비율로 올려 얼굴 위치에 정확히 이름표를 단다. 애매한 얼굴은 파란 '누구?'로 얼굴 확인에 보낸다.
 * 피드 사진(PostView.photos)에는 얼굴 정보가 없어 이름표 없이 보여 준다.
 * 키우고 끄는 손동작은 학부모 화면과 같은 usePhotoZoom. 사진과 이름표를 한 틀째 옮기고, 이름표 글자와 상자 줄은 --z로 나눠 같은 크기를 지킨다.
 */
export type ViewFace = { id: string; box: number[]; child_id: string | null; decision: string; decided_by?: string | null; decided_at?: string | null };
export type ViewPhoto = { id: string; status?: string; file_url: string; faces?: ViewFace[] };

/** 사진 속 얼굴을 누르면 이동할 얼굴 확인·변경 주소. 애매한 얼굴과 이미 정해진 얼굴 모두 같은 화면(FacesV2)을 쓴다 */
export function faceEditPath(
  photo: Pick<ViewPhoto, "id" | "status">,
  face: Pick<ViewFace, "id" | "decision">,
  date?: string,
  returnTo?: string,
) {
  const q = new URLSearchParams();
  if (date) q.set("date", date);
  if (photo.status === "blurry") q.set("blurry", "1");
  if (returnTo) q.set("return", returnTo);
  q.set("photo", photo.id);
  q.set("face", face.id);
  return `/teacher/photos/faces?${q.toString()}`;
}

/** 퇴소·동의 철회로 얼굴 자료가 지워진 얼굴(정한 사람 없이 정한 시각만 남음) */
const isErasedFace = (f: Pick<ViewFace, "child_id" | "decided_by" | "decided_at">) => !f.child_id && !f.decided_by && !!f.decided_at;

function FaceTaggedPhoto({ p, url, box, style, name, date, returnTo, canEdit }: { p: ViewPhoto; url?: string; box: Ref<HTMLDivElement>; style: CSSProperties; name: (id: string) => string; date?: string; returnTo?: string; canEdit: boolean }) {
  const [size, setSize] = useState<[number, number] | null>(null);
  const loc = useLocation();
  const fromHere = `${loc.pathname}${loc.search}`;
  if (!url) return <span style={{ width: 120, height: 120 }} aria-busy />;
  return (
    <div ref={box} style={{ position: "relative", display: "inline-block", lineHeight: 0, maxWidth: "calc(100% - 24px)", ...style }}>
      <img src={url} alt="" draggable={false} onLoad={(e) => setSize([e.currentTarget.naturalWidth, e.currentTarget.naturalHeight])} style={{ display: "block", maxWidth: "100%", maxHeight: "62vh", width: "auto", height: "auto" }} />
      {size && (p.faces ?? []).filter((f) => f.box[2] > f.box[0]).map((f) => { /* 상자 0 = 얼굴 없는 사진에 선생님이 고른 아이라 그릴 자리가 없다 */
        const [x1, y1, x2, y2] = f.box; const [w, h] = size;
        const erased = isErasedFace(f);
        const q = f.decision === "ambiguous";
        const kidName = f.child_id ? name(f.child_id) : "";
        const label = q ? "누구?" : erased ? "지워진 얼굴" : f.child_id ? (kidName || "다른 반 아이") : f.decided_by ? "반 아이 아님" : "모르는 얼굴";
        const editable = canEdit && !erased;
        const tag = <span style={{ position: "absolute", left: "50%", top: "calc(100% + 4px / var(--z))", transform: "translateX(-50%) scale(calc(1 / var(--z)))", transformOrigin: "50% 0", whiteSpace: "nowrap", lineHeight: "18px", fontSize: 12, fontWeight: 700, padding: "1px 7px", borderRadius: 7, background: q ? "var(--blue-fill)" : "#fff", color: q ? "#fff" : "var(--ink)" }}>{label}{editable && !q && <span aria-hidden style={{ marginLeft: 3, opacity: 0.55 }}>›</span>}</span>;
        const st: CSSProperties = { position: "absolute", zIndex: 2, left: `${(x1 / w) * 100}%`, top: `${(y1 / h) * 100}%`, width: `${((x2 - x1) / w) * 100}%`, height: `${((y2 - y1) / h) * 100}%`, borderRadius: "calc(10px / var(--z))", border: `calc(2px / var(--z)) ${q ? "dashed #fff" : "solid rgba(255,255,255,.95)"}`, boxShadow: "0 0 0 calc(1px / var(--z)) rgba(0,0,0,.25)" };
        return editable
          ? <Link key={f.id} to={faceEditPath(p, f, date, returnTo)} replace state={{ from: fromHere, photoFaceEntry: "replace" }} draggable={false} aria-label={q ? "누구인지 고르기" : `${label} 이름 바꾸기`} style={st}>{tag}</Link>
          : <span key={f.id} style={st}>{tag}</span>;
      })}
    </div>
  );
}

/** remove: 넘기면 사진마다 [지우기]가 생긴다(DELETE /class-photos/{id}, 모든 집과 교사 목록에서 내려요). 두 번 눌러야 지운다 */
export default function PhotoViewer({ photos, start, onClose, name, caption, date, remove, editFaces = true, returnTo }: { photos: ViewPhoto[]; start: number; onClose: () => void; name: (id: string) => string; caption?: React.ReactNode; date?: string; remove?: (id: string) => Promise<void>; editFaces?: boolean; returnTo?: string }) {
  const [ask, setAsk] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  useSheetBack(true, onClose);
  const [i, setI] = useState(start);
  const go = useCallback((k: number) => setI((v) => Math.max(0, Math.min(photos.length - 1, v + k))), [photos.length]);
  const { stage, photo, big, scale, reset, toggle, style, hands } = usePhotoZoom<HTMLDivElement>(go);
  const p = photos[i];
  const file = usePhotoUrl(p?.file_url ?? "");
  const { save, saving, saved, failed: unsaved } = useSavePhoto(p?.id);
  useEffect(reset, [reset, i]);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); if (e.key === "ArrowRight") go(1); if (e.key === "ArrowLeft") go(-1); };
    window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k);
  }, [onClose, go]);
  if (!p) return null;
  const canEdit = editFaces && p.status !== "processing" && p.status !== "failed";
  const hasEditableFaces = canEdit && (p.faces ?? []).some((f) => f.box[2] > f.box[0] && !isErasedFace(f));
  return (
    <div role="dialog" aria-label="사진 크게 보기" style={{ position: "fixed", inset: 0, zIndex: 80, background: "#000", color: "#fff", display: "flex", flexDirection: "column" }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "14px 16px" }}>
        <button type="button" onClick={onClose} aria-label="닫기" style={{ fontSize: 24, lineHeight: 1, color: "#fff", width: 44, height: 44 }}>×</button>
        <span className="num" style={{ fontWeight: 700 }}>{i + 1} / {photos.length}</span>
        <div className="row" style={{ gap: 10 }}>
          <button type="button" aria-pressed={big} onClick={toggle} style={{ color: "#fff", fontSize: 14, fontWeight: 700, minHeight: 44 }}>{big ? "축소" : "확대"}</button>
          <button type="button" disabled={!file.data || saving} onClick={() => void save(file.data!, `사진-${date ?? "오늘"}-${i + 1}`)} style={{ color: "#fff", fontSize: 14, fontWeight: 700, minHeight: 44, opacity: file.data && !saving ? 1 : 0.5 }}>사진 저장</button>
          {remove && <button type="button" aria-label="이 사진 지우기" onClick={() => { setFailed(false); setAsk(true); }} style={{ color: "#fff", fontSize: 14, fontWeight: 700, minHeight: 44 }}>지우기</button>}
        </div>
      </div>
      {saved && <p role="status" style={{ padding: "0 16px 8px", textAlign: "center", fontSize: 14, fontWeight: 700 }}>{SAVED}</p>}
      {unsaved && <p role="alert" style={{ padding: "0 16px 8px", textAlign: "center", fontSize: 14, fontWeight: 700, color: "#FFB4A9" }}>{SAVE_FAILED}</p>}
      {ask && p && (
        <div role="alertdialog" aria-label="사진 지우기 확인" style={{ margin: "0 16px 8px", padding: 12, borderRadius: 12, background: "rgba(255,255,255,.14)", display: "grid", gap: 8 }}>
          <p style={{ fontSize: 14, lineHeight: 1.5 }}>이 사진을 지울까요? 보낸 가정에서도 내려가요.</p>
          {failed && <p role="alert" style={{ fontSize: 13, fontWeight: 700, color: "#FFB4A9" }}>지우지 못했어요. 다시 눌러 주세요.</p>}
          <div className="row" style={{ gap: 8 }}>
            <button type="button" disabled={busy} onClick={() => setAsk(false)} style={{ flex: 1, height: 44, borderRadius: 10, background: "rgba(255,255,255,.2)", color: "#fff", fontWeight: 700 }}>취소</button>
            <button type="button" disabled={busy} onClick={async () => { setBusy(true); setFailed(false); try { await remove!(p.id); setAsk(false); if (photos.length <= 1) onClose(); else setI((v) => Math.min(v, photos.length - 2)); } catch { setFailed(true); } finally { setBusy(false); } }} style={{ flex: 1, height: 44, borderRadius: 10, background: "#FF8086", color: "#14213D", fontWeight: 800 }}>{busy ? "지우는 중" : "지우기"}</button>
          </div>
        </div>
      )}
      <div ref={stage} {...hands} style={{ flex: 1, minHeight: 0, display: "grid", placeItems: "center", overflow: "hidden", position: "relative", touchAction: "none", userSelect: "none", WebkitUserSelect: "none", WebkitTouchCallout: "none" }}>
        <FaceTaggedPhoto key={p.id} p={p} url={file.data} box={photo} style={{ ...style, "--z": scale } as CSSProperties} name={name} date={date} returnTo={returnTo} canEdit={canEdit} />
      </div>
      {photos.length > 1 && (
        <div style={{ position: "relative", zIndex: 1, display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, padding: "0 16px 12px" }}>
          <button type="button" aria-label="이전 사진" disabled={i === 0} onClick={() => go(-1)} style={{ fontSize: 24, lineHeight: 1, color: "#fff", minWidth: 44, minHeight: 44, opacity: i === 0 ? 0.3 : 0.9 }}>‹</button>
          <span style={{ fontSize: 13, lineHeight: 1.4, textAlign: "center", color: "rgba(255,255,255,.8)", flex: 1 }}>{!caption && hasEditableFaces ? "얼굴이나 이름을 누르면 아이를 바꿀 수 있어요." : ""}</span>
          <button type="button" aria-label="다음 사진" disabled={i === photos.length - 1} onClick={() => go(1)} style={{ fontSize: 24, lineHeight: 1, color: "#fff", minWidth: 44, minHeight: 44, opacity: i === photos.length - 1 ? 0.3 : 0.9 }}>›</button>
        </div>
      )}
      {caption ? (
        <div style={{ padding: "0 16px 24px", fontSize: 14, lineHeight: 1.5, color: "rgba(255,255,255,.85)" }}>{caption}</div>
      ) : photos.length <= 1 && hasEditableFaces ? (
        <div style={{ padding: "0 16px 28px", fontSize: 13, lineHeight: 1.5, textAlign: "center", color: "rgba(255,255,255,.8)" }}>얼굴이나 이름을 누르면 아이를 바꿀 수 있어요.</div>
      ) : null}
    </div>
  );
}
