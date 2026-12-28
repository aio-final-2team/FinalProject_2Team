import { useSheetDrag } from "./useSheetDrag";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { AGENT } from "@/domain/agentNames";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useQueries } from "@tanstack/react-query";
import { useClassPhotos, type PhotoDay } from "@/api/classPhotos";
import { useClassroomConsents } from "@/api/consents";
import { ApiError, api } from "@/api/client";
import { useCreatePost, usePhotoUrl } from "@/api/feed";
import { fetchBlobUrl } from "@/api/client";
import { Back, Check } from "./Icons";
import { dayLong, KidGrid, thisWeek, useClassId, useKids } from "./media";
import { useTodayNotes } from "./NotesFlowV2";
import { photoDate } from "@/features/notes/photos/photoDate";
import PhotoViewer, { type ViewFace } from "./PhotoViewer";
import RecordSheet from "./RecordSheet";
import { addBlocked, blockedFaces } from "./blockedFaces";
import { useSheetBack } from "@/components/useSheetBack";
import { Fail } from "./OnState";

/**
 * 사진(v2, 12/22 이름 바꿈 · 지난 6일 앨범 추가) · 12/21 성주: 올린 사진은 알림장·가정에 보내기·반 피드에 쓰인다. 한 화면에서 헷갈리지 않게, 페이지 이동은 줄인다.
 * 12/22 성주 승인 순서: 1 사진 올리기(기록 시트) → 2 사진 속 아이 확인(FacesV2) → 3 보낼 곳 선택(이 화면)
 *   → 4 보낼 곳에 맞는 사진 고르기 → 5 공개 대상·글 확인 후 올리기(4·5는 같은 시트 안에서 넘김).
 * 위에서부터: 정리할 날(최근 7일) → 사진 AI가 한 일 + 지금 할 일 → 단계 1~3 → 고른 날 사진 → 다 보낸 날 앨범.
 * API: GET/POST classrooms/{id}/class-photos(PhotoDay), POST .../class-photos/publish {photo_ids ≤20}(사진에 붙은 아이 가정만),
 *      POST classrooms/{id}/posts(글+파일). 서버에 사진 시각·비슷한 사진 묶음이 없어 시간별 묶음은 넣지 않았다.
 */
type P = { id: string; status: string; file_url: string; faces?: (ViewFace & { det?: number; decided_by?: string | null; decided_at?: string | null })[] };
/** 얼굴을 못 찾은 사진에 선생님이 고른 아이(서버가 얼굴 자리 없이 넣는다: 상자 0) */
const pickedTag = (f: NonNullable<P["faces"]>[number]) => f.det === 0 && f.box.every((v) => v === 0);

const isPending = (p: P) => p.status !== "published" && p.status !== "removed" && p.status !== "blurry";
/** 12/23 가정에 아직 안 보낸 사진이 있는 날(최근 7일). 날짜 목록 API가 없어 하루씩 읽는다. 아직 안 보낸 사진이 있는 날만 칩으로, 얼굴 확인이 남은 날은 숫자를 파랑으로 */
function PendingDays({ cls, today, sel, onPick }: { cls: string; today: string; sel: string; onPick: (d: string) => void }) {
  const days = [0, 1, 2, 3, 4, 5, 6].map((n) => new Date(Date.parse(`${today}T00:00:00Z`) - n * 86400_000).toISOString().slice(0, 10));
  const qs = useQueries({ queries: days.map((d) => ({ queryKey: ["class-photos", cls, d], enabled: !!cls, retry: false, staleTime: 30_000, queryFn: () => api<PhotoDay>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${d}`) })) });
  const list = days.map((d, i) => { const data = qs[i].data; const items = (data?.items ?? []) as P[]; return { d, left: items.filter(isPending).length, faces: (data?.review ?? []).filter((r) => r.decision === "ambiguous").length }; })
    .filter((x) => x.left || x.d === sel || x.d === today);
  /* 오늘 말고 정리할 날이 없고 오늘을 보고 있으면 줄을 숨긴다 */
  if (sel === today && !list.some((x) => x.d !== today)) return null;
  const label = (d: string) => (d === today ? "오늘" : `${Number(d.slice(5, 7))}월 ${Number(d.slice(8))}일`);
  return (
    <section aria-label="정리할 날" style={{ display: "grid", gap: 6 }}>
      <p className="cap" style={{ fontWeight: 700 }}>가정에 아직 안 보낸 사진이 있는 날</p>
      <div role="tablist" className="row" style={{ gap: 6, overflowX: "auto", paddingBottom: 2 }}>
        {list.map((x) => { const on = x.d === sel; return (
          <button key={x.d} type="button" role="tab" aria-selected={on} onClick={() => onPick(x.d)} className={`btn sm${on ? " pri" : ""}`} style={{ flex: "none", gap: 6 }}>
            {label(x.d)}{(x.faces || x.left) > 0 && <span className={`acount dchip${x.faces ? " f" : ""}${on ? " on" : ""}`} aria-label={x.faces ? `이름 확인할 얼굴 ${x.faces}개` : `안 보낸 사진 ${x.left}장`}><span className="num">{x.faces || x.left}</span></span>}
          </button>
        ); })}
      </div>
    </section>
  );
}

/** 지난 6일 앨범(12/22 성주 B안). 날짜를 주는 API가 없어 하루씩 GET class-photos?taken_on=. 사진이 있는 날만 날짜 묶음으로 */
function PastAlbum({ cls, today, skip, onOpen }: { cls: string; today: string; skip: string; onOpen: (photos: P[], i: number, date: string) => void }) {
  const days = [1, 2, 3, 4, 5, 6].map((n) => new Date(Date.parse(`${today}T00:00:00Z`) - n * 86400_000).toISOString().slice(0, 10));
  const qs = useQueries({ queries: days.map((d) => ({ queryKey: ["class-photos", cls, d], enabled: !!cls, retry: false, staleTime: 60_000, queryFn: () => api<PhotoDay>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${d}`) })) });
  /* 다 보낸 날만 앨범으로. 아직 정리할 사진이 있는 날은 위 '정리할 날'에서 고른다 */
  const groups = days.map((d, i) => ({ d, items: (qs[i].data?.items ?? []) as P[] })).filter((g) => g.d !== skip && g.items.length && !g.items.some(isPending));
  if (!groups.length) return null;
  return (
    <>
      {groups.map((g) => (
        <div key={g.d} style={{ display: "grid", gap: 8 }}>
          <div className="sh"><h2 style={{ fontSize: 15 }}>{dayLong(g.d)}</h2><span className="cap num">{g.items.length}장</span></div>
          <div className="jrow">
            {g.items.map((p, i) => <Thumb key={p.id} p={p} row tag={p.status === "failed" ? "정리 못함" : undefined} onClick={() => onOpen(g.items, i, g.d)} />)}
            <i aria-hidden className="jfill" />
          </div>
        </div>
      ))}
    </>
  );
}
/** num: 반 피드처럼 고른 순서가 중요한 곳에서 체크 대신 번호를 보인다 */
/* row: 줄 맞춤 앨범(사진마다 원래 비율 그대로, 줄 높이만 맞춘다). 아니면 정사각 칸 안에 전체가 보이게 */
/* 12/23 이름표 톤: name 이름(흰 바탕) · q 선생님이 할 일(파랑 채움) · ask 물어볼 것(파랑 테두리) · mute 흐림·정리 중(어두운 반투명) */
type Tone = "name" | "q" | "ask" | "mute";
function Thumb({ p, tag, q, on, num, dim, onClick, row }: { p: P; tag?: string; q?: Tone | boolean; on?: boolean; num?: number; dim?: boolean; onClick?: () => void; row?: boolean }) {
  const url = usePhotoUrl(p.file_url);
  const [ratio, setRatio] = useState(4 / 3);
  const rowStyle = row ? { flex: `${ratio} 1 ${Math.round(ratio * 112)}px`, minWidth: 0, maxWidth: Math.round(ratio * 150) } : {};
  const body = (
    <>
      {url.data ? <img src={url.data} alt="" onLoad={(e) => { const i = e.currentTarget; if (i.naturalHeight) setRatio(i.naturalWidth / i.naturalHeight); }} style={{ width: "100%", aspectRatio: row ? String(ratio) : "4 / 3", objectFit: row ? "cover" : "contain", borderRadius: 10, display: "block", opacity: dim ? 0.35 : 1 }} /> : <span style={{ display: "block", aspectRatio: row ? String(ratio) : "4 / 3", borderRadius: 10, background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }} />}
      {tag && <span className={`ptag ${q === true ? "q" : q || "name"}`}>{tag}</span>}
      {on !== undefined && <span style={{ position: "absolute", top: 5, right: 5, width: 22, height: 22, borderRadius: "50%", display: "grid", placeItems: "center", color: "#fff", background: on ? "var(--blue-fill)" : "rgba(0,0,0,.25)", border: on ? 0 : "1.5px solid #fff", fontSize: 12, fontWeight: 700 }}>{on && (num ? <span className="num">{num}</span> : <Check />)}</span>}
    </>
  );
  return onClick ? <button type="button" onClick={onClick} style={{ position: "relative", display: "block", ...rowStyle }} aria-pressed={on}>{body}</button> : <div style={{ position: "relative", ...rowStyle }}>{body}</div>;
}

const chunk = <T,>(a: T[], n: number) => Array.from({ length: Math.ceil(a.length / n) }, (_, i) => a.slice(i * n, i * n + n));
/** 이름 몇 개만 보이고 나머지는 '외 N명' */
const names3 = (a: string[]) => (a.length > 3 ? `${a.slice(0, 3).join(", ")} 외 ${a.length - 3}명` : a.join(", "));

/** 단계 줄: 번호 동그라미(끝남=체크) + 제목 + 상태 한 줄 + 지금 단계일 때만 버튼 */
function Step({ n, title, note, state, children }: { n: number; title: string; note: string; state: "done" | "now" | "wait"; children?: ReactNode }) {
  return (
    <div className="row" style={{ gap: 12, alignItems: "center", padding: "12px 0" }} aria-current={state === "now" ? "step" : undefined}>
      <span className="num" aria-hidden style={{ flex: "none", width: 26, height: 26, borderRadius: "50%", display: "grid", placeItems: "center", fontSize: 13, fontWeight: 700, background: state === "done" ? "var(--tint)" : state === "now" ? "var(--blue-fill)" : "transparent", boxShadow: state === "wait" ? "inset 0 0 0 1.5px var(--line)" : undefined, color: state === "done" ? "var(--blue-ink)" : state === "now" ? "#fff" : "var(--ink3)" }}>{state === "done" ? <Check /> : n}</span>
      <div className="f1" style={{ minWidth: 0 }}>
        <p style={{ fontSize: 15, fontWeight: 700, color: state === "wait" ? "var(--ink2)" : "var(--ink)" }}><span className="sr-only">{n}단계 </span>{title}</p>
        <p className="cap">{note}</p>
      </div>
      {children}
    </div>
  );
}

export default function PhotosV2() {
  const cls = useClassId();
  const { today } = thisWeek();
  /* 12/23 성주: 알림장은 그날 찍은 사진으로(서버 그대로). 지난 날 사진은 나중에 가정에 보내려고 고른다. 기본은 오늘 */
  const [sp, setSp] = useSearchParams();
  /* 알림장에서 왔으면 쓰던 알림장으로 돌아간다(고른 활동은 알림장이 되살린다) */
  const [backTo] = useState(() => (sp.get("return") === "notes" ? { to: "/teacher/notes", label: "오늘 알림장" } : { to: "/teacher/all", label: "전체" }));
  const sel = photoDate(sp.get("date"), today);
  const isToday = sel === today;
  const selLabel = isToday ? "오늘" : dayLong(sel).replace(/ [월화수목금토일]요일$/, "");
  const pickDay = (d: string) => { const n = new URLSearchParams(sp); if (d === today) n.delete("date"); else n.set("date", d); setSp(n, { replace: true }); };
  const { day, upload, publish, noChildren, remove, assign, tagChildren } = useClassPhotos(cls, sel);
  const date = sel;
  /* 12/24 '아이가 있나요?' 답은 서버가 기억한다(no_children·선생님이 고른 아이·'반 아이 아님'으로 정한 얼굴). empty는 누른 직후 화면 값 */
  const [empty, setEmpty] = useState<Record<string, boolean>>({});
  const [tagging, setTagging] = useState<string | null>(null);
  const [tagPick, setTagPick] = useState<string[]>([]);
  const [tagErr, setTagErr] = useState("");
  const [emptyErr, setEmptyErr] = useState("");
  const kids = useKids();
  /* 12/24 #767: 고를 수 있는 아이는 보호자가 얼굴 찾기에 동의한 아이(동의 현황의 complete)만. 나머지는 흐리게 */
  const consents = useClassroomConsents(tagging ? cls : undefined);
  const noConsent = (id: string) => !!consents.data && !consents.data.some((c) => c.child_id === id && c.complete);
  const notes = useTodayNotes();
  const post = useCreatePost({ kind: "class", id: cls });
  /* 12/22 올리기는 기록 시트의 사진 고르기(번호 격자)와 같은 흐름 하나로 */
  const [pickOpen, setPickOpen] = useState(false);
  const [back, setBack] = useState<string[]>([]); /* 흐린 사진 중 선생님이 다시 넣은 것 */
  const [sheet, setSheet] = useState<"home" | "feed" | null>(null);
  /* 시트 안 단계: 4 사진 고르기 → 5 확인하고 올리기 */
  const [stage, setStage] = useState<"pick" | "confirm">("pick");
  const [off, setOff] = useState<Record<string, boolean>>({});
  const [pick, setPick] = useState<string[]>([]);
  const [text, setText] = useState("");
  const [done, setDone] = useState("");
  const [sendError, setSendError] = useState("");
  const [view, setView] = useState<number | null>(null);
  const nav = useNavigate();
  const fromFeed = false; /* 12/23 반 피드 올리기를 숨겨서 ?feed=1로 시트를 열지 않는다 */
  const destinationStep = sp.get("step") === "destination";
  const destinationRef = useRef<HTMLElement>(null);
  useEffect(() => { void day.refetch(); }, []); // eslint-disable-line react-hooks/exhaustive-deps -- 얼굴 확인에서 돌아오면 새로 받는다
  useEffect(() => { if (destinationStep) destinationRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }); }, [destinationStep]);

  const d = day.data;
  const items = (d?.items ?? []) as P[];
  const blurry = (d?.blurry ?? []).filter((id) => !back.includes(id));
  /* 확인할 얼굴 = 애매한 얼굴 + 보내기에서 서버가 막은 얼굴(자동으로 붙은 이름도 담임이 정해야 하는 때) */
  const ambiguous = (d?.review ?? []).filter((r) => r.decision === "ambiguous") as { id: string; photo_id: string }[];
  const [blockedAt, setBlockedAt] = useState(0); /* 막힌 얼굴을 새로 적으면 다시 읽는다 */
  const blocked = useMemo(() => blockedFaces(cls, sel), [cls, sel, blockedAt]); // eslint-disable-line react-hooks/exhaustive-deps
  const review = [...ambiguous, ...blocked.filter((b) => !ambiguous.some((r) => r.id === b.face_id) && items.some((p) => p.id === b.photo_id && ["ready", "blurry"].includes(p.status) && (p.faces ?? []).some((f) => f.id === b.face_id)))
    .map((b) => ({ id: b.face_id, photo_id: b.photo_id }))];
  const groups = d?.children ?? [];
  const [past, setPast] = useState<{ photos: P[]; i: number; date: string } | null>(null);
  const name = (id: string) => kids.data?.find((k) => k.id === id)?.display_name ?? "";
  const whoIn = (pid: string) => groups.filter((g) => g.photo_ids.includes(pid)).map((g) => name(g.child_id)).filter(Boolean);
  const tagOf = (p: P) => {
    if (p.status === "failed") return { t: "정리 못함", q: "mute" as Tone };
    if (blurry.includes(p.id)) return { t: "흐림", q: "mute" as Tone };
    if (review.some((r) => r.photo_id === p.id)) return { t: "확인 필요", q: "q" as Tone };
    const w = whoIn(p.id);
    if (!w.length) return p.status === "processing" ? { t: "정리 중", q: "mute" as Tone } : faceless.some((x) => x.id === p.id) ? (answer(p) === "empty" ? { t: "아이 없음", q: "mute" as Tone } : isToday ? { t: "아이 있나요?", q: "ask" as Tone } : undefined) : undefined;
    return { t: w.length > 1 ? `${w[0]} 외 ${w.length - 1}` : w[0] };
  };
  const usable = items.filter((p) => p.status !== "failed" && !blurry.includes(p.id));
  /* 정리가 끝났는데 반 아이를 못 찾은 사진: 얼굴이 없거나, 찾은 얼굴이 다 '모르는 얼굴'(확인할 얼굴 없음). 선생님이 고른 아이만 있는 사진도 여기서 되돌린다.
     흐린 사진은 어차피 빼므로 묻지 않는다. 12/24 QA: 얼굴로 잘못 잡힌 것이 있는 사진·다 '반 아이 아님'으로 한 사진이 '?'로 멈췄다 */
  const faceless = items.filter((p) => !blurry.includes(p.id) && (p.status === "ready" || p.status === "blurry") && (p.faces ?? []).every((f) => pickedTag(f) || (!f.child_id && f.decision === "unknown")));
  const tagged = (p: P) => (p.faces ?? []).filter((f) => pickedTag(f) && f.child_id).map((f) => name(f.child_id!)).filter(Boolean);
  const unknownLeft = (p: P) => (p.faces ?? []).filter((f) => !pickedTag(f) && !f.decided_by);
  /* 답: kids = 선생님이 아이를 골랐음, empty = 아이 없음(얼굴 없으면 서버 no_children, 얼굴 있으면 다 '반 아이 아님'으로 정함) */
  const answer = (p: P): "kids" | "empty" | undefined => (p.faces ?? []).some((f) => pickedTag(f) && f.child_id) ? "kids" : p.faces?.length ? (unknownLeft(p).length ? undefined : "empty") : (empty[p.id] ?? (d?.no_children ?? []).includes(p.id)) ? "empty" : undefined;
  const markEmpty = async (p: P, confirmed: boolean) => {
    setEmptyErr("");
    if (p.faces?.length) { /* 모르는 얼굴만 있는 사진: 얼굴마다 '반 아이 아님'으로 정한다 */
      try { for (const f of unknownLeft(p)) await assign.mutateAsync({ photo: p.id, face: f.id, child: null }); }
      catch { setEmptyErr("저장하지 못했어요. 다시 눌러 주세요."); }
      return;
    }
    setEmpty((v) => ({ ...v, [p.id]: confirmed }));
    try { await noChildren.mutateAsync({ photo: p.id, confirmed }); }
    catch { setEmpty((v) => ({ ...v, [p.id]: !confirmed })); setEmptyErr("저장하지 못했어요. 다시 눌러 주세요."); }
    setEmpty((v) => { const n = { ...v }; delete n[p.id]; return n; });
  };
  const openTag = (id: string) => { setTagErr(""); setTagPick([]); setTagging(id); };
  const saveTags = async (id: string, children: string[]) => {
    setTagErr("");
    try { await tagChildren.mutateAsync({ photo: id, children }); setTagging(null); }
    catch (error) { const m = error instanceof ApiError ? error.message : ""; if (tagging) setTagErr(m || "저장하지 못했어요. 다시 눌러 주세요."); else setEmptyErr(m || "저장하지 못했어요. 다시 눌러 주세요."); }
  };
  /* 가정에 보내기 후보: 이름이 붙었고 아직 확인할 얼굴이 없고 안 보낸 사진 */
  const sendable = usable.filter((p) => p.status !== "published" && whoIn(p.id).length > 0 && !review.some((r) => r.photo_id === p.id));
  const processing = items.some((p) => p.status === "processing");
  const currentStep = !items.length ? 1 : processing || review.length ? 2 : 3;
  const failed = items.filter((p) => p.status === "failed");
  const sent = items.filter((p) => p.status === "published").length;
  const sendIds = sendable.filter((p) => !off[p.id]).map((p) => p.id);
  /* 12/24 지혜: 얼굴을 모두 알아봤으면 나온 아이 집에만, 하나라도 못 알아봤으면 반 모든 집에(서버 audience와 같은 규칙) */
  const wide = sendable.some((p) => sendIds.includes(p.id) && (p.faces ?? []).some((f) => !f.child_id && !f.decided_by && !f.decided_at));
  const reach = new Set([...groups.filter((g) => g.photo_ids.some((id) => sendIds.includes(id))).map((g) => g.child_id), ...(wide ? (kids.data ?? []).map((k) => k.id) : [])]);
  const homes = reach.size;
  const homeNames = [...reach].map(name).filter(Boolean);
  const openSheet = (s: "home" | "feed") => { setOff({}); setSendError(""); setStage("pick"); setDone(""); setSheet(s); };
  const closeSheet = () => (fromFeed && sheet === "feed" ? nav("/teacher/feed") : setSheet(null));
  useEffect(() => { if (fromFeed && day.data?.items.length) { setStage("pick"); setSheet((v) => v ?? "feed"); } }, [fromFeed, day.data?.items.length]);
  const dayLine = date === today ? notes.data?.flatMap((n) => n.content.items).find((x) => x.key === "day")?.value ?? "" : "";
  useEffect(() => { if (sheet === "feed") setText((t) => t || dayLine); }, [sheet, dayLine]);
  const chosen = sheet === "home" ? sendable.filter((p) => !off[p.id]) : pick.map((id) => usable.find((p) => p.id === id)).filter((p): p is P => !!p);

  /* 잘못 올린 사진 지우기(DELETE /class-photos/{id}) */
  const removePhoto = async (id: string) => { await remove.mutateAsync(id); };
  const doSend = async () => {
    const sentIds: string[] = [];
    setSendError("");
    try {
      for (const ids of chunk(sendIds, 20)) {
        await publish.mutateAsync(ids);
        sentIds.push(...ids);
      }
      setSheet(null); setOff({}); setDone(`${sendIds.length}장을 ${homes}가정 앨범에 보냈어요.`);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        const faces = (error.details as { faces?: { photo_id?: string; face_id?: string }[] } | undefined)?.faces ?? [];
        const blockedIds = [...new Set(faces.map((face) => face.photo_id).filter((id): id is string => !!id))];
        if (blockedIds.length) {
          addBlocked(cls, sel, faces.filter((f): f is { photo_id: string; face_id: string } => !!f.photo_id && !!f.face_id));
          setBlockedAt((n) => n + 1);
          void day.refetch();
          setOff((current) => ({ ...current, ...Object.fromEntries(sentIds.map((id) => [id, true])) }));
          const partial = sentIds.length ? `앞서 ${sentIds.length}장은 보냈어요. ` : "";
          setSendError(`${partial}확인할 얼굴 ${faces.length}개가 있는 사진 ${blockedIds.length}장은 뺐어요. ${sendIds.length > sentIds.length + blockedIds.length ? "나머지는 바로 보낼 수 있어요." : "사진 속 아이를 확인하면 보낼 수 있어요."}`);
          return;
        }
        setSendError(error.message || "사진 상태가 바뀌었어요. 다시 확인해 주세요.");
        return;
      }
      setSendError(error instanceof ApiError && error.status < 500 && error.message ? error.message : "사진을 보내지 못했어요. 다시 눌러 주세요.");
    }
  };
  const doPost = async () => {
    setSendError("");
    const postIds = chosen.map((p) => p.id);
    if (!postIds.length) {
      setSendError("올릴 사진을 다시 골라 주세요.");
      return;
    }
    try {
      const files = await Promise.all(postIds.map(async (id, i) => {
        const p = items.find((x) => x.id === id)!;
        const blob = await (await fetch(await fetchBlobUrl(p.file_url))).blob();
        return new File([blob], `photo-${i + 1}.jpg`, { type: blob.type || "image/jpeg" });
      }));
      await post.mutateAsync({ body: text.trim(), files, tags: postIds.map((id) => groups.filter((g) => g.photo_ids.includes(id)).map((g) => g.child_id)) });
      setSheet(null); setPick([]);
      if (fromFeed) nav("/teacher/feed"); else setDone(`반 피드에 사진 ${files.length}장을 올렸어요.`);
    } catch {
      setSendError("반 피드에 올리지 못했어요. 다시 눌러 주세요.");
    }
  };

  /* 맨 위: 사진 AI가 실제로 한 일(0인 항목은 빼고) + 지금 할 일 하나 */
  const aiDid = processing ? [] : [blurry.length ? `흐린 사진 ${blurry.length}장 뺌` : "", groups.length ? `아이별로 나눔 ${groups.length}명` : ""].filter(Boolean); /* 확인할 얼굴 수는 확인하기 단계에만 */
  const aiLine = !items.length ? "아직 살펴본 사진이 없어요." : processing ? `사진 ${items.length}장을 살펴보고 있어요.` : `${selLabel} 사진 ${items.length}장을 살펴봤어요.`;
  const todo = !isToday ? (review.length ? "이름을 확인하면 가정에 보낼 수 있어요" : failed.length && !sendable.length ? `정리하지 못한 사진 ${failed.length}장을 다시 올려 주세요` : sendable.length ? "가정에 보낼 사진을 골라 주세요" : "가정에 보낼 사진이 없어요") : currentStep === 1 ? "사진을 올려 주세요" : processing ? "사진 정리가 끝나면 얼굴을 확인해 주세요" : review.length ? "사진 속 아이 이름을 확인해 주세요" : failed.length ? `정리하지 못한 사진 ${failed.length}장을 다시 올려 주세요` : usable.length ? "보낼 곳을 골라 주세요" : "보낼 수 있는 사진이 없어요";
  const home = sheet === "home";
  /* v2.css에 버튼 disabled 모양이 없어 흐리게만 */
  const dimIf = (ok: boolean) => (ok ? undefined : { opacity: 0.45 });

  useSheetBack(!!sheet, closeSheet);
  const sc = useSheetDrag(closeSheet, sheet === "feed" && !!text.trim());
  useSheetBack(!!tagging, () => setTagging(null));
  const tagSc = useSheetDrag(() => setTagging(null));
  return (
    <>
      <header className="hd">
        <div className="f1"><Link to={backTo.to} className="back"><Back />{backTo.label}</Link><h1>사진</h1>{sent > 0 && <p className="sub num">가정에 보냄 {sent}장</p>}</div>
        {items.length > 0 && <button type="button" className="btn gray sm" style={{ marginTop: 28, flex: "none" }} onClick={() => setPickOpen(true)}>+ 올리기</button>}
      </header>
      <main className="main">
        {done && <p className="ai" role="status"><img src="/v2/on.svg" alt="" /><span>{done}</span></p>}
        <PendingDays cls={cls} today={today} sel={sel} onPick={pickDay} />
        <section className="card" aria-label={`${AGENT.photo}가 한 일과 지금 할 일`} style={{ gap: 10 }}>
          {/* 12/23 정돈: 맨 위는 지금 할 일 한 문장(굵게), 그 아래 AI가 한 일. 버튼은 단계 안에만 둔다 */}
          <div className="row" style={{ gap: 10, alignItems: "flex-start" }}>
            <img src="/v2/on.svg" alt="" style={{ width: 26, height: 26, flex: "none" }} />
            <div className="f1" style={{ minWidth: 0 }}>
              <p className="hl">{todo}</p>
              <p className="fn" style={{ marginTop: 2 }}><b>{AGENT.photo}</b> {aiLine}{failed.length > 0 && <> 이미 다시 올렸다면 그대로 두면 돼요.</>}</p>
            </div>
          </div>
          {aiDid.length > 0 && <div className="chips">{aiDid.map((t) => <span key={t} className="chip num">{t}</span>)}</div>}
        </section>

        <section ref={destinationRef} className="card tight" aria-label="사진 올리는 순서" style={{ gap: 0, paddingTop: 2, paddingBottom: 2, scrollMarginTop: 12, boxShadow: destinationStep && currentStep === 3 ? "inset 0 0 0 2px var(--blue)" : undefined }}>
          <Step n={1} title="확인하기" state={!items.length ? "wait" : processing || review.length ? "now" : "done"} note={!items.length ? (isToday ? "사진을 올리면 포토 에이전트가 아이별로 나눠요" : "사진을 올린 뒤 확인해요") : processing ? `${AGENT.photo}가 얼굴을 살펴보고 있어요` : review.length || faceless.length ? [review.length ? `이름 확인할 얼굴 ${review.length}개` : "", isToday && faceless.length ? `아이를 찾지 못한 사진 ${faceless.length}장` : ""].filter(Boolean).join(" · ") : "확인을 마쳤어요"} />
          {isToday && !items.length && <button type="button" className="b1" style={{ margin: "0 0 12px" }} onClick={() => setPickOpen(true)}>사진 올리기</button>}
          {isToday && failed.length > 0 && !processing && <button type="button" className="btn" style={{ margin: "0 0 12px" }} onClick={() => setPickOpen(true)}>정리 못한 사진 다시 올리기</button>}
          {!processing && (review.length > 0 || (isToday && faceless.length > 0)) && (
            <div style={{ display: "grid", gap: 12, paddingBottom: 12 }}>
              {review.length > 0 && (
                <div className="row" style={{ gap: 10, alignItems: "center", borderRadius: 12, padding: "10px 12px", boxShadow: "inset 0 0 0 1px var(--line)" }}>
                  <div className="f1" style={{ minWidth: 0 }}>
                    <p style={{ fontSize: 15, fontWeight: 700 }}>이름 확인할 얼굴 <span className="num">{review.length}</span>개</p>
                    <p className="cap">{AGENT.photo}가 누구인지 확신하지 못한 얼굴이에요</p>
                  </div>
                  <Link to={`/teacher/photos/faces?return=upload${isToday ? "" : `&date=${sel}`}`} className="btn pri sm" style={{ flex: "none" }}>얼굴 확인</Link>
                </div>
              )}
              {isToday && faceless.length > 0 && (
                <div aria-label="얼굴을 찾지 못한 사진" style={{ display: "grid", gap: 8 }}>
                  <div>
                    <p style={{ fontSize: 15, fontWeight: 700 }}>이 사진들에 아이가 있나요? <span className="num">{faceless.length}</span>장</p>
                    <p className="cap" style={{ marginTop: 2 }}>반 아이를 찾지 못했어요. 아이가 있으면 골라 주세요, 그 집에 보낼 수 있어요. 아이가 없는 사진만 알림장 초안에 쓸 수 있어요.</p>
                  </div>
                  <div className="fgrid">
                    {faceless.map((p) => {
                      const a = answer(p);
                      return (
                        <div key={p.id} style={{ display: "grid", gap: 6 }}>
                          <Thumb p={p} onClick={() => setView(items.indexOf(p))} />
                          {a === undefined ? (
                            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 4 }}>
                              <button type="button" className="btn sm" style={{ padding: 0 }} onClick={() => openTag(p.id)}>있어요</button>
                              <button type="button" className="btn sm" style={{ padding: 0 }} onClick={() => markEmpty(p, true)}>없어요</button>
                            </div>
                          ) : (
                            /* 되돌리기: 고른 아이는 떼고, 아이 없음은 얼굴 없는 사진이면 취소·얼굴 있는 사진이면 아이 고르기로 */
                            <button type="button" className="btn sm" style={{ padding: 0, whiteSpace: "nowrap", background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)", color: "var(--ink2)" }} onClick={() => (a === "kids" ? saveTags(p.id, []) : p.faces?.length ? openTag(p.id) : markEmpty(p, false))}><span aria-hidden="true">↺ </span>{a === "kids" ? `${tagged(p)[0] ?? "아이 있음"}${tagged(p).length > 1 ? ` 외 ${tagged(p).length - 1}` : ""}` : "아이 없음"}<span className="sr-only">, 눌러서 되돌리기</span></button>
                          )}
                        </div>
                      );
                    })}
                  </div>
                  {emptyErr && <Fail>{emptyErr}</Fail>}
                </div>
              )}
            </div>
          )}
          <div style={{ height: 1, background: "var(--sep)" }} />
          <Step n={2} title={isToday ? "보내기" : "가정에 보내기"} state={currentStep === 3 ? "now" : "wait"} note={currentStep < 3 ? (isToday ? "이름 확인을 마치면 보낼 곳을 고를 수 있어요" : "이름 확인을 마치면 보낼 사진을 고를 수 있어요") : "고른 곳에 맞는 사진만 보여 드려요"} />
          {currentStep === 3 && (
            <div role="group" aria-label="보낼 곳" style={{ display: "grid", gap: 8, paddingBottom: 12 }}>
              {([
                { k: "home" as const, t: "가정에 보내기", who: "사진 속 아이 가정만 봐요. 못 알아본 얼굴이 있으면 반 모든 가정이 봐요", n: sendable.length ? `${sendable.length}장` : "사진 없음", ok: sendable.length > 0 },
                /* 12/23 반 피드는 보호자끼리만 보는 서버 규칙이라 선생님은 올릴 수 없다(403). 올리기 칸은 숨긴다 */
              ]).filter((o) => isToday || o.k === "home").map((o) => (
                <button key={o.k} type="button" disabled={!o.ok} onClick={() => openSheet(o.k)} style={{ display: "flex", alignItems: "center", gap: 12, width: "100%", textAlign: "left", padding: "12px 14px", borderRadius: 14, background: "var(--card)", boxShadow: "inset 0 0 0 1.5px var(--btn2)", ...dimIf(o.ok) }}>
                  <div className="f1" style={{ minWidth: 0 }}>
                    <p style={{ fontSize: 16, fontWeight: 700 }}>{o.t}</p>
                    <p className="cap">{o.who}</p>
                  </div>
                  <span className="cap num" style={{ color: "var(--blue-ink)", fontWeight: 700 }}>{o.n}</span>
                  <span aria-hidden style={{ color: "var(--ink3)", fontSize: 18 }}>›</span>
                </button>
              ))}
            </div>
          )}
        </section>
        <section aria-label={`${selLabel} 사진`} style={{ display: "grid", gap: 8 }}>
          <div className="sh">
            <h2>{selLabel} 사진 {items.length}</h2>
            {(d?.blurry.length ?? 0) > 0 && <button type="button" className="btn gray sm" onClick={() => setBack(blurry.length ? d!.blurry : [])}>{blurry.length ? "흐린 사진 다시 넣기" : "흐린 사진 빼기"}</button>}
          </div>
          {items.length ? <div className="jrow">
            {items.map((p, i) => { const t = tagOf(p); return <Thumb key={p.id} p={p} row tag={t?.t} q={t?.q} dim={blurry.includes(p.id)} onClick={() => setView(i)} />; })}
            <i aria-hidden className="jfill" />
            {upload.isPending && <span aria-busy style={{ aspectRatio: "1", borderRadius: 10, background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }} />}
          </div> : !day.isLoading ? <p className="cap">{isToday ? "오늘 올린 사진이 여기에 모여요." : "이 날 올린 사진이 없어요."}</p> : null}
        </section>
        <PastAlbum cls={cls} today={today} skip={sel} onOpen={(photos, i, albumDate) => setPast({ photos, i, date: albumDate })} />
      </main>

      {view !== null && <PhotoViewer photos={items} start={view} onClose={() => setView(null)} name={name} date={date === today ? undefined : date} remove={removePhoto} />}
      {tagging && (
        <>
          <div className="scrim" onClick={() => void tagSc.close()} />
          <div className="sheet" role="dialog" aria-label="사진 속 아이 고르기" style={{ maxHeight: "92%", overflow: "auto" }}>
            {tagSc.grab}
            <div className="row" style={{ gap: 6, alignItems: "center", flex: "none" }}>
              <div className="f1"><p className="hl dp" style={{ fontSize: 19 }}>사진 속 아이 고르기</p><p className="cap">고른 아이 집에 이 사진을 보낼 수 있어요</p></div>
              <button type="button" aria-label="닫기" onClick={() => void tagSc.close()} style={{ fontSize: 24, lineHeight: 1, width: 36, flex: "none" }}>×</button>
            </div>
            {items.find((p) => p.id === tagging) && <div style={{ width: 140, flex: "none" }}><Thumb p={items.find((p) => p.id === tagging)!} /></div>}
            <KidGrid kids={kids.data ?? []} on={(id) => tagPick.includes(id)} off={noConsent} onPick={(id) => setTagPick((a) => (a.includes(id) ? a.filter((x) => x !== id) : [...a, id]))} disabled={tagChildren.isPending} />
            {(kids.data ?? []).some((k) => noConsent(k.id)) && <p className="cap">흐린 아이는 보호자가 아직 얼굴 찾기에 동의하지 않아 고를 수 없어요.</p>}
            <button type="button" className="b1" style={{ flex: "none", ...dimIf(tagPick.length > 0 && !tagChildren.isPending) }} disabled={!tagPick.length || tagChildren.isPending} onClick={() => saveTags(tagging, tagPick)}>{tagChildren.isPending ? "저장하는 중" : tagPick.length ? `${tagPick.length}명 저장` : "아이를 골라 주세요"}</button>
            {tagErr && <Fail>{tagErr}</Fail>}
          </div>
        </>
      )}
      {pickOpen && <RecordSheet start="photo" date={date} onClose={() => setPickOpen(false)} />}
      {past && <PhotoViewer photos={past.photos} start={past.i} onClose={() => setPast(null)} name={name} date={past.date} remove={async (id) => { await removePhoto(id); setPast((v) => (v ? { ...v, photos: v.photos.filter((x) => x.id !== id) } : v)); }} />}
      {sheet && (
        <>
          <div className="scrim" onClick={() => void sc.close()} />
          <div className="sheet" role="dialog" aria-label={home ? "가정에 보내기" : "반 피드에 올리기"} style={{ maxHeight: "92%", overflow: "auto" }}>
            {sc.grab}
            <div className="row" style={{ gap: 6, alignItems: "center", flex: "none" }}>
              {stage === "confirm" && <button type="button" aria-label="사진 고르기로 돌아가기" onClick={() => { setSendError(""); setStage("pick"); }} style={{ width: 36, height: 36, flex: "none", display: "grid", placeItems: "center", marginLeft: -8 }}><Back /></button>}
              <div className="f1">
                <p className="hl dp" style={{ fontSize: 19 }}>{home ? "가정에 보내기" : "반 피드에 올리기"}</p>
                <p className="cap num">{stage === "pick" ? "1 / 2 · 사진 고르기" : `2 / 2 · 확인하고 ${home ? "보내기" : "올리기"}`}</p>
              </div>
              <button type="button" aria-label="닫기" onClick={() => void sc.close()} style={{ fontSize: 24, lineHeight: 1, width: 36, flex: "none" }}>×</button>
            </div>

            {stage === "pick" ? (
              <>
                {home
                  ? <p className="ai" style={{ flex: "none" }}><img src="/v2/on.svg" alt="" /><span><b>{AGENT.photo}</b> 이름이 확인된 사진 {sendable.length}장을 모두 골라 두었어요. 뺄 사진만 눌러 주세요.</span></p>
                  : <p className="cap">올릴 사진을 순서대로 골라 주세요. 최대 10장이에요.</p>}
                <div style={{ flex: "none", display: "grid", gridTemplateColumns: "repeat(3,1fr)", gap: 4 }}>
                  {home
                    ? sendable.map((p) => <Thumb key={p.id} p={p} tag={tagOf(p)?.t} on={!off[p.id]} dim={off[p.id]} onClick={() => { setSendError(""); setOff((o) => ({ ...o, [p.id]: !o[p.id] })); }} />)
                    : usable.map((p) => { const i = pick.indexOf(p.id); return <Thumb key={p.id} p={p} tag={tagOf(p)?.t} on={i >= 0} num={i >= 0 ? i + 1 : undefined} dim={i < 0 && pick.length >= 10} onClick={() => setPick((a) => (i >= 0 ? a.filter((x) => x !== p.id) : a.length < 10 ? [...a, p.id] : a))} />; })}
                </div>
                <button type="button" className="b1" style={{ position: "sticky", bottom: 0, flex: "none", ...dimIf(chosen.length > 0) }} disabled={!chosen.length} onClick={() => setStage("confirm")}>
                  {chosen.length ? `다음 · ${chosen.length}장` : home ? "보낼 사진을 골라 주세요" : "올릴 사진을 골라 주세요"}
                </button>
              </>
            ) : (
              <>
                <div style={{ display: "flex", gap: 6, overflowX: "auto", flex: "none" }} aria-label={`고른 사진 ${chosen.length}장`}>
                  {chosen.map((p) => <div key={p.id} style={{ width: 64, flex: "none" }}><Thumb p={p} /></div>)}
                </div>
                <div style={{ display: "grid", gap: 6, flex: "none" }}>
                  <p style={{ fontSize: 15, fontWeight: 700 }}>누가 볼 수 있나요?</p>
                  <div className="row" style={{ gap: 10, alignItems: "flex-start", borderRadius: 12, padding: 12, background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }}>
                    <span aria-hidden style={{ flex: "none", width: 18, height: 18, marginTop: 2, borderRadius: "50%", border: "5px solid var(--blue)", background: "var(--card)", boxSizing: "border-box" }} />
                    <div className="f1" style={{ minWidth: 0 }}>
                      <p className="num" style={{ fontWeight: 700 }}>{home ? (wide ? `반 모든 가정 ${homes}곳` : `사진 속 아이 ${homes}가정만`) : "반 보호자 모두"}</p>
                      <p className="cap">{home ? (homeNames.length ? `${names3(homeNames)} 가정 앨범에 보여요.` : "보낼 사진이 없어요. 사진을 다시 골라 주세요.") : "반 피드에 글과 함께 올라가요."}</p>
                    </div>
                  </div>
                </div>
                {home ? (
                  review.length > 0 && <p className="cap">확인할 얼굴이 남은 사진은 보내지 않아요.</p>
                ) : (
                  <>
                    <label className="cap" htmlFor="feed-body" style={{ fontWeight: 700, color: "var(--ink)" }}>글</label>
                    <textarea id="feed-body" className="srch" style={{ flex: "none", minHeight: 96, padding: 12, resize: "vertical", color: "var(--ink)", fontSize: 15 }} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} placeholder="오늘 있었던 일을 적어 주세요" />
                    {dayLine && text === dayLine && <p className="cap">알림장 '오늘 하루'에서 가져왔어요.</p>}
                  </>
                )}
                {home
                  ? <button type="button" className="b1" style={{ flex: "none", ...dimIf(!!sendIds.length && !publish.isPending) }} disabled={!sendIds.length || publish.isPending} onClick={doSend}>{publish.isPending ? "보내는 중" : `${sendIds.length}장 · ${homes}가정에 보내기`}</button>
                  : <button type="button" className="b1" style={{ flex: "none", ...dimIf(!!chosen.length && !!text.trim() && !post.isPending) }} disabled={!chosen.length || !text.trim() || post.isPending} onClick={doPost}>{post.isPending ? "올리는 중" : !text.trim() ? "글을 적어 주세요" : `${chosen.length}장 올리기`}</button>}
                {sendError && <Fail>{sendError}</Fail>}
                {home && sendError && blocked.length > 0 && <Link to={`/teacher/photos/faces${isToday ? "" : `?date=${sel}`}`} className="btn" style={{ flex: "none", height: 48 }}>사진 속 아이 확인하기</Link>}
              </>
            )}
          </div>
        </>
      )}
    </>
  );
}
