import { useSheetDrag } from "./useSheetDrag";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { AGENT } from "@/domain/agentNames";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router";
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
import { Fail, LoadFail } from "./OnState";
import { useToast } from "@/components/Toast";

/**
 * 사진(v2, 12/22 이름 바꿈 · 지난 6일 앨범 추가) · 12/21 성주: 올린 사진은 알림장·가정에 보내기·반 피드에 쓰인다. 한 화면에서 헷갈리지 않게, 페이지 이동은 줄인다.
 * 12/22 성주 승인 순서: 1 사진 올리기(기록 시트) → 2 사진 속 아이 확인(FacesV2) → 3 보낼 곳 선택(이 화면)
 *   → 4 보낼 곳에 맞는 사진 고르기 → 5 공개 대상·글 확인 후 올리기(4·5는 같은 시트 안에서 넘김).
 * 위에서부터(12/29): 오늘 사진(지금 할 일 → 순서 → 사진) → 지난 사진(날짜별 묶음, 보냄 상태, 남은 할 일 하나).
 * API: GET/POST classrooms/{id}/class-photos(PhotoDay), POST .../class-photos/publish {photo_ids ≤20}(사진에 붙은 아이 가정만),
 *      POST classrooms/{id}/posts(글+파일). 서버에 사진 시각·비슷한 사진 묶음이 없어 시간별 묶음은 넣지 않았다.
 */
export type P = { id: string; status: string; file_url: string; faces?: (ViewFace & { det?: number; decided_by?: string | null; decided_at?: string | null })[] };
/** 얼굴을 못 찾은 사진에 선생님이 고른 아이(서버가 얼굴 자리 없이 넣는다: 상자 0) */
const pickedTag = (f: NonNullable<P["faces"]>[number]) => f.det === 0 && f.box.every((v) => v === 0);

/** 아무도 정하지 않은 얼굴이 있는 사진. 보내면 서버가 반 모든 집으로 넓힌다 */
export const unsettled = (p: P) => (p.faces ?? []).some((f) => !f.child_id && !f.decided_by && !f.decided_at);
/** 이 사진들을 받는 아이. 12/24 지혜: 얼굴을 모두 알아봤으면 나온 아이 집에만, 하나라도 못 알아봤으면 반 모든 집에(서버 audience와 같은 규칙) */
export const reachOf = (photos: P[], groups: PhotoDay["children"], kids: { id: string }[]) =>
  new Set([...groups.filter((g) => photos.some((p) => g.photo_ids.includes(p.id))).map((g) => g.child_id), ...(photos.some(unsettled) ? kids.map((k) => k.id) : [])]);
/** 그날 사진의 장수와 보냄 상태(12/29 성주: 둘을 나눠 보인다). 장수는 날짜 아래, 상태는 오른쪽 칩에 '가정에 보냄'이나 '발송 안 함'으로만.
    left = 보낼 수 있거나 얼굴 확인이 남은 사진. 남은 날만 파랑 */
export function dayState({ total, processing, left, sent }: { total: number; processing: boolean; left: number; sent: number }): { count: string; t: string; todo: boolean } {
  const count = sent && sent < total ? `총 ${total}장 중 ${sent}장 보냄` : `총 ${total}장`;
  if (processing) return { count, t: "정리 중", todo: false };
  if (left || !sent) return { count, t: sent ? `발송 안 함 ${left}장` : "발송 안 함", todo: left > 0 };
  return { count, t: "가정에 보냄", todo: false };
}
const before = (today: string, n: number) => new Date(Date.parse(`${today}T00:00:00Z`) - n * 86400_000).toISOString().slice(0, 10);
const FEED_FIRST = 6, FEED_MORE = 7, FEED_MAX = 27, STRIP = 6;
/** num: 반 피드처럼 고른 순서가 중요한 곳에서 체크 대신 번호를 보인다 */
/* row: 줄 맞춤 앨범(사진마다 원래 비율 그대로, 줄 높이만 맞춘다). 아니면 정사각 칸 안에 전체가 보이게 */
/* 12/23 이름표 톤: name 이름(흰 바탕) · q 선생님이 할 일(파랑 채움) · ask 물어볼 것(파랑 테두리) · mute 흐림·정리 중(어두운 반투명) */
type Tone = "name" | "q" | "ask" | "mute";
export function Thumb({ p, tag, q, on, num, dim, onClick, row, more }: { more?: number; p: P; tag?: string; q?: Tone | boolean; on?: boolean; num?: number; dim?: boolean; onClick?: () => void; row?: boolean }) {
  const url = usePhotoUrl(p.file_url);
  const [ratio, setRatio] = useState(4 / 3);
  const rowStyle = row ? { flex: `${ratio} 1 ${Math.round(ratio * 112)}px`, minWidth: 0, maxWidth: Math.round(ratio * 150) } : {};
  const body = (
    <>
      {url.data ? <img src={url.data} alt="" onLoad={(e) => { const i = e.currentTarget; if (i.naturalHeight) setRatio(i.naturalWidth / i.naturalHeight); }} style={{ width: "100%", aspectRatio: row ? String(ratio) : "4 / 3", objectFit: row ? "cover" : "contain", borderRadius: 10, display: "block", opacity: dim ? 0.35 : 1 }} /> : <span style={{ display: "block", aspectRatio: row ? String(ratio) : "4 / 3", borderRadius: 10, background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }} />}
      {tag && <span className={`ptag ${q === true ? "q" : q || "name"}`}>{tag}</span>}
      {!!more && <span className="num" style={{ position: "absolute", inset: 0, borderRadius: 10, display: "grid", placeItems: "center", background: "rgba(0,0,0,.5)", color: "#fff", fontSize: 18, fontWeight: 700 }}><span className="sr-only">사진 </span>+{more}<span className="sr-only">장 더 보기</span></span>}
      {on !== undefined && <span style={{ position: "absolute", top: 5, right: 5, width: 22, height: 22, borderRadius: "50%", display: "grid", placeItems: "center", color: "#fff", background: on ? "var(--blue-fill)" : "rgba(0,0,0,.25)", border: on ? 0 : "1.5px solid #fff", fontSize: 12, fontWeight: 700 }}>{on && (num ? <span className="num">{num}</span> : <Check />)}</span>}
    </>
  );
  return onClick ? <button type="button" onClick={onClick} style={{ position: "relative", display: "block", ...rowStyle }} aria-pressed={on}>{body}</button> : <div style={{ position: "relative", ...rowStyle }}>{body}</div>;
}

export const chunk = <T,>(a: T[], n: number) => Array.from({ length: Math.ceil(a.length / n) }, (_, i) => a.slice(i * n, i * n + n));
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

/** 하루치 사진 묶음. 오늘은 할 일 순서까지, 지난 날은 사진과 보냄 상태·남은 할 일 하나만 */
function Day({ cls, today, sel, focus, stepFocus, fromNotes }: { cls: string; today: string; sel: string; focus?: boolean; stepFocus?: boolean; fromNotes?: boolean }) {
  const isToday = sel === today;
  const selLabel = isToday ? "오늘" : dayLong(sel).replace(/ [월화수목금토일]요일$/, "");
  const { day, publish, noChildren, remove, assign, tagChildren } = useClassPhotos(cls, sel);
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
  const notes = useTodayNotes(false); /* 반 피드 올리기는 꺼져 있어 알림장을 새로 읽을 필요가 없다 */
  const post = useCreatePost({ kind: "class", id: cls });
  /* 12/22 올리기는 기록 시트의 사진 고르기(번호 격자)와 같은 흐름 하나로 */
  const [pickOpen, setPickOpen] = useState(false);
  /* 흐린 사진 중 선생님이 다시 넣은 것. 얼굴 확인을 하고 돌아와도 남게 이 창에만 적어 둔다 */
  const backKey = `yc:blurry-back:${cls}:${sel}`;
  const [back, setBack] = useState<string[]>(() => { try { return JSON.parse(sessionStorage.getItem(backKey) ?? "[]") as string[]; } catch { return []; } });
  const putBack = (ids: string[]) => { setBack(ids); try { sessionStorage.setItem(backKey, JSON.stringify(ids)); } catch { /* 저장이 막힌 창에서는 이 화면에 있는 동안만 */ } };
  const [showBlurry, setShowBlurry] = useState(false);
  const [sheet, setSheet] = useState<"home" | "feed" | null>(null);
  /* 시트 안 단계: 4 사진 고르기 → 5 확인하고 올리기 */
  const [stage, setStage] = useState<"pick" | "confirm">("pick");
  const [off, setOff] = useState<Record<string, boolean>>({});
  const [pick, setPick] = useState<string[]>([]);
  const [text, setText] = useState("");
  const toast = useToast(); /* 12/29 성주: 보냈다는 알림은 잠깐 떴다가 사라진다 */
  const [sendError, setSendError] = useState("");
  const [view, setView] = useState<number | null>(null);
  const nav = useNavigate();
  const loc = useLocation();
  const fromHere = `${loc.pathname}${loc.search}`;
  const fromFeed = false; /* 12/23 반 피드 올리기를 숨겨서 ?feed=1로 시트를 열지 않는다 */
  const [findKid, setFindKid] = useState(false); /* 지난 날: 아이를 못 찾은 사진 펼치기 */
  const destinationStep = !!stepFocus;
  const destinationRef = useRef<HTMLElement>(null);
  const boxRef = useRef<HTMLElement>(null);
  const d = day.data;
  /* 알림이나 얼굴 확인에서 온 날짜로 내려 준다 */
  const loaded = !!d;
  const moved = useRef(false);
  useEffect(() => {
    if (moved.current || !loaded || !(focus || stepFocus)) return;
    moved.current = true;
    (isToday ? destinationRef : boxRef).current?.scrollIntoView({ block: "start" });
  }, [loaded, focus, stepFocus, isToday]);

  const items = (d?.items ?? []) as P[];
  const allBlurry = d?.blurry ?? [];
  const blurry = allBlurry.filter((id) => !back.includes(id));
  /* 확인할 얼굴 = 애매한 얼굴 + 보내기에서 서버가 막은 얼굴(자동으로 붙은 이름도 담임이 정해야 하는 때) */
  const ambiguous = (d?.review ?? []).filter((r) => r.decision === "ambiguous" && !blurry.includes(r.photo_id)) as { id: string; photo_id: string }[];
  const [blockedAt, setBlockedAt] = useState(0); /* 막힌 얼굴을 새로 적으면 다시 읽는다 */
  const blocked = useMemo(() => blockedFaces(cls, sel), [cls, sel, blockedAt]); // eslint-disable-line react-hooks/exhaustive-deps
  const review = [...ambiguous, ...blocked.filter((b) => !ambiguous.some((r) => r.id === b.face_id) && items.some((p) => p.id === b.photo_id && ["ready", "blurry"].includes(p.status) && (p.faces ?? []).some((f) => f.id === b.face_id)))
    .map((b) => ({ id: b.face_id, photo_id: b.photo_id }))];
  const groups = d?.children ?? [];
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
  const unknownLeft = (p: P) => (p.faces ?? []).filter((f) => !pickedTag(f) && !f.decided_by && !f.decided_at);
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
  const undecided = faceless.filter((p) => p.status !== "published" && answer(p) === undefined);
  /* 보낼 수 있는 사진을 다 보낸 날: 0장짜리 단추 대신 끝난 단계로 보여 준다. 아이가 있는지 답하지 않은 사진이 있으면 아직 끝이 아니다 */
  const allSent = currentStep === 3 && sent > 0 && !sendable.length && !failed.length && !undecided.length;
  const empties = faceless.filter((p) => p.status !== "published" && answer(p) === "empty");
  const sending = sendable.filter((p) => !off[p.id]);
  const sendIds = sending.map((p) => p.id);
  const reach = reachOf(sending, groups, kids.data ?? []);
  const homes = reach.size;
  const homeNames = [...reach].map(name).filter(Boolean);
  const openSheet = (s: "home" | "feed") => { setOff({}); setSendError(""); setStage("pick"); setSheet(s); };
  const closeSheet = () => (fromFeed && sheet === "feed" ? nav("/teacher/feed") : setSheet(null));
  useEffect(() => { if (fromFeed && day.data?.items.length) { setStage("pick"); setSheet((v) => v ?? "feed"); } }, [fromFeed, day.data?.items.length]);
  const dayLine = date === today ? notes.data?.flatMap((n) => n.content.items).find((x) => x.key === "day")?.value ?? "" : "";
  useEffect(() => { if (sheet === "feed") setText((t) => t || dayLine); }, [sheet, dayLine]);
  const chosen = sheet === "home" ? sendable.filter((p) => !off[p.id]) : pick.map((id) => usable.find((p) => p.id === id)).filter((p): p is P => !!p);

  /* 잘못 올린 사진 지우기(DELETE /class-photos/{id}) */
  const removePhoto = async (id: string) => { await remove.mutateAsync(id); };
  const lock = useRef(false); /* 두 번 눌려도 한 번만 보낸다 */
  const once = (run: () => Promise<void>) => { if (lock.current) return; lock.current = true; void run().finally(() => { lock.current = false; }); };
  const doSend = async () => {
    const sentIds: string[] = [];
    setSendError("");
    try {
      for (const ids of chunk(sendIds, 20)) {
        await publish.mutateAsync(ids);
        sentIds.push(...ids);
      }
      sc.leave(); setOff({}); toast({ kind: "ok", title: `${sendIds.length}장을 ${homes}가정 앨범에 보냈어요` });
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
        const url = await fetchBlobUrl(p.file_url);
        const blob = await (await fetch(url)).blob();
        URL.revokeObjectURL(url);
        return new File([blob], `photo-${i + 1}.jpg`, { type: blob.type || "image/jpeg" });
      }));
      await post.mutateAsync({ body: text.trim(), files, tags: postIds.map((id) => groups.filter((g) => g.photo_ids.includes(id)).map((g) => g.child_id)) });
      setSheet(null); setPick([]);
      if (fromFeed) nav("/teacher/feed"); else toast({ kind: "ok", title: `반 피드에 사진 ${files.length}장을 올렸어요` });
    } catch {
      setSendError("반 피드에 올리지 못했어요. 다시 눌러 주세요.");
    }
  };

  /* 맨 위: 사진 AI가 실제로 한 일(0인 항목은 빼고) + 지금 할 일 하나 */
  const aiDid = processing ? [] : [groups.length ? `아이별로 나눔 ${groups.length}명` : ""].filter(Boolean); /* 확인할 얼굴 수는 확인하기 단계에만 */
  const aiLine = !items.length ? "아직 살펴본 사진이 없어요." : processing ? `사진 ${items.length}장을 살펴보고 있어요.` : `오늘 사진 ${items.length}장을 살펴봤어요.`;
  const todo = allSent ? "보낼 사진을 모두 보냈어요" : currentStep === 1 ? "사진을 올려 주세요" : processing ? "사진 정리가 끝나면 얼굴을 확인해 주세요" : review.length ? "사진 속 아이 이름을 확인해 주세요" : failed.length ? `정리하지 못한 사진 ${failed.length}장을 다시 올려 주세요` : sendable.length ? "가정에 보낼 사진을 골라 주세요" : faceless.some((p) => answer(p) === undefined) ? "아이가 있는 사진인지 알려 주세요" : "보낼 수 있는 사진이 없어요";
  const home = sheet === "home";
  /* v2.css에 버튼 disabled 모양이 없어 흐리게만 */
  const dimIf = (ok: boolean) => (ok ? undefined : { opacity: 0.45 });

  const status = dayState({ total: items.length, processing, left: new Set([...sendable.map((p) => p.id), ...review.map((r) => r.photo_id)]).size, sent });
  const facelessBox = faceless.length > 0 && (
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
  );
  const clear = items.filter((p) => !blurry.includes(p.id)); /* 뺀 흐린 사진은 아래 한 줄에서만 */
  const strip = isToday || clear.length <= STRIP ? clear : clear.slice(0, STRIP);
  const faceReturn = fromNotes ? "photos:notes" : "upload";
  const faceLink = `/teacher/photos/faces?return=${encodeURIComponent(faceReturn)}${isToday ? "" : `&date=${sel}`}${back.length ? "&blurry=1" : ""}`;

  useSheetBack(!!sheet, closeSheet);
  const sc = useSheetDrag(closeSheet, sheet === "feed" && !!text.trim());
  useSheetBack(!!tagging, () => setTagging(null));
  const tagSc = useSheetDrag(() => setTagging(null));
  return (
    <section ref={boxRef} aria-label={`${selLabel} 사진`} className={isToday ? undefined : "card"} style={{ display: "grid", gridTemplateColumns: "minmax(0,1fr)", gap: isToday ? 12 : 10, scrollMarginTop: 12 }}>
      <div className="sh" style={isToday ? { marginBottom: -4 } : undefined}>
        <div className="f1" style={{ minWidth: 0 }}>
          <h2>{isToday ? "오늘 사진" : dayLong(sel)}</h2>
          {items.length > 0 && <p className="cap num" style={{ marginTop: 2, fontSize: 13 }}>{status.count}</p>}
        </div>
        {items.length > 0 && <span className={`chip num${status.todo ? " blue" : ""}`} style={{ flex: "none" }}>{status.t}</span>}
        {(isToday ? items.length > 0 : failed.length > 0) && <button type="button" className="btn gray sm" style={{ flex: "none" }} onClick={() => setPickOpen(true)}>+ 올리기</button>}
      </div>
      {isToday && <>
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

        {!allSent && <section ref={destinationRef} className="card tight" aria-label="사진 올리는 순서" style={{ gap: 0, paddingTop: 2, paddingBottom: 2, scrollMarginTop: 12, boxShadow: destinationStep && currentStep === 3 ? "inset 0 0 0 2px var(--blue)" : undefined }}>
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
                  <Link to={faceLink} state={{ from: fromHere, photoFaceEntry: "push" }} className="btn pri sm" style={{ flex: "none" }}>얼굴 확인</Link>
                </div>
              )}
              {facelessBox}
            </div>
          )}
          <div style={{ height: 1, background: "var(--sep)" }} />
          <Step n={2} title="가정에 보낼 사진 고르기" state={currentStep === 3 ? "now" : "wait"} note={currentStep < 3 ? "이름 확인을 마치면 사진을 고를 수 있어요" : "사진과 받는 가정을 확인한 뒤 보내요"} />
          {currentStep === 3 && (
            <button type="button" disabled={!sendable.length} onClick={() => openSheet("home")} className="btn pri" style={{ width: "100%", minHeight: 52, marginBottom: 12 }}>
              가정에 보낼 사진 고르기 · {sendable.length}장
            </button>
          )}
        </section>}
      </>}
      {items.length > 0 ? <div className="jrow">
        {strip.map((p, i) => { const t = tagOf(p); return <Thumb key={p.id} p={p} row tag={t?.t} q={t?.q} more={i === STRIP - 1 && strip.length < clear.length ? clear.length - STRIP : 0} onClick={() => setView(items.indexOf(p))} />; })}
        <i aria-hidden className="jfill" />
      </div> : day.isError ? <LoadFail title={`${selLabel} 사진을 불러오지 못했어요`} onRetry={() => void day.refetch()} /> : !day.isLoading && !isToday ? <p className="cap">이 날 올린 사진이 없어요.</p> : null}
      {allBlurry.length > 0 && (
        <div className="row" style={{ gap: 8, alignItems: "center" }}>
          <p className="cap num f1">{blurry.length ? <><b>{AGENT.photo}</b> 흐린 사진 {blurry.length}장은 보낼 사진에서 뺐어요.</> : `흐린 사진 ${allBlurry.length}장도 보낼 사진에 넣었어요.`}</p>
          <button type="button" className="btn gray sm" style={{ flex: "none" }} aria-expanded={showBlurry} onClick={() => setShowBlurry((v) => !v)}>{showBlurry ? "접기" : "보기"}</button>
        </div>
      )}
      {showBlurry && allBlurry.length > 0 && (
        <div className="fgrid" aria-label="흐린 사진">
          {items.filter((p) => allBlurry.includes(p.id)).map((p) => { const out = blurry.includes(p.id); return (
            <div key={p.id} style={{ display: "grid", gap: 6 }}>
              <Thumb p={p} dim={out} onClick={() => setView(items.indexOf(p))} />
              <button type="button" className="btn sm" style={{ padding: 0 }} onClick={() => putBack(out ? [...back, p.id] : back.filter((id) => id !== p.id))}>{out ? "보낼 사진에 넣기" : "다시 빼기"}</button>
            </div>
          ); })}
        </div>
      )}
      {!isToday && failed.length > 0 && <p className="cap">정리하지 못한 사진 {failed.length}장을 다시 올려 주세요. 이미 다시 올렸다면 그대로 두면 돼요.</p>}
      {!isToday && !processing && (review.length > 0
        ? <Link to={faceLink} state={{ from: fromHere, photoFaceEntry: "push" }} className="btn" style={{ width: "100%" }}>얼굴 확인 · {review.length}개</Link>
        : sendable.length > 0 && <button type="button" className="btn" style={{ width: "100%" }} onClick={() => openSheet("home")}>가정에 보낼 사진 고르기 · {sendable.length}장</button>)}
      {!isToday && undecided.length > 0 && !findKid && <button type="button" className="cap" style={{ justifySelf: "start", minHeight: 32, color: "var(--blue-ink)", fontWeight: 700 }} onClick={() => setFindKid(true)}>아이를 찾지 못한 사진 {undecided.length}장 확인하기</button>}
      {isToday && allSent && empties.length > 0 && !findKid && <button type="button" className="cap" style={{ justifySelf: "start", minHeight: 32, color: "var(--blue-ink)", fontWeight: 700 }} onClick={() => setFindKid(true)}>아이 없는 사진 {empties.length}장 다시 보기</button>}
      {(isToday ? allSent && empties.length > 0 : true) && findKid && facelessBox}

      {view !== null && <PhotoViewer photos={items} start={view} onClose={() => setView(null)} name={name} date={date === today ? undefined : date} remove={removePhoto} returnTo={fromNotes ? "photos:notes" : undefined} />}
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
                  {chosen.map((p) => <div key={p.id} style={{ width: home ? 112 : 64, flex: "none" }}><Thumb p={p} />{home && <p className="cap" style={{ marginTop: 4 }}>{unsettled(p) ? "반 모든 가정" : "사진 속 아이 가정만"}{!unsettled(p) && <><br />{names3(whoIn(p.id))}</>}</p>}</div>)}
                </div>
                <div style={{ display: "grid", gap: 6, flex: "none" }}>
                  <p style={{ fontSize: 15, fontWeight: 700 }}>누가 볼 수 있나요?</p>
                  <div className="row" style={{ gap: 10, alignItems: "flex-start", borderRadius: 12, padding: 12, background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }}>
                    <span aria-hidden style={{ flex: "none", width: 18, height: 18, marginTop: 2, borderRadius: "50%", border: "5px solid var(--blue)", background: "var(--card)", boxSizing: "border-box" }} />
                    <div className="f1" style={{ minWidth: 0 }}>
                      <p className="num" style={{ fontWeight: 700 }}>{home ? `받는 가정 합계 ${homes}곳` : "반 보호자 모두"}</p>
                      <p className="cap">{home ? (homeNames.length ? `${names3(homeNames)} 가정 앨범에 사진별로 나누어 보여요.` : "보낼 사진이 없어요. 사진을 다시 골라 주세요.") : "반 피드에 글과 함께 올라가요."}</p>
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
                <div className="row" style={{ gap: 8, flex: "none" }}>
                <button type="button" className="btn gray" style={{ height: 52, flex: 1 }} disabled={publish.isPending || post.isPending} onClick={() => void sc.close()}>취소하기</button>
                {home
                  ? <button type="button" className="b1" style={{ flex: 2, ...dimIf(!!sendIds.length && !publish.isPending) }} disabled={!sendIds.length || publish.isPending} onClick={() => once(doSend)}>{publish.isPending ? "보내는 중" : `${sendIds.length}장 · ${homes}가정에 보내기`}</button>
                  : <button type="button" className="b1" style={{ flex: 2, ...dimIf(!!chosen.length && !!text.trim() && !post.isPending) }} disabled={!chosen.length || !text.trim() || post.isPending} onClick={() => once(doPost)}>{post.isPending ? "올리는 중" : !text.trim() ? "글을 적어 주세요" : `${chosen.length}장 올리기`}</button>}
                </div>
                {sendError && <Fail>{sendError}</Fail>}
                {home && sendError && blocked.length > 0 && <Link to={`/teacher/photos/faces${fromNotes || !isToday ? `?${new URLSearchParams({ ...(fromNotes ? { return: "photos:notes" } : {}), ...(isToday ? {} : { date: sel }) }).toString()}` : ""}`} replace state={{ from: fromHere, photoFaceEntry: "replace" }} className="btn" style={{ flex: "none", height: 48 }}>사진 속 아이 확인하기</Link>}
              </>
            )}
          </div>
        </>
      )}
    </section>
  );
}

/** 12/29 성주: 날짜를 고르는 칩 대신 오늘 사진이 먼저, 그 아래에 지난 사진이 날짜별로 이어진다. 날짜마다 가정에 보냈는지 보인다.
    날짜 목록을 주는 API가 없어 하루씩 읽고, 사진이 있는 날만 보인다. 처음은 지난 6일, 더 보기로 한 주씩 */
export default function PhotosV2() {
  const cls = useClassId();
  const { today } = thisWeek();
  const [sp] = useSearchParams();
  /* 알림장에서 왔으면 쓰던 알림장으로 돌아간다(고른 활동은 알림장이 되살린다) */
  const [fromNotes] = useState(() => sp.get("return") === "notes");
  const backTo = fromNotes ? { to: "/teacher/notes", label: "오늘 알림장" } : { to: "/teacher/all", label: "전체" };
  const sel = photoDate(sp.get("date"), today);
  const step = sp.get("step") === "destination";
  const [span, setSpan] = useState(FEED_FIRST);
  const recent = Array.from({ length: span }, (_, i) => before(today, i + 1));
  const days = sel === today || recent.includes(sel) ? recent : [...recent, sel]; /* 알림에서 더 오래된 날로 온 때 */
  const qs = useQueries({ queries: days.map((d) => ({ queryKey: ["class-photos", cls, d], enabled: !!cls, retry: false, staleTime: 30_000, queryFn: () => api<PhotoDay>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${d}`) })) });
  const shown = days.filter((d, i) => d === sel || !!qs[i].data?.items.length);
  const broken = qs.filter((q) => q.isError);
  const loading = qs.some((q) => q.isLoading);
  return (
    <>
      <header className="hd"><div className="f1"><Link to={backTo.to} className="back"><Back />{backTo.label}</Link><h1>사진</h1></div></header>
      <main className="main">
        <Day key={`${cls}:${today}`} cls={cls} today={today} sel={today} stepFocus={step && sel === today} fromNotes={fromNotes} />
        <section aria-label="지난 사진" style={{ display: "grid", gridTemplateColumns: "minmax(0,1fr)", gap: 12, marginTop: 8 }}>
          <div className="sh" style={{ marginBottom: -4 }}><h2>지난 사진</h2></div>
          {shown.map((d) => <Day key={`${cls}:${d}`} cls={cls} today={today} sel={d} focus={d === sel && !loading} fromNotes={fromNotes} />)}
          {broken.length > 0 && <LoadFail title="지난 사진을 모두 불러오지 못했어요" onRetry={() => broken.forEach((q) => void q.refetch())} />}
          {!shown.length && !loading && !broken.length && <p className="cap">지난 {span}일 동안 올린 사진이 없어요.</p>}
          {span < FEED_MAX && <button type="button" className="btn gray" disabled={loading} onClick={() => setSpan((n) => Math.min(FEED_MAX, n + FEED_MORE))}>{loading ? "불러오는 중" : "지난 사진 더 보기"}</button>}
        </section>
      </main>
    </>
  );
}
