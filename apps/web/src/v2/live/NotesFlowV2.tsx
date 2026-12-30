import { useToast } from "@/components/Toast";
import { AGENT } from "@/domain/agentNames";
import { useEffect, useMemo, useRef, useState } from "react";
import { OnState, LoadFail, Fail } from "./OnState";
import RecordSheet from "./RecordSheet";
import { AddButton } from "./HomeParts";
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from "react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { clearInputId, fetchNotes, loadInputId, notesQueryOptions, replaceNote, saveInputId, type NotePage } from "@/api/notes";
import type { ActivityItem, DailyNote, DraftJob } from "@/domain/notes";
import { sortChildNotes } from "@/domain/notes";
import { careDay, useCareRequests } from "@/api/care";
import { usePhotoUrl } from "@/api/feed";
import { useSession } from "@/app/session";
import { Back } from "./Icons";
import { AiLine, EditField, lenOf, thisWeek, useClassId, useKids } from "./media";
import { CommonNote, hasPersonalDiff, noteDifferences, NotePreview, sharedNote } from "./SentNotesV2";
import { Sheet } from "./ThreadActions";

/**
 * 오늘 알림장 흐름(v2, 캔버스 V2T05Source → V2T06Activity → 초안 → V2T07Check → V2T08Send → V2T05Sent).
 * /teacher/notes 하나가 오늘 상태를 보고 단계를 고른다:
 *   보낸 알림장이 있으면 '보낸 뒤', 초안이 있으면 '확인', 초안을 만드는 중이면 '초안', 아니면 '자료 → 활동'.
 * API: daily-notes(목록), classrooms/{id}/class-photos·records, care-requests, note-activities/suggest, daily-notes/drafts(+/{id}), daily-notes/send.
 * 팀 API에 없는 마감 시각·읽음·되돌리기는 쓰지 않는다.
 */
export type TodayNote = DailyNote;
type Activity = ActivityItem;
type PhotoFace = { id: string; child_id?: string | null; decision?: string; decided_by?: string | null };
type Photo = { id: string; file_url: string; status?: string; faces?: PhotoFace[] };

const TICK = <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg>;
const STEP_NAMES = ["자료", "활동", "초안", "확인", "보냄"];
/** 알림장 다섯 단계. at = 지금 단계(0~4), 5면 모두 끝 */
export function NoteSteps({ at, onStep, only }: { at: number; onStep?: (i: number) => void; /** 이 단계로만 돌아갈 수 있을 때 */ only?: number }) {
  return (
    <div className="steps" aria-label="알림장 단계">
      <span className="fill" style={{ width: `${Math.min(at, 4) * 20}%` }} />
      {STEP_NAMES.map((n, i) => onStep && i < at && (only === undefined || i === only)
        /* 지난 단계는 눌러서 돌아간다(12/23) */
        ? <button key={n} type="button" className="d" onClick={() => onStep(i)} aria-label={`${n} 단계로 돌아가기`}><i>{TICK}</i>{n}</button>
        : <div key={n} className={i < at ? "d" : i === at ? "c" : ""}><i>{i < at ? TICK : null}</i>{n}</div>)}
    </div>
  );
}

export const useTodayNotes = (enabled = true) => {
  const cls = useClassId();
  const { today } = thisWeek();
  return useQuery({ ...notesQueryOptions(cls, today), enabled: enabled && !!cls });
};

export function NotesHeader({ sub, back }: { sub?: string; back?: { to: string; label: string } }) {
  const name = useSession().user?.classrooms?.[0]?.name ?? "우리 반";
  const kids = useKids().data?.length;
  return <header className="hd"><div className="f1">{back && <Link to={back.to} className="back"><Back />{back.label}</Link>}<h1>오늘 알림장</h1><p className="sub num">{sub ?? (kids ? `${name} ${kids}명` : name)}</p></div><div className="acts">{/* 쓰는 중에도 어제 보낸 알림장·답장을 볼 수 있게(12/21) */}<Link to="/teacher/notes/past" className="btn gray sm">보낸 알림장</Link><AddButton /></div></header>;
}


const pendingDraftKey = (classroomId: string, date: string) => `yuchion.v2.pendingDraft.${classroomId}.${date}`;
function pendingDraft(classroomId: string, date: string) {
  try { return sessionStorage.getItem(pendingDraftKey(classroomId, date)); } catch { return null; }
}

/** /teacher/notes */
export default function NotesFlowV2() {
  const cls = useClassId();
  const { today } = thisWeek();
  const notes = useTodayNotes();
  const [job, setJob] = useState<string | null>(null);
  const [draftGone, setDraftGone] = useState(false);
  const [params, setParams] = useSearchParams();
  /* 얼굴 확인에서 돌아오면 활동 단계로(?step=activity, 12/21) */
  const [step, setStep] = useState<"source" | "activity">(() => (params.get("step") === "activity" ? "activity" : "source"));
  const navigate = useNavigate();
  if (notes.isLoading) return <NotesHeader />;
  if (notes.isError && !notes.data) return <NotesLoadError onRetry={() => void notes.refetch()} />;
  const list = notes.data ?? [];
  if (list.some((n) => n.status === "sent")) return <Navigate to="/teacher/notes/sent" replace />;
  const activeJob = job ?? pendingDraft(cls, today) ?? (list.length ? null : loadInputId(cls, today));
  const redo = list.length ? list.find((n) => n.input_id)?.input_id ?? loadInputId(cls, today) ?? "" : null;
  const want = params.get("step");
  const started = (id: string) => {
    setDraftGone(false);
    saveInputId(cls, today, id);
    try { sessionStorage.setItem(pendingDraftKey(cls, today), id); } catch { /* 저장 안 되면 현재 화면에서 계속 확인한다. */ }
    setJob(id);
    if (redo !== null) setParams({}, { replace: true });
  };
  if (!activeJob && redo !== null && want === "source") return <SourceStep redoInput={redo} onNext={() => navigate("/teacher/notes/check")} onStarted={started} />;
  if (!activeJob && redo !== null && (want !== "activity" || !redo)) return <Navigate to="/teacher/notes/check" replace />;
  if (!activeJob && redo === null && step === "source") return <SourceStep onNext={() => { setStep("activity"); setParams({ step: "activity" }, { replace: true }); }} notice={draftGone ? "이전 초안이 없어져서 처음부터 다시 만들어요." : undefined} />;
  return (
    <ActivityStep
      redoInput={redo ?? undefined}
      inputId={activeJob}
      onDraftGone={() => { setJob(null); setStep("source"); setParams({}, { replace: true }); setDraftGone(true); }}
      onBack={() => { if (redo) setParams({ step: "source" }); else { setStep("source"); setParams({}, { replace: true }); } }}
      onStarted={started}
    />
  );
}

function NotesLoadError({ onRetry }: { onRetry: () => void }) {
  return <>
    <NotesHeader />
    <main className="main">
      <LoadFail title="알림장을 불러오지 못했어요" onRetry={onRetry} />
    </main>
  </>;
}

function useDayPhotos() {
  const cls = useClassId();
  const { today } = thisWeek();
  /* 얼굴 확인·사진 올리기 뒤 돌아오면 다시 받는다(대표 사진 가능 여부가 바뀜) */
  return useQuery({ queryKey: ["v2-day-photos", cls, today], refetchOnMount: "always", refetchInterval: (q) => (q.state.data?.items.some((p) => p.status === "processing") ? 2500 : false), queryFn: () => api<{ items: Photo[]; blurry: string[]; review?: { photo_id: string }[]; no_children?: string[] }>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${today}`) });
}
function useDayRecords() {
  const cls = useClassId();
  const { today } = thisWeek();
  return useQuery({ queryKey: ["v2-day-records", cls, today], queryFn: () => api<{ items: { child_id: string; body: string }[] }>(`/api/v1/classrooms/${cls}/records?date=${today}`).then((r) => r.items) });
}


const I_PEN = <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20h9" /><path d="M16.38 3.62a1 1 0 0 1 3 3L7.37 18.64a2 2 0 0 1-.86.5l-2.87.84a.5.5 0 0 1-.62-.62l.84-2.87a2 2 0 0 1 .5-.86z" /></svg>;

/* ① 자료 */
/** redoInput: 초안이 이미 있을 때 돌아온 자료 화면. 서버는 활동·준비물을 처음 쓴 대로 두고 관찰 기록·보호자 요청·식단만 새로 읽는다(API 3.26) */
function SourceStep({ onNext, redoInput, onStarted, notice }: { onNext: () => void; redoInput?: string; onStarted?: (inputId: string) => void; notice?: string }) {
  const redo = redoInput !== undefined;
  const again = useMutation({ mutationFn: () => api<DraftJob>(`/api/v1/daily-notes/drafts/${redoInput}/regenerate`, { method: "POST" }), onSuccess: (r) => onStarted?.(r.input_id) });
  const photos = useDayPhotos();
  const records = useDayRecords();
  const cls = useClassId();
  const care = useCareRequests(cls);
  const kids = useKids().data ?? [];
  const { today } = thisWeek();
  const [recOpen, setRecOpen] = useState(false);
  const blurry = photos.data?.blurry?.length ?? 0;
  const items = (photos.data?.items ?? []).filter((photo) =>
    photo.status !== "removed" && photo.status !== "blurry" && !photos.data?.blurry?.includes(photo.id)
  );
  const loading = photos.isLoading || records.isLoading || care.isLoading;
  const unavailable = photos.isError || records.isError || care.isError;
  const [supplies, setSuppliesRaw] = useState(() => loadSup(cls, today));
  const setSupplies = (v: string) => { setSuppliesRaw(v); try { sessionStorage.setItem(SUP_KEY(cls, today), v); } catch { /* 목데이터 */ } };
  const recs = records.data ?? [];
  const recorded = new Set(recs.map((r) => r.child_id));
  const noRec = kids.filter((k) => !recorded.has(k.id));
  const todayCare = (care.data ?? []).filter((c) => careDay(c) === today);
  return (
    <>
      {recOpen && <RecordSheet onClose={() => { setRecOpen(false); void records.refetch(); }} />}
      <NotesHeader back={redo ? { to: "/teacher/notes/check", label: "알림장 확인" } : undefined} />
      <main className="main bb">
        <NoteSteps at={0} />
        {notice && <AiLine who={AGENT.note}>{notice}</AiLine>}
        {redo ? <AiLine who={AGENT.note}>관찰 기록을 더하고 초안을 다시 만들면 새 기록으로 써요. 확인했거나 고친 알림장은 그대로 둬요.</AiLine>
          : <AiLine>오늘 사진과 관찰 기록, 보호자 요청을 모아 알림장 초안을 준비해요. 등록된 오늘 식단도 들어가요.</AiLine>}
        {/* 숫자 칸 3개(B안, 12/21): 누르는 곳이 아니라 오늘 모인 양만 보여 준다 */}
        <section className="card">
          <div className="sh"><h2>오늘 모인 자료</h2><span className="fn" style={{ fontSize: 12 }}>사진 · {AGENT.photo}</span></div>
          <div className="row" style={{ alignItems: "flex-start" }}>
            <Stat n={items.length} unit="장" label="사진" />
            <Stat n={recs.length} unit="개" label={`관찰 기록 · ${recorded.size}명`} />
            <Stat n={todayCare.length} unit="건" label="보호자 요청" />
          </div>
          {blurry > 0 && <p className="fn">흐린 사진 {blurry}장은 제외했어요.</p>}
        </section>
        {kids.length > 0 && noRec.length > 0 && (
          <section className="card tight">
            <div className="sh"><h2>기록이 없는 아이 {noRec.length}명</h2></div>
            <p className="fn">{noRec.slice(0, 6).map((k) => k.display_name).join(" · ")}{noRec.length > 6 ? ` 외 ${noRec.length - 6}명` : ""}</p>
            <p className="cap">이대로 두면 반 활동 문장만 들어가요.</p>
            <div className="row" style={{ marginTop: 4 }}><button type="button" className="btn gray sm" onClick={() => setRecOpen(true)}>기록 남기기</button></div>
          </section>
        )}
        {redo ? <p className="cap" style={{ padding: "0 4px" }}>활동과 준비물은 처음 쓴 대로 들어가요. 바꾸려면 알림장 확인에서 고쳐 주세요.</p> : <section className="card" style={{ gap: 8 }}>
              <label htmlFor="note-supplies" className="sh"><h2>준비물</h2><span className="cap">선택</span></label>
              <input id="note-supplies" data-nodraft="" className="field" maxLength={200} value={supplies} onChange={(e) => setSupplies(e.target.value)} placeholder="예: 내일 체육복, 여벌 옷" style={{ height: 46, padding: "0 12px", borderRadius: 12, font: "inherit" }} />
              <p className="cap">가정에 안내할 준비물이 있으면 적어 주세요. 비워 두면 다음 등원일 가정통신문의 준비 안내를 확인해요.</p>
            </section>}
      </main>
      <div className="bbar">
        {unavailable && <p className="why" role="alert">오늘 자료를 모두 불러오지 못했어요.</p>}
        {unavailable ? (
          <button type="button" className="b1" onClick={() => void Promise.all([photos.refetch(), records.refetch(), care.refetch()])}>자료 다시 불러오기</button>
        ) : redo ? (
          <>
            {again.isError && <Fail>다시 만들기를 시작하지 못했어요. 다시 눌러 주세요.</Fail>}
            <div className="row" style={{ gap: 8 }}>
              <button type="button" className="btn gray" style={{ height: 50, flex: 1 }} disabled={again.isPending} onClick={onNext}>알림장 확인</button>
              {redoInput && <button type="button" className="b1" style={{ flex: 2 }} disabled={loading || again.isPending} onClick={() => again.mutate()}>{again.isPending ? "초안 만드는 중" : "초안 다시 만들기"}</button>}
            </div>
          </>
        ) : (
          <button type="button" className="b1" disabled={loading} onClick={onNext}>{loading ? "오늘 자료 불러오는 중" : items.length ? "활동 찾기" : "활동 직접 쓰기"}</button>
        )}
      </div>
    </>
  );
}

/* ② 활동 고르기 */
const MAX_COVERS = 3;
/* 준비물(선택, ① 자료에서 입력): 비우면 서버가 다음 등원일의 확정 가정통신문을 읽고 찾아 넣는다. "없음"이면 줄을 빼고, 쓰면 쓴 대로 */
const SUP_KEY = (cls: string, d: string) => `yuchion.v2.noteSup.${cls}.${d}`;
const loadSup = (cls: string, d: string) => { try { return sessionStorage.getItem(SUP_KEY(cls, d)) ?? ""; } catch { return ""; } };
/* 직접 쓴 활동도 준비물처럼 쓰는 대로 남긴다. 자료 단계에 다녀와도 그대로 있게 */
const ACT_KEY = (cls: string, d: string) => `yuchion.v2.noteAct.${cls}.${d}`;
const loadAct = (cls: string, d: string) => { try { return sessionStorage.getItem(ACT_KEY(cls, d)) ?? ""; } catch { return ""; } };
type SkippedPhoto = { photo_id: string; reason: string };
type SavedPick = { acts: Activity[]; picked: number[]; photos?: string[]; photoState?: string; skipped?: SkippedPhoto[] };
const PICK_KEY = (cls: string, d: string) => `yuchion.v2.notePick.${cls}.${d}`;
const loadPick = (cls: string, d: string): SavedPick | null => { try { return JSON.parse(sessionStorage.getItem(PICK_KEY(cls, d)) ?? "null"); } catch { return null; } };

/** 활동 후보 제안에서 실제로 쓴 사진 수와 맞는 활동이 없어 빠진 사진 수를 계산한다.
 *  동의·교사 확인 때문에 서버가 뺀 사진(skipped)은 실제로 쓴 장수에서 제외한다. */
export function suggestedPhotoCounts(
  suggestionPhotos: readonly string[],
  acts: readonly Pick<Activity, "photo_ids">[],
  skipped: readonly Pick<SkippedPhoto, "photo_id">[],
) {
  const skippedIds = new Set(skipped.map((p) => p.photo_id));
  const usedIds = new Set(acts.flatMap((a) => a.photo_ids));
  const eligible = suggestionPhotos.filter((id) => !skippedIds.has(id));
  const used = eligible.filter((id) => usedIds.has(id)).length;
  const left = eligible.length - used;
  return { used, left, skippedCount: skippedIds.size };
}

/** 사진 화면·얼굴 확인을 다녀왔을 때 사진 추가·삭제·아이 없음 확인/취소·제외 사진 얼굴 확정이 있었는지 가린다. */
export function photoPickState(
  data: { items: Photo[]; no_children?: string[] } | undefined,
  suggestionPhotos: readonly string[],
  skipped: readonly Pick<SkippedPhoto, "photo_id">[],
): string | null {
  if (!data) return null;
  const noChildren = new Set(data.no_children ?? []);
  const skippedIds = new Set(skipped.map((s) => s.photo_id));
  const byId = new Map(data.items.map((p) => [p.id, p]));
  return suggestionPhotos.map((id) => {
    const p = byId.get(id);
    const faces = skippedIds.has(id)
      ? (p?.faces ?? [])
          .map((f) => `${f.id}:${f.child_id ?? ""}:${f.decision ?? ""}:${f.decided_by ?? ""}`)
          .sort()
          .join(",")
      : "";
    return `${id}|${noChildren.has(id) ? 1 : 0}|${faces}`;
  }).join(";");
}

export function isPickStale(
  saved: Pick<SavedPick, "photos" | "photoState"> | null,
  suggestionPhotos: readonly string[],
  currentState: string | null,
): boolean {
  if (!saved || currentState === null) return false;
  if (saved.photoState !== undefined) return saved.photoState !== currentState;
  if (saved.photos !== undefined) return saved.photos.join() !== suggestionPhotos.join();
  return false;
}

function ActivityStep({ onBack, onStarted, onDraftGone, redoInput, inputId }: {
  onBack: () => void;
  onStarted: (inputId: string) => void;
  onDraftGone: () => void;
  redoInput?: string;
  inputId: string | null;
}) {
  const cls = useClassId();
  const { today } = thisWeek();
  const loc = useLocation();
  const photos = useDayPhotos();
  const records = useDayRecords();
  const usable = useMemo(() => (photos.data?.items ?? [])
    .filter((photo) => (photo.status === "ready" || photo.status === "published") && !photos.data?.blurry?.includes(photo.id))
    .map((photo) => photo.id), [photos.data]); /* 서버는 정리가 끝난 사진만 받는다(note_activities.validate_suggest_photos). 하나라도 섞이면 모두 422 */
  const sorting = (photos.data?.items ?? []).some((photo) => photo.status === "processing");
  const suggestionPhotos = usable.slice(0, 10);
  /* 12/21 팀 규칙(#574): 확인할 얼굴이 남은 사진은 대표 사진으로 쓰지 않는다. 확인이 끝나면 다시 대표가 된다 */
  const pending = useMemo(() => new Set((photos.data?.review ?? []).map((r) => r.photo_id)), [photos.data]);
  const coverOf = (a?: Activity) => (a?.cover_photo_id && !pending.has(a.cover_photo_id) ? a.cover_photo_id : null);
  const suggest = useMutation({ mutationFn: () => api<{ activities: Activity[]; skipped_photos?: { photo_id: string; reason: string }[] }>(`/api/v1/classrooms/${cls}/note-activities/suggest`, { method: "POST", body: JSON.stringify({ note_date: today, photo_ids: suggestionPhotos, teacher_text: null }) }) });
  /* 자료 단계·사진 화면·얼굴 확인을 다녀오는 동안 사진·확인 상태가 바뀌었으면 후보를 새로 찾는다 */
  const [saved, setSaved] = useState<SavedPick | null>(() => {
    const s = loadPick(cls, today);
    const st = photoPickState(photos.data, suggestionPhotos, s?.skipped ?? []);
    return isPickStale(s, suggestionPhotos, st) ? null : s;
  });
  const [acts, setActs] = useState<Activity[]>(saved?.acts ?? []);
  const [picked, setPicked] = useState<number[]>(saved?.picked.filter((index) => !!saved.acts[index]) ?? [0]);
  const [editing, setEditing] = useState<number | null>(null);
  const [limit, setLimit] = useState(false);
  const [err, setErr] = useState("");
  const [manual, setManualRaw] = useState(() => loadAct(cls, today));
  const setManual = (v: string) => { setManualRaw(v); try { sessionStorage.setItem(ACT_KEY(cls, today), v); } catch { /* 이 화면에서만 남는다 */ } };
  /* 서버가 동의·교사 확인 때문에 AI에 못 보낸 사진(skipped_photos). 알려 주지 않으면 사진이 말없이 빠진다(옛 화면과 같은 안내) */
  const skipped = suggest.data?.skipped_photos ?? saved?.skipped ?? [];
  const skipNotice = skipped.length ? `사진 ${skipped.length}장은 동의·교사 확인이 필요해서 ${acts.length ? "빼고 찾았어요." : "활동 찾기에 쓰지 못했어요."} ${[...new Set(skipped.map((p) => p.reason))].join(" ")}` : "";
  /* 얼굴을 못 찾은 사진은 사진 화면에서 '아이 없음'을 확인하면 쓸 수 있다 */
  const faceless = (photos.data?.items ?? []).some((p) => skipped.some((x) => x.photo_id === p.id) && (p.faces ?? []).length === 0);
  const clearPick = () => { try { sessionStorage.removeItem(PICK_KEY(cls, today)); } catch { /* 무시 */ } };
  const requestSuggestions = () => suggest.mutate(undefined, { onSuccess: (r) => setActs(r.activities ?? []) });
  useEffect(() => {
    if (inputId || redoInput || !saved || suggest.data || photos.isFetching || !photos.data) return;
    const st = photoPickState(photos.data, suggestionPhotos, saved.skipped ?? []);
    if (!isPickStale(saved, suggestionPhotos, st)) return;
    clearPick();
    setSaved(null);
    setActs([]);
    setPicked([0]);
    setEditing(null);
  }, [inputId, redoInput, saved, suggest.data, photos.isFetching, photos.data, suggestionPhotos, cls, today]);
  useEffect(() => {
    if (!inputId && !redoInput && !sorting && usable.length && !acts.length && !suggest.data && !suggest.isPending && !suggest.isError) {
      suggest.mutate(undefined, { onSuccess: (r) => setActs(r.activities ?? []) });
    }
  }, [inputId, redoInput, sorting, usable.length, suggest, acts.length]);
  const savePick = (withPhotos = true) => {
    const state = photoPickState(photos.data, suggestionPhotos, skipped);
    try {
      sessionStorage.setItem(PICK_KEY(cls, today), JSON.stringify({
        acts,
        picked,
        ...(withPhotos ? { photos: suggestionPhotos, ...(state !== null ? { photoState: state } : {}) } : {}),
        skipped,
      }));
    } catch { /* 다음에 처음부터 고르면 된다 */ }
  };
  const leaveForPhotos = () => {
    if (acts.length) savePick(true);
    else clearPick();
  };
  const back = () => {
    if (acts.length) savePick(true);
    onBack();
  };
  const create = useMutation({
    mutationFn: () => {
      if (redoInput) return api<DraftJob>(`/api/v1/daily-notes/drafts/${redoInput}/regenerate`, { method: "POST" });
      const supplies = loadSup(cls, today);
      const items = manualOpen ? [] : [...picked]
        .sort((a, b) => a - b)
        .map((index) => acts[index])
        .map(({ check_note: _checkNote, ...activity }) => ({ ...activity, cover_photo_id: coverOf(activity), text: activity.text.trim(), confirmed: true }));
      savePick();
      /* 아이별 관찰 기록은 서버가 날짜·반 기준으로 전부 읽어 쓴다(daily_records.with_record_memos). 웹이 이어 붙여 보내면 500자에서 잘려 서버가 읽은 전체 기록을 덮으므로 보내지 않는다 */
      const child_memos: never[] = [];
      return api<DraftJob>("/api/v1/daily-notes/drafts", {
        method: "POST",
        body: JSON.stringify({
          classroom_id: cls, note_date: today,
          activities: manualOpen ? manual.trim() : null,
          activity_items: items,
          supplies: supplies.trim(), child_memos,
        }),
      });
    },
    onSuccess: (r) => onStarted(r.input_id),
    onError: (e) => setErr(e instanceof ApiError && e.status < 500 ? (e.details as { problem?: string } | undefined)?.problem ?? e.message : "초안 만들기를 시작하지 못했어요. 다시 눌러 주세요."),
  });
  const working = !!inputId || create.isPending;
  /* 12/23 성주: 후보를 못 찾았을 때만 직접 쓰기(찾기 실패, 후보 0개, 쓸 사진 없음). 입력칸을 바로 연다 */
  const noPhotos = !photos.isPending && !sorting && !usable.length;
  const manualOpen = !redoInput && !suggest.isPending && (suggest.isError || (suggest.isSuccess && !acts.length) || noPhotos);
  const hint = err || (limit ? `활동은 6개, 대표 사진은 ${MAX_COVERS}장까지 골라 주세요.` : !manualOpen && acts.length && !picked.length ? "활동을 한 개 이상 골라 주세요." : "");
  const canCreate = redoInput ? true :
    (manualOpen ? !!manual.trim() : !!(picked.length && acts.length && editing === null));
  const photoOf = (id: string | null) => (photos.data?.items ?? []).find((p) => p.id === id)?.file_url;
  return (
    <>
      <header className="hd sm"><div className="f1"><button type="button" className="back" disabled={working} onClick={back}><Back />알림장 자료</button><h1>{working ? "초안 만드는 중" : redoInput ? "초안 다시 만들기" : manualOpen ? "활동 직접 쓰기" : "활동 고르기"}</h1></div></header>
      <main className="main bb">
        <NoteSteps at={inputId ? 2 : 1} onStep={working ? undefined : (i) => { if (i === 0) back(); }} />
        {inputId && <DraftProgress inputId={inputId} onGone={onDraftGone} />}
        {redoInput && !inputId && <AiLine who={AGENT.note}>처음에 쓴 활동과 관찰 기록, 준비물로 초안을 다시 만들어요. 문장을 바꾸려면 확인 화면의 아이별 알림장에서 고칠 수 있어요.</AiLine>}
        {sorting && !suggest.isPending && !acts.length && <AiLine who={AGENT.photo}>사진을 정리하고 있어요. 끝나면 활동 후보를 찾아 드려요.</AiLine>}
        {suggest.isPending && <AiLine who={AGENT.photo}>오늘 사진으로 활동 후보를 찾고 있어요.</AiLine>}
        {skipNotice && !redoInput && !inputId && <AiLine who={AGENT.photo} tone="warn">{skipNotice}</AiLine>}
        {faceless && !redoInput && !inputId && (
          <Link to="/teacher/photos?return=notes" onClick={leaveForPhotos} className="m" style={{ display: "block", color: "var(--blue)", fontWeight: 700 }}>사진 화면에서 아이 없는 사진 확인하기 ›</Link>
        )}
        {!redoInput && !manualOpen && acts.length > 0 && (() => {
          /* 서버 문구가 아니라 suggest 응답(activities·사진)으로 만든 안내: 뺀 사진을 제외하고 실제로 쓴 장수를 말한다 */
          const { used, left } = suggestedPhotoCounts(suggestionPhotos, acts, skipped);
          const recN = records.data?.length ?? 0;
          const lead = used > 0
            ? `사진 ${used}장${recN ? `과 관찰 기록 ${recN}개로` : "으로"}`
            : recN ? `관찰 기록 ${recN}개로` : "오늘 자료로";
          return <AiLine who={AGENT.photo}>{lead} 활동 후보 {acts.length}개를 만들었어요.{left ? ` 맞는 활동이 없는 사진 ${left}장은 뺐어요.` : ""}</AiLine>;
        })()}
        {!inputId && manualOpen && (
          <section className="card" style={{ display: "grid", gap: 10 }}>
            <AiLine who={AGENT.photo} tone="warn">{noPhotos ? "오늘 올린 사진이 없어 활동 후보를 만들지 못했어요. 오늘 반 활동을 직접 써 주세요." : "활동 후보를 찾지 못했어요. 오늘 반 활동을 직접 써 주세요."}</AiLine>
            <label className="cap" style={{ fontWeight: 700, color: "var(--ink2)" }}>오늘 반 활동</label>
            <EditField label="오늘 반 활동" persisted max={2000} value={manual} onChange={setManual} placeholder="예) 블록으로 긴 다리를 만들어 봤어요." />
            <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
              {!noPhotos ? <button type="button" className="ln" disabled={working || suggest.isPending} onClick={requestSuggestions} style={{ width: "auto", color: "var(--blue-ink)", fontWeight: 700, minHeight: 44 }}>↻ 활동 후보 다시 찾기</button> : <span />}
              <span className="cap num">{manual.length} / 2000</span>
            </div>
          </section>
        )}
        {!redoInput && !manualOpen && acts.length > 0 && (
          <>
            <div className="sh"><h2>활동 후보 {acts.length}개</h2><span className="cap">{picked.length}개 고름</span></div>
            <div style={{ display: "grid", gap: 10 }}>
              {acts.map((a, i) => {
                const on = picked.includes(i);
                /* 대표가 얼굴 확인을 기다리면 같은 활동의 다른 사진을 보여 준다(보낼 때 대표로는 안 씀) */
                const cover = photoOf(coverOf(a) ?? a.photo_ids.find((id) => !pending.has(id) && usable.includes(id)) ?? null);
                const waitFace = !!a.cover_photo_id && !coverOf(a);
                const toggle = () => {
                  if (on) { setLimit(false); setPicked((v) => v.filter((x) => x !== i)); return; }
                  /* 서버: 대표 사진은 하루 최대 3장(core/note_activities.py). 대표 사진이 3장을 넘게 되면 더 고르지 않는다 */
                  const covers = new Set([...picked, i].map((x) => coverOf(acts[x])).filter(Boolean));
                  if (covers.size > MAX_COVERS || picked.length >= 6) { setLimit(true); return; }
                  setLimit(false);
                  setPicked((v) => [...v, i]);
                };
                /* 고른 활동은 사진과 문장을 다 보여 준다(문장이 모든 아이 알림장에 그대로 나간다). 고르지 않은 활동은 한 줄(12/29 성주) */
                return (
                  <section key={a.title + i} className={`card act${on ? " on" : ""}`}>
                    <label className="act-l">
                      <input type="checkbox" aria-label={a.title} checked={on} disabled={working} onChange={toggle} style={{ position: "absolute", opacity: 0, width: 1, height: 1 }} />
                      <ActPhoto url={cover} />
                      <span className="act-b">
                        <span className="hl" style={{ display: "block" }}>{a.title}</span>
                        <span className="cap" style={{ display: "block" }}>사진 {a.photo_ids.length}장</span>
                        {editing !== i && <span className={on ? "bd15" : "act-1"} style={on ? { display: "block", marginTop: 6 } : undefined}>{a.text}</span>}
                      </span>
                      <span aria-hidden="true" className="act-c">{on && <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"><path d="M20 6 9 17l-5-5" /></svg>}</span>
                    </label>
                    {waitFace && <Link to="/teacher/photos/faces?return=notes" state={{ from: `${loc.pathname}${loc.search}`, photoFaceEntry: "push" }} onClick={leaveForPhotos} className="m" style={{ color: "var(--blue)", fontWeight: 700 }}>얼굴 확인 뒤 대표로 써요 ›</Link>}
                    {on && !working && editing !== i && <button type="button" className="btn gray sm" onClick={() => setEditing(i)} style={{ alignSelf: "flex-start" }}>{I_PEN} 문장 고치기</button>}
                    {on && (editing === i ? (
                      <>
                        <EditField label={`${a.title} 문장`} max={500} soft value={a.text} onChange={(t) => setActs((v) => v.map((x, j) => (j === i ? { ...x, text: t } : x)))} />
                        <div className="row" style={{ justifyContent: "flex-end" }}><button type="button" className={`btn sm${!a.text.trim() || lenOf(a.text) > 500 ? " off" : ""}`} onClick={() => setEditing(null)} disabled={!a.text.trim() || lenOf(a.text) > 500}>다 고쳤어요</button></div>
                      </>
                    ) : (
                      <>
                        {a.check_note && <AiLine who={AGENT.photo}>{a.check_note}</AiLine>}
                      </>
                    ))}
                  </section>
                );
              })}
            </div>
            {/* 서버(runner.py): 고른 활동 문장을 줄바꿈으로 이어 모든 아이 알림장의 '오늘 하루'에 그대로 넣는다 */}
            <p className="cap" style={{ padding: "0 4px" }}>고른 활동 문장은 모든 아이 알림장의 '오늘 하루'에 똑같이 들어가요. 아이별 이야기는 관찰 기록으로 따로 써요.</p>
          </>
        )}
      </main>
      {/* 초안을 쓰는 중·실패는 위 카드가 알려 준다 */}
      {!inputId && <div className="bbar">
        {hint && <p className="why" role="status">{hint}</p>}
        <button type="button" className="b1" disabled={working || !canCreate} onClick={() => { setErr(""); create.mutate(); }}>
          {working ? "초안 만드는 중" : redoInput ? "기존 자료로 초안 다시 만들기" : manualOpen ? "직접 쓴 활동으로 초안 만들기" : picked.length > 1 ? `활동 ${picked.length}개로 초안 만들기` : "이 활동으로 초안 만들기"}
        </button>
      </div>}
    </>
  );
}

/** 활동 후보 대표 사진: 고른 활동은 카드 폭 가득, 고르지 않은 활동은 작은 칸(크기는 v2.css .act) */
function ActPhoto({ url }: { url?: string }) {
  const src = usePhotoUrl(url ?? "").data;
  return <span className="act-p">{src && <img src={src} alt="" />}</span>;
}

/* ③ 초안 만드는 중: GET /daily-notes/drafts/{input_id}를 1.5초마다 본다 */
function DraftProgress({ inputId, onGone }: { inputId: string; onGone: () => void }) {
  const cls = useClassId();
  const { today } = thisWeek();
  const qc = useQueryClient();
  const nav = useNavigate();
  const kids = useKids().data?.length ?? 0;
  const [startedAt] = useState(() => Date.now()); /* 다시 만들 때 지난번 '끝남'을 캐시에서 읽지 않게 */
  const job = useQuery({ queryKey: ["v2-draft", inputId, startedAt], queryFn: () => api<{ draft_status: string; error?: { message?: string } | null }>(`/api/v1/daily-notes/drafts/${inputId}`), refetchInterval: (q) => (q.state.data?.draft_status === "succeeded" || q.state.data?.draft_status === "failed" ? false : 1500) });
  const retry = useMutation({
    mutationFn: () => api<DraftJob>(`/api/v1/daily-notes/drafts/${inputId}/regenerate`, { method: "POST" }),
    onSuccess: (result) => qc.setQueryData(["v2-draft", inputId, startedAt], result),
  });
  const st = job.data?.draft_status;
  const gone = job.error instanceof ApiError && job.error.status === 404;
  useEffect(() => {
    if (!gone) return;
    clearInputId(cls, today);
    try { sessionStorage.removeItem(pendingDraftKey(cls, today)); } catch { /* 저장소를 쓸 수 없으면 부모 상태만 초기화한다. */ }
    onGone();
  }, [gone, cls, today, onGone]);
  useEffect(() => {
    if (st !== "succeeded") return;
    let current = true;
    void qc.invalidateQueries({ queryKey: notesQueryOptions(cls, today).queryKey }).then(() => {
      if (!current) return;
      try { sessionStorage.removeItem(pendingDraftKey(cls, today)); } catch { /* 다음 조회에서 완료 상태를 다시 읽는다. */ }
      nav("/teacher/notes/check", { replace: true });
    });
    return () => { current = false; };
  }, [st, cls, today, qc, nav]);
  if (gone) return <AiLine who={AGENT.note}>이전 초안이 없어져서 처음부터 다시 만들어요.</AiLine>;
  if (st === "failed" || job.isError) return (
    <section className="card">
      <AiLine who={AGENT.note} tone="warn">{job.data?.error?.message ?? "초안을 준비하지 못했어요."}{st === "failed" && " 다시 시도해 주세요."}</AiLine>
      <button type="button" className="btn" disabled={retry.isPending || job.isFetching} onClick={st === "failed" ? () => retry.mutate() : () => void job.refetch()}>
        {retry.isPending ? "다시 요청하는 중" : st === "failed" ? "초안 만들기 다시 시도" : "진행 상태 다시 확인"}
      </button>
      {retry.isError && <Fail>다시 시작하지 못했어요. 다시 눌러 주세요.</Fail>}
    </section>
  );
  return <OnState mood="working" status title={`${AGENT.note}가 ${kids ? `${kids}명` : "아이별"} 초안을 쓰고 있어요`} sub="다 쓰면 확인할 곳을 보여 드려요. 다른 화면에 다녀와도 돼요." />;
}

export function SendPreview({ notes }: { notes: TodayNote[] }) {
  const cls = useClassId();
  const { today } = thisWeek();
  const nav = useNavigate();
  const toast = useToast();
  const lock = useRef(false); /* 두 번 눌려도 한 번만 보낸다 */
  const qc = useQueryClient();
  const kids = useKids().data ?? [];
  const queryKey = notesQueryOptions(cls, today).queryKey;
  const [err, setErr] = useState("");
  const [editing, setEditing] = useState<{ noteId: string; values: string[]; version: number | undefined } | null>(null);
  const [editErr, setEditErr] = useState("");
  const save = useMutation({
    mutationFn: ({ note, values, version }: { note: TodayNote; values: string[]; version: number | undefined }) =>
      api<{ note: TodayNote }>(`/api/v1/daily-notes/${note.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          version,
          confirm: true,
          content: { items: note.content.items.map(({ key, label, source }, index) =>
            ({ key, label, source, value: values[index].trim() })) },
        }),
      }),
    onSuccess: ({ note }) => {
      qc.setQueryData<NotePage>(queryKey, replaceNote(note));
      setEditing(null);
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409) {
        setEditing(null);
        void qc.invalidateQueries({ queryKey });
      }
      setEditErr(error instanceof ApiError && error.status === 409
        ? "알림장이 바뀌었어요. 최신 내용을 확인하고 다시 고쳐 주세요."
        : "고친 내용을 저장하지 못했어요. 다시 눌러 주세요.");
    },
  });
  const [ask, setAsk] = useState<TodayNote[] | null>(null);
  const count = notes.length;
  const send = useMutation({
    onMutate: () => setErr(""),
    /* seen: 확인 창을 열 때 본 알림장. 창을 연 사이 바뀌었으면 보내지 않는다 */
    mutationFn: async (seen: TodayNote[]) => {
      const latest = await fetchNotes(cls, today);
      const previewedVersions = new Map(seen.map((n) => [n.id, n.version]));
      if (latest.length !== seen.length || latest.some((n) =>
        !previewedVersions.has(n.id) || previewedVersions.get(n.id) !== n.version || n.open_checks.length > 0 || n.status !== "ready"
      )) {
        throw new Error("알림장이 바뀌었거나 확인하지 않은 초안이 있어요. 모두 확인한 뒤 다시 보내 주세요.");
      }
      const result = await api<{ sent_count: number }>("/api/v1/daily-notes/send", {
        method: "POST",
        body: JSON.stringify({ classroom_id: cls, note_date: today }),
      });
      if (!result.sent_count) throw new Error("보낸 알림장이 없어요. 최신 상태를 확인해 주세요.");
      return result.sent_count;
    },
    onSuccess: (sentCount) => {
      /* 여기서 바로 다시 읽으면 이 화면이 먼저 '보낸 알림장'으로 옮겨 몇 명에게 보냈는지가 사라진다. 옮긴 화면이 새로 읽는다.
         확인 창은 닫지 않고 화면째 옮긴다(useSheetBack: 닫으며 뒤로 가면 옮기던 것이 취소된다) */
      void qc.invalidateQueries({ queryKey, refetchType: "none" });
      void qc.invalidateQueries({ queryKey: ["v2-inbox", "note-batches", "needs_review"] });
      void qc.invalidateQueries({ queryKey: ["v2-sum-notes"] });
      void qc.invalidateQueries({ queryKey: ["cards"] });
      toast({ kind: "ok", title: `${sentCount}명에게 알림장을 보냈어요` });
      nav(`/teacher/notes/history?date=${today}`, { replace: true, state: { sentCount } });
    },
    onError: (error) => {
      setAsk(null);
      void qc.invalidateQueries({ queryKey });
      if (error instanceof ApiError && error.code === "NOTE_BATCH_BLOCKED") {
        const blocked = (error.details as { blocked?: { child_id: string; status?: string }[] } | undefined)?.blocked ?? [];
        const missing = blocked.filter((child) => child.status === "missing");
        const names = missing.map((child) => kids.find((kid) => kid.id === child.child_id)?.display_name).filter(Boolean);
        setErr(missing.length
          ? `${names.length === missing.length ? names.join(", ") : `${missing.length}명`}의 초안이 아직 없어요. 초안 상태를 다시 확인해 주세요.`
          : "아직 보낼 수 없는 알림장이 있어요. 초안 작성이 끝났는지와 남은 확인 항목을 다시 살펴봐 주세요.");
        return;
      }
      setErr(error instanceof Error && !(error instanceof ApiError) ? error.message : "보내지 못했어요. 알림장을 살펴보고 다시 보내 주세요.");
    },
  });
  const common = sharedNote(notes);
  const orderedNotes = sortChildNotes(notes, Object.fromEntries(kids.map((kid) => [kid.id, kid.display_name])),
    (note) => hasPersonalDiff(note, common));
  return (
    <section className="col" aria-label="보내기 전 미리보기" style={{ gap: 12 }}>
      {common && (common.content.items.length > 0 || notes.some((n) => n.photos?.length)) ? <CommonNote note={common} notes={notes} /> :
        <p className="cap">가정별 내용은 아래에서 확인할 수 있어요.</p>}
      <details className="card">
        <summary className="sh" style={{ cursor: "pointer" }}><span className="hl">아이별 내용 보기 · {notes.length}명</span></summary>
        {orderedNotes.map((note) => {
          const name = kids.find((kid) => kid.id === note.child_id)?.display_name ?? "아이";
          const differences = noteDifferences(note, common);
          const isEditing = editing?.noteId === note.id;
          return (
            <details key={note.id}>
              <summary className="t" style={{ paddingBlock: 8, cursor: "pointer" }}>{name}</summary>
              <div className="col" style={{ gap: 8 }}>
                {isEditing ? (
                  <>
                    {note.content.items.map((line, index) => (
                      <EditField key={`${line.key}-${index}`} label={line.label} max={2000} value={editing.values[index] ?? ""}
                        onChange={(value) => setEditing({ ...editing, values: editing.values.map((item, at) => at === index ? value : item) })} />
                    ))}
                    <div className="row" style={{ gap: 8 }}>
                      <button type="button" className="btn gray sm" disabled={save.isPending} onClick={() => { setEditing(null); setEditErr(""); }}>취소</button>
                      <button type="button" className="btn sm" disabled={save.isPending || editing.values.some((value) => !value.trim())}
                        onClick={() => { setEditErr(""); save.mutate({ note, values: editing.values, version: editing.version }); }}>고친 내용 저장</button>
                    </div>
                  </>
                ) : (
                  <>
                    {differences.content.items.length || differences.photos?.length ? <NotePreview note={differences} /> :
                      <p className="cap">공통 내용만 들어 있어요.</p>}
                    <button type="button" className="btn gray sm" disabled={!!editing || send.isPending}
                      onClick={() => { setEditErr(""); setEditing({ noteId: note.id, values: note.content.items.map((line) => line.value), version: note.version }); }}>내용 고치기</button>
                  </>
                )}
              </div>
            </details>
          );
        })}
      </details>
      {editErr && <Fail>{editErr}</Fail>}
      <div className="bbar">
        <button type="button" className="b1" disabled={send.isPending || !!editing || !count || notes.some((n) => n.status !== "ready")} onClick={() => { setErr(""); setAsk(notes); }}>
          {send.isPending ? "보내는 중" : `${count}명에게 보내기`}
        </button>
        {err && <Fail>{err}</Fail>}
      </div>
      {ask && <SendAsk notes={ask} busy={send.isPending} onClose={() => { if (!send.isPending) setAsk(null); }} onSend={() => { if (lock.current) return; lock.current = true; send.mutate(ask, { onSettled: () => { lock.current = false; } }); }} />}
    </section>
  );
}

/** 보내기 전 확인. 여러 가정에 나가고 거둘 수 없어서 한 번 더 묻는다(#740). 무엇이 나가는지 대표 사진과 공통 글을 함께 보여 준다(12/29 성주) */
function SendAsk({ notes, busy, onClose, onSend }: { notes: TodayNote[]; busy: boolean; onClose: () => void; onSend: () => void }) {
  const count = notes.length;
  const lines = sharedNote(notes)?.content.items ?? [];
  const day = lines.find((l) => l.key === "day")?.value;
  const supplies = lines.find((l) => l.key === "supplies")?.value;
  const photo = notes.flatMap((n) => n.photos ?? [])[0];
  const got = photo ? notes.filter((n) => n.photos?.some((p) => p.photo_id === photo.photo_id)).length : 0;
  const src = usePhotoUrl(photo?.file_url ?? "").data;
  return (
    <Sheet label="알림장 보내기 확인" onClose={onClose}>
      <p className="hl dp num" style={{ fontSize: 22, lineHeight: "30px" }}>{count}명에게 보낼까요?</p>
      {(day || supplies || photo) && (
        <section className="card snd">
          {src && <img src={src} alt="대표 사진" />}
          <div className="f1" style={{ minWidth: 0 }}>
            <p className="npart-k">모든 가정에 같이 가는 내용</p>
            {day && <p className="snd-d">{day}</p>}
            {supplies && <p className="fn snd-1">준비물: {supplies}</p>}
            {got > 0 && got < count && <p className="fn num">사진은 {got}명에게만 가요</p>}
          </div>
        </section>
      )}
      <p className="fn">아이별 이야기와 보호자 요청은 그 아이 보호자에게만 보여요. 보낸 알림장은 거둘 수 없어요.</p>
      <div className="row" style={{ gap: 8 }}><button type="button" className="btn gray" style={{ height: 52, flex: 1 }} disabled={busy} onClick={onClose}>취소하기</button><button type="button" className="b1" style={{ flex: 2 }} disabled={busy} onClick={onSend}>{busy ? "보내는 중" : `${count}명에게 보내기`}</button></div>
    </Sheet>
  );
}

/* 이전 주소를 열어도 오늘 보낸 알림장으로 연결한다. */
export function SentV2() {
  const notes = useTodayNotes();
  const { today } = thisWeek();
  if (notes.isLoading) return <NotesHeader />;
  if (notes.isError && !notes.data) return <NotesLoadError onRetry={() => void notes.refetch()} />;
  return <Navigate to={notes.data?.some((n) => n.status === "sent") ? `/teacher/notes/history?date=${today}` : "/teacher/notes"} replace />;
}

function Stat({ n, unit, label }: { n: number; unit: string; label: string }) {
  return (
    <div className="f1" style={{ textAlign: "center", padding: "6px 2px 2px" }}>
      <p className="num" style={{ fontFamily: "var(--disp)", fontSize: 24, fontWeight: 700, lineHeight: 1.1, color: n ? "var(--ink)" : "var(--ink3)" }}>{n}<span style={{ fontSize: 14, marginLeft: 2 }}>{unit}</span></p>
      <p className="cap" style={{ marginTop: 4 }}>{label}</p>
    </div>
  );
}
