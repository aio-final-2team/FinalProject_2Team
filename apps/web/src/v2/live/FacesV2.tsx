import { AGENT } from "@/domain/agentNames";
import { useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import type { AssignmentResult, RemainingCopies, RemainingPost } from "@/api/classPhotos";
import { useClassroomConsents } from "@/api/consents";
import { blockedFaces, settleBlocked } from "./blockedFaces";
import { usePhotoUrl } from "@/api/feed";
import { Back, Check } from "./Icons";
import { OnState, LoadFail, Fail } from "./OnState";
import { AiLine, Face, KidGrid, thisWeek, useClassId, useKids } from "./media";
import { photoDate } from "@/features/notes/photos/photoDate";
import PhotoViewer, { type ViewFace } from "./PhotoViewer";
import { mdText } from "./when";

/**
 * 얼굴 확인(v2). 구글 포토 "이 사람이 누구인가요?"처럼 한 장씩 넘긴다. 서버와 같게: 사진 AI가 자신 있는 얼굴은 이미 붙였고,
 * 여기에는 애매한 얼굴(ambiguous)만 온다. 후보 중에서 고르거나, 다른 아이·우리 반 아이 아님(child_id null)을 고른다.
 * 데이터: 반 사진 하루치(GET /classrooms/{id}/class-photos?taken_on) review 목록, 지정은 PATCH /class-photos/{photo}/faces/{face}.
 */
type Review = { id: string; photo_id: string; decision: string; current_child_id?: string | null; box?: number[]; candidates: { child_id: string; percent?: number }[] };

/** 확인할 얼굴을 크게(box = 원본 픽셀 x1,y1,x2,y2, PhotoViewer와 같은 규칙). 얼굴 둘레를 정사각으로 잘라 키우고, 누르면 사진 전체(PhotoViewer).
    12/24 QA: 반 전체 사진에서 얼굴 표시가 손톱만 해서 누구인지 볼 수 없었다 */
function FacePhoto({ src, box, onOpen }: { src?: string; box?: number[]; onOpen: () => void }) {
  const [size, setSize] = useState<[number, number] | null>(null);
  if (!src) return <span className="pic" />;
  if (!size || box?.length !== 4) return <img src={src} alt="확인할 사진" onLoad={(e) => setSize([e.currentTarget.naturalWidth, e.currentTarget.naturalHeight])} style={{ display: "block", maxWidth: "100%", maxHeight: 300, margin: "0 auto", borderRadius: 14 }} />;
  const [w, h] = size;
  const [x1, y1, x2, y2] = box;
  const side = Math.min(Math.max(x2 - x1, y2 - y1) * 2.2, w, h);
  const cx = Math.min(Math.max((x1 + x2 - side) / 2, 0), w - side);
  const cy = Math.min(Math.max((y1 + y2 - side) / 2, 0), h - side);
  const pct = (v: number) => `${(v / side) * 100}%`;
  return (
    <button type="button" onClick={onOpen} style={{ display: "block", width: "min(100%, 280px)", margin: "0 auto" }}>
      <span style={{ position: "relative", display: "block", aspectRatio: "1", overflow: "hidden", borderRadius: 14 }}>
        <img src={src} alt="확인할 얼굴" style={{ position: "absolute", maxWidth: "none", height: "auto", width: pct(w), left: pct(-cx), top: pct(-cy) }} />
        <span aria-hidden style={{ position: "absolute", left: pct(x1 - cx), top: pct(y1 - cy), width: pct(x2 - x1), height: pct(y2 - y1), borderRadius: 8, border: "3px solid var(--blue)" }} />
      </span>
      <span className="cap" style={{ display: "block", marginTop: 6, textAlign: "center" }}>눌러서 사진 전체 보기</span>
    </button>
  );
}
type Day = { items: { id: string; file_url: string; status?: string; sent_in_note?: boolean; faces?: (ViewFace & { candidates?: Review["candidates"] })[] }[]; review: Review[] };

/** 대기열 진행 숫자와 완료 상태. 저장 뒤 서버 목록이 줄어도 진행 막대가 0으로 떨어지거나 완료가 빈 화면으로 뒤집히지 않게 한다 */
export function queueProgress(leftCount: number, doneCount: number) {
  const total = leftCount + doneCount;
  return { total, doneCount, completed: leftCount === 0 && doneCount > 0 };
}

/** PUSH로 한 칸 쌓아 들어왔을 때만 돌아간다. REPLACE나 예전 state는 목적지를 replace해 앞 화면을 건너뛰지 않는다. */
export function canPopToBack(state: unknown, backTo: string, historyIdx?: number): boolean {
  const from =
    typeof state === "object" && state !== null && "from" in state && typeof (state as { from?: unknown }).from === "string"
      ? (state as { from: string }).from
      : "";
  if (!from || (state as { photoFaceEntry?: unknown }).photoFaceEntry !== "push") return false;
  if (historyIdx !== undefined && historyIdx <= 0) return false;
  if (from === backTo) return true;
  const fromUrl = new URL(from, "http://local");
  const backUrl = new URL(backTo, "http://local");
  if (fromUrl.pathname !== backUrl.pathname) return false;
  if (fromUrl.pathname === "/teacher/photos") {
    return (fromUrl.searchParams.get("return") ?? "") === (backUrl.searchParams.get("return") ?? "");
  }
  return false;
}

/** 얼굴 변경을 마친 뒤 사실대로 안내할 문구와 소식·성장 영상 잔류 목록을 정리한다 */
export function completionSummary({
  photoPublished,
  photoSentInNote = false,
  result,
  copies,
}: {
  photoPublished: boolean;
  photoSentInNote?: boolean;
  result?: AssignmentResult | null;
  copies?: RemainingCopies | null;
}) {
  const rem = copies ?? result?.remaining_copies;
  const orgPosts: RemainingPost[] = rem?.org_posts ?? [];
  const deletableOrgPosts = orgPosts.filter((p) => p.can_delete);
  const otherOrgPosts = orgPosts.filter((p) => !p.can_delete);
  const classPostCount = rem?.class_post_count ?? 0;
  const growthVideoCount = rem?.growth_video_count ?? 0;
  const hasRemainingCopies = orgPosts.length > 0 || classPostCount > 0 || growthVideoCount > 0;
  const isPublished = photoPublished || result?.sent_audience_count != null;
  const sentInNote = Boolean(result?.sent_in_note || photoSentInNote);
  const unsettled = Boolean(result?.has_unsettled_faces);
  const count = result?.sent_audience_count;

  let sub = "";
  if (isPublished || sentInNote) {
    if (result?.sent_audience_count === undefined && result?.has_unsettled_faces === undefined && result?.sent_in_note === undefined) {
      sub = "아이 이름을 바꿨어요. 받는 가정과 보낸 알림장 반영 여부는 다시 확인해 주세요.";
    } else if (unsettled) {
      sub = "정하지 않은 '모르는 얼굴'이 남아 있어 처음 보낸 가정과 지금 이름을 붙인 아이 가정에 계속 보일 수 있어요. 그 얼굴까지 정해 주세요.";
    } else if (isPublished) {
      if (count === 0) {
        sub = sentInNote
          ? "반 사진 앨범과 보낸 알림장 대표 사진 모두 보낸 가정에서 보이지 않게 내려갔어요."
          : "반 사진 앨범에서는 보낸 가정에서 보이지 않게 내려갔어요.";
      } else {
        sub = sentInNote
          ? "반 사진 앨범과 보낸 알림장 대표 사진에 바뀐 아이 가정에 맞게 반영했어요."
          : "반 사진 앨범에 바뀐 아이 가정에 맞게 반영했어요.";
      }
      if (!hasRemainingCopies) {
        sub += " 따로 저장하거나 올린 사진은 자동으로 바뀌지 않아요.";
      }
    } else {
      sub = result?.child_id === null
        ? "보낸 알림장 대표 사진에 반영했어요. 다른 아이가 없으면 보낸 가정에서 보이지 않아요."
        : "보낸 알림장 대표 사진에 바뀐 아이 가정에 맞게 반영했어요.";
      if (!hasRemainingCopies) {
        sub += " 따로 저장하거나 올린 사진은 자동으로 바뀌지 않아요.";
      }
    }
  }
  return { sub, orgPosts, deletableOrgPosts, otherOrgPosts, classPostCount, growthVideoCount, hasRemainingCopies };
}

function CopiesNotice({ summary }: { summary: ReturnType<typeof completionSummary> }) {
  const otherCopiesLine = summary.classPostCount > 0 && summary.growthVideoCount > 0
    ? `반 소식 글 ${summary.classPostCount}개와 성장 영상 ${summary.growthVideoCount}개에도 남아 있어요.`
    : summary.classPostCount > 0
      ? `반 소식 글 ${summary.classPostCount}개에도 남아 있어요.`
      : summary.growthVideoCount > 0
        ? `성장 영상 ${summary.growthVideoCount}개에도 남아 있어요.`
        : "";
  if (!summary.hasRemainingCopies) return null;
  return (
                  <section className="card" aria-label="아직 남아 있는 곳" style={{ gap: 10 }}>
                    <AiLine who={AGENT.photo} tone="warn">소식 글과 성장 영상의 사진은 자동으로 바뀌지 않아요.</AiLine>
                    {summary.deletableOrgPosts.length > 0 && (
                      <div style={{ display: "grid", gap: 8 }}>
                        <p className="fn">내가 올린 원 소식 글 {summary.deletableOrgPosts.length}개에 남아 있어요. 글로 가서 지워 주세요.</p>
                        {summary.deletableOrgPosts.map((p) => (
                          <Link key={p.post_id} to={`/teacher/feed?focus=${encodeURIComponent(p.post_id)}`} className="btn gray" style={{ width: "100%" }}>
                            {summary.orgPosts.length > 1 ? `${mdText(p.created_at)} 원 소식 글 보러 가기` : "원 소식 글 보러 가기"}
                          </Link>
                        ))}
                      </div>
                    )}
                    {summary.otherOrgPosts.length > 0 && (
                      <div style={{ display: "grid", gap: 8 }}>
                        <p className="fn">다른 분이 올린 원 소식 글 {summary.otherOrgPosts.length}개에 남아 있어요. 올린 분이나 원장님께 정리를 부탁해 주세요.</p>
                        {summary.otherOrgPosts.map((p) => (
                          <Link key={p.post_id} to={`/teacher/feed?focus=${encodeURIComponent(p.post_id)}`} className="btn gray" style={{ width: "100%" }}>
                            {summary.orgPosts.length > 1 ? `${mdText(p.created_at)} 원 소식 글 보러 가기` : "원 소식 글 보러 가기"}
                          </Link>
                        ))}
                      </div>
                    )}
                    {otherCopiesLine && <p className="fn">{otherCopiesLine}</p>}
                  </section>
  );
}

export default function FacesV2() {
  const cls = useClassId();
  const { today } = thisWeek();
  const loc = useLocation();
  const nav = useNavigate();
  const [params] = useSearchParams();
  const date = photoDate(params.get("date"), today);
  const returnParam = params.get("return") ?? "";
  const fromNotes = returnParam === "notes";
  const fromPhotosNotes = returnParam === "photos:notes";
  const fromChild = returnParam.startsWith("child:") ? returnParam.slice(6) : "";
  const focusPhoto = params.get("photo") ?? "";
  const focusFace = params.get("face") ?? "";
  const q = useQuery({ queryKey: ["v2-photo-day", cls, date], queryFn: () => api<Day>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${date}`), refetchInterval: (query) => query.state.data?.items.some((item) => item.status === "processing") ? 2000 : false });
  const kids = useKids();
  const qc = useQueryClient();
  const [done, setDone] = useState<Record<string, string>>({});
  const [lastResult, setLastResult] = useState<AssignmentResult | null>(null);
  const [resultsByPhoto, setResultsByPhoto] = useState<Record<string, { result: AssignmentResult; published: boolean; sentInNote: boolean }>>({});
  const [wasQueue, setWasQueue] = useState(false);
  const [publishedDone, setPublishedDone] = useState(false);
  const [sentInNoteDone, setSentInNoteDone] = useState(false);
  const dirtyRef = useRef(false);
  useEffect(() => () => {
    if (dirtyRef.current) qc.removeQueries?.({ queryKey: ["v2-photo-day", cls, date], exact: true });
  }, [qc, cls, date]);
  const [other, setOther] = useState(false);
  const [selected, setSelected] = useState<string | "not-class" | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [full, setFull] = useState(false);
  /* 흐려서 뺀 사진의 얼굴은 묻지 않는다. 선생님이 그 사진을 다시 넣었거나 사진에서 직접 눌러 온 때만 */
  const withBlurry = params.get("blurry") === "1";
  const toReview = (p: Day["items"][number], f: NonNullable<Day["items"][number]["faces"]>[number]): Review => {
    const rest = f.candidates ?? [];
    const current = f.child_id ? rest.find((c) => c.child_id === f.child_id) ?? { child_id: f.child_id } : null;
    return {
      id: f.id,
      photo_id: p.id,
      decision: f.decision,
      current_child_id: f.child_id,
      box: f.box,
      candidates: current ? [current, ...rest.filter((c) => c.child_id !== current.child_id)] : rest,
    };
  };
  const ambiguous = (q.data?.review ?? []).filter((r) => r.decision === "ambiguous" && (withBlurry || q.data?.items.find((p) => p.id === r.photo_id)?.status !== "blurry"));
  /* 보내기에서 서버가 막은 얼굴도 여기서 정한다. 이미 붙은 이름은 맨 위 후보로 두고, 맞으면 그대로 확정하면 된다 */
  const blocked = useMemo(() => blockedFaces(cls, date), [cls, date]);
  const queue: Review[] = [...ambiguous, ...blocked.filter((b) => !ambiguous.some((r) => r.id === b.face_id)).flatMap((b) => {
    const p = q.data?.items.find((x) => x.id === b.photo_id && ["ready", "blurry"].includes(x.status ?? "")), f = p?.faces?.find((x) => x.id === b.face_id);
    return p && f ? [toReview(p, f)] : [];
  })];
  /* 사진 보기에서 이미 정해진 얼굴을 눌러 왔을 때: 그 얼굴 하나만 열어 다른 아이나 반 아이 아님으로 바꿀 수 있다 */
  const focusedPhoto = focusPhoto ? q.data?.items.find((x) => x.id === focusPhoto && !["processing", "failed", "removed"].includes(x.status ?? "")) : undefined;
  const focusedFace = focusedPhoto && focusFace ? focusedPhoto.faces?.find((x) => x.id === focusFace) : undefined;
  const focusedErased = Boolean(focusedFace && !focusedFace.child_id && !focusedFace.decided_by && focusedFace.decided_at);
  const focusedInQueue = focusedFace && !focusedErased ? queue.find((r) => r.id === focusedFace.id) : undefined;
  const editOne = Boolean(focusPhoto && focusFace && !focusedInQueue && !wasQueue);
  const list: Review[] = editOne
    ? (focusedPhoto && focusedFace && !focusedErased ? [toReview(focusedPhoto, focusedFace)] : [])
    : focusedInQueue
      ? [focusedInQueue, ...queue.filter((r) => r.id !== focusedInQueue.id)]
      : queue;
  /* 서버는 얼굴 찾기에 동의한 우리 반 아이만 받는다(check_child). 반을 옮긴 아이는 미동의와 구분한다 */
  const consents = useClassroomConsents(list.length ? cls : undefined);
  const inClass = (id: string) => !kids.data || kids.data.some((k) => k.id === id);
  const noConsent = (id: string) => inClass(id) && !!consents.data && !consents.data.some((c) => c.child_id === id && c.complete);
  const left = list.filter((r) => !done[r.id]);
  const progress = queueProgress(left.length, Object.keys(done).length);
  const processing = q.data?.items.some((item) => item.status === "processing") ?? false;
  const cur = left[0];
  const photo = cur && q.data?.items.find((p) => p.id === cur.photo_id);
  const img = usePhotoUrl(photo?.file_url ?? "");
  const kid = (id?: string) => kids.data?.find((k) => k.id === id);
  /* 알림장 활동 단계·아이 상세·알림장에서 연 사진 화면에서 왔으면 그 경로를 그대로 돌려보낸다 */
  const dateQuery = date === today ? "" : `&date=${date}`;
  const back = fromNotes
    ? { to: "/teacher/notes?step=activity", label: "알림장", backText: "알림장으로 돌아가기" }
    : fromChild
      ? { to: `/teacher/child?id=${encodeURIComponent(fromChild)}`, label: "아이", backText: "아이 화면으로 돌아가기" }
      : fromPhotosNotes
        ? { to: `/teacher/photos?return=notes${dateQuery}`, label: "사진", backText: "사진으로 돌아가기" }
        : { to: date === today ? "/teacher/photos" : `/teacher/photos?date=${date}`, label: "사진", backText: "사진으로 돌아가기" };
  const targetPhoto = photo ?? focusedPhoto;
  const photoPublished = targetPhoto?.status === "published";
  const photoSentInNote = Boolean(targetPhoto?.sent_in_note);
  const hasUnsettledOther = (targetPhoto?.faces ?? []).some((f) => f.id !== (cur?.id ?? focusFace) && !f.child_id && !f.decided_by && !f.decided_at);
  const summary = completionSummary({
    photoPublished: photoPublished || publishedDone,
    photoSentInNote: photoSentInNote || sentInNoteDone,
    result: lastResult,
    copies: lastResult?.remaining_copies,
  });
  const onReturnClick = (target: string) => (e: MouseEvent<HTMLAnchorElement>) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
    const historyIdx = typeof window !== "undefined" ? (window.history.state as { idx?: number } | null)?.idx : undefined;
    if (!canPopToBack(loc.state, target, historyIdx)) return;
    e.preventDefault();
    nav(-1);
  };
  const nextTo = `/teacher/photos?step=destination${fromPhotosNotes ? "&return=notes" : ""}${dateQuery}`;
  const assign = async (childId: string | null) => {
    if (!cur || saving) return;
    setSaving(true);
    setSaveError("");
    try {
      const res = await api<AssignmentResult>(`/api/v1/class-photos/${cur.photo_id}/faces/${cur.id}`, { method: "PATCH", body: JSON.stringify({ child_id: childId }) });
      dirtyRef.current = true;
      if (!editOne) setWasQueue(true);
      if (photo?.status === "published" || res?.sent_audience_count != null) setPublishedDone(true);
      if (photo?.sent_in_note || res?.sent_in_note) setSentInNoteDone(true);
      settleBlocked(cls, date, cur.id);
      setLastResult(res);
      setResultsByPhoto((previous) => ({ ...previous, [cur.photo_id]: { result: res, published: photo?.status === "published", sentInNote: Boolean(photo?.sent_in_note) } }));
      void qc.invalidateQueries({ queryKey: ["class-photos", cls, date] }); /* 사진·아이 화면으로 돌아가면 바로 맞게 */
      void qc.invalidateQueries({ queryKey: ["v2-photo-day", cls, date], refetchType: "none" });
      void qc.invalidateQueries({ queryKey: ["v2-day-photos", cls, date] });
      void qc.invalidateQueries({ queryKey: ["notes", cls, date] });
      setDone((v) => ({ ...v, [cur.id]: childId ?? "none" }));
      setOther(false);
      setSelected(null);
    } catch (e) {
      /* 이미 붙은 아이, 지워진 얼굴 자료처럼 서버가 까닭을 주면 그대로 보인다 */
      setSaveError(e instanceof ApiError && e.status < 500 ? (e.details as { problem?: string } | undefined)?.problem ?? e.message : "확인 내용을 저장하지 못했어요. 다시 눌러 주세요.");
    } finally {
      setSaving(false);
    }
  };
  const sentTarget = photoPublished && photoSentInNote
    ? "반 사진 앨범과 보낸 알림장 대표 사진"
    : photoPublished
      ? "반 사진 앨범"
      : "보낸 알림장 대표 사진";
  const editHeaderSub = photoPublished && photoSentInNote
    ? "이미 가정과 알림장에 보낸 사진이에요"
    : photoPublished
      ? "이미 가정에 보낸 사진이에요"
      : photoSentInNote
        ? "보낸 알림장 대표 사진으로 쓰였어요"
        : "다른 아이로 바꾸거나 반 아이가 아님으로 정할 수 있어요";
  const preSaveLine = editOne
    ? (photoPublished || photoSentInNote
        ? (hasUnsettledOther
            ? "정하지 않은 '모르는 얼굴'이 남아 있어 이름을 바꿔도 처음 보낸 가정과 지금 이름을 붙인 아이 가정에 계속 보일 수 있어요. 그 얼굴까지 정해 주세요."
            : `${sentTarget}에만 바로 반영돼요. 소식 글과 휴대폰에 저장된 사진은 자동으로 바뀌지 않아요.`)
        : "다른 아이라면 바꾸거나 '반 아이가 아니에요'를 골라 확정해 주세요.")
    : "표시한 얼굴의 아이를 골라 확정해 주세요. %는 짐작이라 낮으면 직접 확인해 주세요.";
  return (
    <>
      <header className="hd"><div className="f1"><Link to={back.to} replace onClick={onReturnClick(back.to)} className="back"><Back />{back.label}</Link><h1>{editOne ? "사진 속 아이 바꾸기" : "사진 속 아이 확인"}</h1><p className="sub num">{editOne ? editHeaderSub : progress.total ? `${progress.total}개 중 ${progress.doneCount}개 확인` : processing ? "사진을 정리하고 있어요" : "사진 속 아이를 확인해요"}</p></div></header>
      <main className="main">
        {!editOne && progress.total > 0 && <div style={{ height: 6, borderRadius: 3, background: "var(--tint)", overflow: "hidden" }}><div style={{ width: `${(progress.doneCount / progress.total) * 100}%`, height: "100%", background: "var(--blue-fill)", transition: "width var(--dur-fast) var(--ease-out)" }} /></div>}
        {cur ? (
          <>
            <AiLine who={AGENT.photo}>{preSaveLine}</AiLine>
            <section className="card" style={{ padding: 0, overflow: "hidden", gap: 0 }}>
              <div style={{ padding: "16px 16px 0" }}><FacePhoto key={cur.id} src={img.data} box={cur.box} onOpen={() => setFull(true)} /></div>
              <p style={{ padding: "12px 16px 0", fontSize: 16, fontWeight: 700 }}>이 얼굴은 누구인가요?</p>
              <div role="radiogroup" aria-label="후보 아이" style={{ display: "grid", gap: 8, padding: "10px 16px 16px" }}>
                {cur.candidates.map((c) => {
                  const on = selected === c.child_id;
                  const moved = !inClass(c.child_id);
                  const blockedConsent = noConsent(c.child_id);
                  const isCurrent = !!cur.current_child_id && c.child_id === cur.current_child_id;
                  const subLabel = isCurrent
                    ? (c.percent === undefined ? "지금 붙은 이름" : `지금 붙은 이름 · ${AGENT.photo} 짐작 ${c.percent}%`)
                    : c.percent === undefined ? "지금 붙은 이름" : `${AGENT.photo} 짐작 ${c.percent}%`;
                  const displayName = moved ? "다른 반으로 옮긴 아이" : kid(c.child_id)?.display_name ?? "";
                  return (
                    <button key={c.child_id} type="button" role="radio" aria-checked={on} disabled={saving || moved || blockedConsent} onClick={() => setSelected(c.child_id)}
                      style={{ display: "flex", alignItems: "center", gap: 12, width: "100%", textAlign: "left", padding: "10px 12px", borderRadius: 14, opacity: moved || blockedConsent ? 0.45 : 1, background: on ? "var(--tint)" : "var(--card)", boxShadow: on ? "inset 0 0 0 2px var(--blue)" : "inset 0 0 0 1px var(--line)" }}>
                      <Face name={moved ? "다른 반" : kid(c.child_id)?.display_name ?? "?"} photo={kid(c.child_id)?.profile_photo} size={40} />
                      <div className="f1" style={{ minWidth: 0 }}><p className="t">{displayName}</p><p className="m num">{subLabel}</p></div>
                      <span aria-hidden style={{ flex: "none", width: 24, height: 24, borderRadius: "50%", display: "grid", placeItems: "center", color: "#fff", background: on ? "var(--blue-fill)" : "var(--card)", boxShadow: on ? "none" : "inset 0 0 0 2px var(--ink3)" }}>{on && <Check />}</span>
                    </button>
                  );
                })}
                {cur.candidates.some((c) => !inClass(c.child_id)) && <p className="cap">다른 반으로 옮긴 아이는 다시 고를 수 없어요. 우리 반 아이나 '반 아이가 아니에요'로 바꿀 수 있어요.</p>}
                {(other ? kids.data ?? [] : cur.candidates.map((c) => ({ id: c.child_id }))).some((k) => noConsent(k.id)) && <p className="cap">흐린 아이는 보호자가 아직 얼굴 찾기에 동의하지 않아 고를 수 없어요.</p>}
                {!cur.candidates.length && <p className="cap" style={{ padding: "4px 0" }}>{editOne && focusedFace?.decided_by ? "지금은 반 아이가 아닌 것으로 되어 있어요. 반 아이 중에서 골라 바꿀 수 있어요." : "자동으로 찾은 후보가 없어요. 반 아이 중에서 골라 주세요."}</p>}
              </div>
            </section>
            {other ? (
              <section className="card">
                <div className="sh"><h2 style={{ fontSize: 15 }}>다른 아이</h2><button type="button" className="cap" onClick={() => setOther(false)}>후보로 돌아가기</button></div>
                <KidGrid kids={(kids.data ?? []).filter((k) => !cur.candidates.some((c) => c.child_id === k.id))} on={(id) => selected === id} off={noConsent} onPick={setSelected} disabled={saving} />
              </section>
            ) : (
              <div className="row" style={{ gap: 8 }}>
                <button type="button" disabled={saving} className={`btn f1${selected === "not-class" ? " pri" : " gray"}`} aria-pressed={selected === "not-class"} onClick={() => setSelected("not-class")}>반 아이가 아니에요</button>
                <button type="button" disabled={saving} className="btn gray f1" onClick={() => setOther(true)}>다른 아이</button>
              </div>
            )}
            <button type="button" className="b1" disabled={!selected || saving} onClick={() => selected && assign(selected === "not-class" ? null : selected)}>
              {saving ? "확정하는 중이에요" : selected === "not-class" ? "반 아이가 아닌 것으로 확정하기" : selected ? "이 아이로 확정하기" : "아이를 골라 주세요"}
            </button>
            {saveError && <Fail>{saveError}</Fail>}
          </>
        ) : (
          !q.isLoading && (
            q.isError ? <LoadFail title="얼굴 확인을 불러오지 못했어요" onRetry={() => void q.refetch()} /> : processing ? (
              <OnState mood="working" status title="사진을 정리하고 있어요" sub="얼굴 확인이 준비되면 여기에 보여드릴게요." />
            ) : editOne && focusedErased ? (
              <OnState mood="empty" title="지워진 얼굴이라 바꿀 수 없어요" sub="퇴소나 동의 철회로 얼굴 자료가 지워졌어요. 필요하면 사진을 다시 올려 주세요.">
                <Link to={back.to} replace onClick={onReturnClick(back.to)} className="b1" style={{ alignSelf: "stretch" }}>{back.backText}</Link>
              </OnState>
            ) : q.data?.items.length ? (
              <>
                <OnState
                  mood={progress.completed ? "done" : "empty"}
                  title={editOne ? (progress.completed ? "사진 속 아이를 바꿨어요" : "바꿀 얼굴을 찾지 못했어요") : progress.completed ? "얼굴 확인을 마쳤어요" : "확인할 얼굴이 없어요"}
                  sub={editOne && progress.completed && summary.sub ? summary.sub : undefined}
                >
                  {editOne || fromNotes || fromChild ? <Link to={back.to} replace onClick={onReturnClick(back.to)} className="b1" style={{ alignSelf: "stretch" }}>{back.backText}</Link> : <Link to={nextTo} replace onClick={onReturnClick(nextTo)} className="b1" style={{ alignSelf: "stretch" }}>다음 · 가정에 보낼 사진 고르기</Link>}
                </OnState>
                {progress.completed && Object.entries(resultsByPhoto).map(([id, saved], index) => {
                  const item = completionSummary({ photoPublished: saved.published, photoSentInNote: saved.sentInNote, result: saved.result });
                  return <div key={id}>
                    {!editOne && <p className="fn">확인한 사진 {index + 1}：{item.sub}</p>}
                    <CopiesNotice summary={item} />
                  </div>;
                })}
              </>
            ) : (
              <OnState title="사진이 아직 없어요">
                <Link to={back.to} replace onClick={onReturnClick(back.to)} className="btn" style={{ alignSelf: "stretch" }}>{back.backText}</Link>
              </OnState>
            )
          )
        )}
      </main>
      {full && photo && <PhotoViewer photos={[photo]} start={0} onClose={() => setFull(false)} name={(id) => kid(id)?.display_name ?? ""} date={date === today ? undefined : date} editFaces={false} />}
    </>
  );
}
