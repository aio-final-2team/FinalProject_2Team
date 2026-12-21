import { useEffect, useMemo, useState } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { clearInputId, loadInputId, saveInputId } from "@/api/notes";
import { useCareRequests } from "@/api/care";
import { usePhotoUrl } from "@/api/feed";
import { useSession } from "@/app/session";
import { Back, Chev } from "./Icons";
import { Empty } from "./InboxV2";
import { AiLine, dayLong, EditField, thisWeek, useClassId, useKids } from "./media";
import { COMMON_KEYS, KidNoteRows, NotePreview, type Note } from "./SentNotesV2";

/**
 * 오늘 알림장 흐름(v2, 캔버스 V2T05Source → V2T06Activity → 초안 → V2T07Check → V2T08Send → V2T05Sent).
 * /teacher/notes 하나가 오늘 상태를 보고 단계를 고른다:
 *   보낸 알림장이 있으면 '보낸 뒤', 초안이 있으면 '확인', 초안을 만드는 중이면 '초안', 아니면 '자료 → 활동'.
 * API: daily-notes(목록), classrooms/{id}/class-photos·records, care-requests, note-activities/suggest, daily-notes/drafts(+/{id}), daily-notes/send.
 * 팀 API에 없는 마감 시각·읽음·되돌리기는 쓰지 않는다.
 */
export type TodayNote = { id: string; child_id: string; input_id?: string | null; status: Note["status"]; version: number; sent_at?: string | null; open_checks: { id: string }[]; content: { items: { key: string; label: string; value: string; source?: unknown }[] }; photos?: { photo_id: string; file_url: string; caption?: string | null }[]; replies?: Note["replies"] };
type Activity = { title: string; text: string; photo_ids: string[]; cover_photo_id: string | null; sources: string[]; confirmed: boolean; check_note?: string | null };
type Photo = { id: string; file_url: string };

const TICK = <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg>;
const STEP_NAMES = ["자료", "활동", "초안", "확인", "보냄"];
/** 알림장 다섯 단계. at = 지금 단계(0~4), 5면 모두 끝 */
export function NoteSteps({ at }: { at: number }) {
  return (
    <div className="steps" aria-label="알림장 단계">
      <span className="fill" style={{ width: `${Math.min(at, 4) * 20}%` }} />
      {STEP_NAMES.map((n, i) => <div key={n} className={i < at ? "d" : i === at ? "c" : ""}><i>{i < at ? TICK : null}</i>{n}</div>)}
    </div>
  );
}

export const useTodayNotes = () => {
  const cls = useClassId();
  const { today } = thisWeek();
  return useQuery({ queryKey: ["v2-today-notes", cls, today], queryFn: () => api<{ items: TodayNote[] }>(`/api/v1/daily-notes?date=${today}&classroom_id=${cls}&size=100`).then((r) => r.items) });
};

export function NotesHeader({ sub, back }: { sub?: string; back?: { to: string; label: string } }) {
  const name = useSession().user?.classrooms?.[0]?.name ?? "우리 반";
  const kids = useKids().data?.length;
  return <header className="hd"><div className="f1">{back && <Link to={back.to} className="back"><Back />{back.label}</Link>}<h1>오늘 알림장</h1><p className="sub num">{sub ?? (kids ? `${name} ${kids}명` : name)}</p></div><div className="acts">{/* 쓰는 중에도 어제 보낸 알림장·답장을 볼 수 있게(12/21) */}<Link to="/teacher/notes/past" className="btn gray sm">보낸 알림장</Link></div></header>;
}


/** /teacher/notes */
export default function NotesFlowV2() {
  const cls = useClassId();
  const { today } = thisWeek();
  const notes = useTodayNotes();
  const [job, setJob] = useState<string | null>(null);
  const [step, setStep] = useState<"source" | "activity">("source");
  const [params, setParams] = useSearchParams();
  if (notes.isLoading) return <NotesHeader />;
  if (notes.isError && !notes.data) return <NotesLoadError onRetry={() => void notes.refetch()} />;
  const list = notes.data ?? [];
  if (list.some((n) => n.status === "sent")) return <Navigate to="/teacher/notes/sent" replace />;
  const activeJob = job ?? (list.length ? null : loadInputId(cls, today));
  if (activeJob) return <DraftProgress inputId={activeJob} onFail={() => {
    setJob(null);
    if (list.length) setParams({ step: "activity" });
    else {
      clearInputId(cls, today);
      setStep("activity");
    }
  }} />;
  /* 확인 단계에서 '활동 고르기'로 돌아온 경우: 보내기 전이면 활동을 다시 골라 초안을 다시 만든다 */
  const redo = list.length ? list.find((n) => n.input_id)?.input_id ?? loadInputId(cls, today) ?? "" : null;
  const want = params.get("step");
  if (redo !== null && want === "source") return <SourceStep redo onNext={() => setParams({ step: "activity" })} />;
  if (redo !== null && want === "activity")
    return <ActivityStep redoInput={redo} onBack={() => setParams({ step: "source" })} onStarted={(id) => { saveInputId(cls, today, id); setParams({}, { replace: true }); setJob(id); }} />;
  if (list.length) return <Navigate to="/teacher/notes/check" replace />;
  return step === "source" ? <SourceStep onNext={() => setStep("activity")} /> : <ActivityStep onBack={() => setStep("source")} onStarted={(id) => { saveInputId(cls, today, id); setJob(id); }} />;
}

function NotesLoadError({ onRetry }: { onRetry: () => void }) {
  return <>
    <NotesHeader />
    <main className="main">
      <Empty title="알림장을 불러오지 못했어요" sub="잠시 뒤 다시 불러와 주세요." />
      <button type="button" className="btn" onClick={onRetry}>다시 불러오기</button>
    </main>
  </>;
}

function useDayPhotos() {
  const cls = useClassId();
  const { today } = thisWeek();
  return useQuery({ queryKey: ["v2-day-photos", cls, today], queryFn: () => api<{ items: Photo[]; blurry: string[] }>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${today}`) });
}
function useDayRecords() {
  const cls = useClassId();
  const { today } = thisWeek();
  return useQuery({ queryKey: ["v2-day-records", cls, today], queryFn: () => api<{ items: { child_id: string; body: string }[] }>(`/api/v1/classrooms/${cls}/records?date=${today}`).then((r) => r.items) });
}


const I_PEN = <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20h9" /><path d="M16.38 3.62a1 1 0 0 1 3 3L7.37 18.64a2 2 0 0 1-.86.5l-2.87.84a.5.5 0 0 1-.62-.62l.84-2.87a2 2 0 0 1 .5-.86z" /></svg>;

/* ① 자료 */
function SourceStep({ onNext, redo }: { onNext: () => void; redo?: boolean }) {
  const photos = useDayPhotos();
  const records = useDayRecords();
  const care = useCareRequests(useClassId());
  const kids = useKids().data ?? [];
  const { today } = thisWeek();
  const items = photos.data?.items ?? [];
  const blurry = photos.data?.blurry?.length ?? 0;
  const [supplies, setSuppliesRaw] = useState(() => loadSup(today));
  const setSupplies = (v: string) => { setSuppliesRaw(v); try { sessionStorage.setItem(SUP_KEY(today), v); } catch { /* 목데이터 */ } };
  const recs = records.data ?? [];
  const recorded = new Set(recs.map((r) => r.child_id));
  const noRec = kids.filter((k) => !recorded.has(k.id));
  const todayCare = (care.data ?? []).filter((c) => (c.created_at ?? c.updated_at).slice(0, 10) === today);
  return (
    <>
      <NotesHeader back={redo ? { to: "/teacher/notes/check", label: "알림장 확인" } : undefined} />
      <main className="main bb">
        <NoteSteps at={0} />
        {items.length > 0 && <AiLine who="사진 AI">{blurry ? `흐린 사진 ${blurry}장을 빼고, ` : ""}오늘 사진 {items.length}장을 모아 두었어요.</AiLine>}
        {/* 숫자 칸 3개(B안, 12/21): 누르는 곳이 아니라 오늘 모인 양만 보여 준다 */}
        <section className="card">
          <div className="sh"><h2>오늘 모인 자료</h2></div>
          <div className="row" style={{ alignItems: "flex-start" }}>
            <Stat n={items.length} unit="장" label="사진" />
            <Stat n={recs.length} unit="개" label={`관찰 기록 · ${recorded.size}명`} />
            <Stat n={todayCare.length} unit="건" label="보호자 요청" />
          </div>
        </section>
        {kids.length > 0 && noRec.length > 0 && (
          <section className="card tight">
            <p className="hl" style={{ fontSize: 15 }}>기록이 없는 아이 {noRec.length}명 <span className="fn" style={{ fontSize: 12 }}>이대로 두면 반 활동 문장만 들어가요.</span></p>
            <p className="fn">{noRec.slice(0, 6).map((k) => k.display_name).join(" · ")}{noRec.length > 6 ? ` 외 ${noRec.length - 6}명` : ""}</p>
            <div className="row" style={{ marginTop: 4 }}><Link to="/teacher/records?return=notes" className="btn gray sm">기록 남기기</Link></div>
          </section>
        )}
        <section className="card" style={{ gap: 8 }}>
              <label htmlFor="note-supplies" className="sh"><h2>준비물</h2><span className="cap">선택</span></label>
              <input id="note-supplies" className="field" maxLength={200} value={supplies} onChange={(e) => setSupplies(e.target.value)} placeholder="예: 내일 체육복, 여벌 옷" style={{ height: 46, padding: "0 12px", borderRadius: 12, font: "inherit", boxShadow: "inset 0 0 0 1px var(--sep)" }} />
              <p className="cap">짧게 적어도 알림장 AI가 보호자에게 보낼 문장으로 다듬어요. 비워 두면 가정통신문에서 내일 준비물만 찾아 넣어요.</p>
            </section>
      </main>
      <div className="bbar">
        {items.length ? <button type="button" className="b1" onClick={onNext}>활동 찾기</button> : <><p className="why">사진을 올리면 사진 AI가 활동을 찾아요.</p><Link to="/teacher/photos" className="b1">반 사진 올리기</Link></>}
      </div>
    </>
  );
}

/* ② 활동 고르기 */
const MAX_COVERS = 3;
/* 준비물(선택, ① 자료에서 입력): 비우면 서버가 다음 등원일의 확정 가정통신문에서 찾아 넣는다(develop review.supplies_lines, 12/17). "없음"이면 줄을 빼고, 쓰면 쓴 대로 */
const SUP_KEY = (d: string) => `yuchion.v2.noteSup.${d}`;
const loadSup = (d: string) => { try { return sessionStorage.getItem(SUP_KEY(d)) ?? ""; } catch { return ""; } };
const PICK_KEY = (d: string) => `yuchion.v2.notePick.${d}`;
const loadPick = (d: string): { acts: Activity[]; picked: number[] } | null => { try { return JSON.parse(sessionStorage.getItem(PICK_KEY(d)) ?? "null"); } catch { return null; } };

function ActivityStep({ onBack, onStarted, redoInput }: { onBack: () => void; onStarted: (inputId: string) => void; redoInput?: string }) {
  const cls = useClassId();
  const { today } = thisWeek();
  const photos = useDayPhotos();
  const records = useDayRecords();
  const usable = useMemo(() => (photos.data?.items ?? []).map((p) => p.id).filter((id) => !(photos.data?.blurry ?? []).includes(id)), [photos.data]);
  const suggest = useMutation({ mutationFn: () => api<{ activities: Activity[] }>(`/api/v1/classrooms/${cls}/note-activities/suggest`, { method: "POST", body: JSON.stringify({ note_date: today, photo_ids: usable, teacher_text: null }) }) });
  const saved = useMemo(() => loadPick(today), [today]);
  const [acts, setActs] = useState<Activity[]>(saved?.acts ?? []);
  const [picked, setPicked] = useState<number[]>(saved?.picked ?? [0]);
  const [editing, setEditing] = useState<number | null>(null);
  const [limit, setLimit] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => {
    if (photos.data && !acts.length && !suggest.data && !suggest.isPending && !suggest.isError) suggest.mutate(undefined, { onSuccess: (r) => setActs(r.activities) });
  }, [photos.data, suggest, acts.length]);
  const create = useMutation({
    mutationFn: () => {
      const supplies = loadSup(today);
      const memo = new Map<string, string[]>();
      for (const r of records.data ?? []) memo.set(r.child_id, [...(memo.get(r.child_id) ?? []), r.body]);
      const items = [...picked].sort((a, b) => a - b).map((i) => acts[i]).map(({ check_note: _c, ...a }) => ({ ...a, text: a.text.trim(), confirmed: true }));
      try { sessionStorage.setItem(PICK_KEY(today), JSON.stringify({ acts, picked })); } catch { /* 다음에 처음부터 고르면 된다 */ }
      const child_memos = [...memo].map(([child_id, m]) => ({ child_id, memo: m.join(" ") }));
      /* 다시 고르기: 같은 입력(input_id)에 새 활동을 넣어 초안을 다시 쓴다. 서버 연결 때 regenerate가 activity_items를 받아야 한다(보고서 '서버 연결 때 필요한 것') */
      if (redoInput) return api<{ input_id: string }>(`/api/v1/daily-notes/drafts/${redoInput}/regenerate`, { method: "POST", body: JSON.stringify({ activity_items: items, child_memos, supplies: supplies.trim() }) }).then((r) => ({ input_id: r.input_id ?? redoInput }));
      return api<{ input_id: string }>("/api/v1/daily-notes/drafts", { method: "POST", body: JSON.stringify({ classroom_id: cls, note_date: today, activities: null, activity_items: items, supplies: supplies.trim(), child_memos }) });
    },
    onSuccess: (r) => onStarted(r.input_id),
    onError: () => setErr("초안 만들기를 시작하지 못했어요. 잠시 뒤 다시 눌러 주세요."),
  });
  const photoOf = (id: string | null) => (photos.data?.items ?? []).find((p) => p.id === id)?.file_url;
  return (
    <>
      <header className="hd sm"><div className="f1"><button type="button" className="back" onClick={onBack}><Back />알림장 자료</button><h1>활동 고르기</h1></div></header>
      <main className="main bb">
        <NoteSteps at={1} />
        {suggest.isPending && <AiLine who="사진 AI">오늘 사진으로 활동 후보를 찾고 있어요.</AiLine>}
        {suggest.isError && <AiLine who="사진 AI" tone="warn">활동 후보를 찾지 못했어요. 잠시 뒤 다시 열어 주세요.</AiLine>}
        {acts.length > 0 && (() => {
          /* 서버 문구가 아니라 suggest 응답(activities·사진)으로 만든 안내(가안) */
          const used = new Set(acts.flatMap((a) => a.photo_ids));
          const left = usable.filter((id) => !used.has(id)).length;
          const recN = records.data?.length ?? 0;
          return <AiLine who="사진 AI">오늘 사진 {usable.length}장{recN ? `과 관찰 기록 ${recN}개를` : "을"} 보고 반 활동 후보 {acts.length}개를 만들었어요. 활동마다 알림장에 넣을 문장과 대표 사진을 골라 두었어요.{left ? ` 맞는 활동이 없는 사진 ${left}장은 뺐어요.` : ""}</AiLine>;
        })()}
        {acts.length > 0 && (
          <>
            <div className="sh" style={{ padding: "4px 4px 0" }}><h2>활동 후보 {acts.length}개</h2><span className="cap">{picked.length}개 고름</span></div>
            <div style={{ display: "grid", gap: 10 }}>
              {acts.map((a, i) => {
                const on = picked.includes(i);
                const cover = photoOf(a.cover_photo_id);
                const toggle = () => {
                  if (on) { setLimit(false); setPicked((v) => v.filter((x) => x !== i)); return; }
                  /* 서버: 대표 사진은 하루 최대 3장(core/note_activities.py). 대표 사진이 3장을 넘게 되면 더 고르지 않는다 */
                  const covers = new Set([...picked, i].map((x) => acts[x]?.cover_photo_id).filter(Boolean));
                  if (covers.size > MAX_COVERS) { setLimit(true); return; }
                  setLimit(false);
                  setPicked((v) => [...v, i]);
                };
                return (
                  <section key={a.title + i} className="card" style={{ position: "relative", padding: 12, gap: 10, boxShadow: on ? "inset 0 0 0 2px var(--blue), var(--shadow)" : undefined, transition: "box-shadow .15s ease" }}>
                    <label className="row" style={{ gap: 12, cursor: "pointer", alignItems: "flex-start" }}>
                      <input type="checkbox" aria-label={a.title} checked={on} onChange={toggle} style={{ position: "absolute", opacity: 0, width: 1, height: 1 }} />
                      {cover ? <ThumbFit url={cover} /> : <span style={{ width: 96, height: 72, borderRadius: 10, background: "var(--fill2)", flex: "none" }} />}
                      <span className="f1" style={{ minWidth: 0 }}>
                        <span className="t" style={{ display: "block", fontWeight: 700 }}>{a.title}</span>
                        <span className="m" style={{ display: "block", marginTop: 2 }}>사진 {a.photo_ids.length}장</span>
                        {editing !== i && <span className="m" style={{ display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden", marginTop: 4, color: "var(--ink2)" }}>{a.text}</span>}
                        {on && editing !== i && <button type="button" onClick={(e) => { e.preventDefault(); setEditing(i); }} style={{ marginTop: 6, color: "var(--blue)", fontWeight: 700, fontSize: 14, display: "inline-flex", alignItems: "center", gap: 4 }}>{I_PEN} 문장 고치기</button>}
                      </span>
                      <span aria-hidden="true" style={{ width: 24, height: 24, borderRadius: 12, flex: "none", display: "grid", placeItems: "center", background: on ? "var(--blue)" : "transparent", boxShadow: on ? "none" : "inset 0 0 0 2px var(--ink3)", color: "#fff", transition: "background .15s ease" }}>
                        {on && <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"><path d="M20 6 9 17l-5-5" /></svg>}
                      </span>
                    </label>
                    {on && (editing === i ? (
                      <>
                        <EditField label={`${a.title} 문장`} value={a.text} onChange={(t) => setActs((v) => v.map((x, j) => (j === i ? { ...x, text: t } : x)))} />
                        <div className="row" style={{ justifyContent: "flex-end" }}><button type="button" className="btn sm" onClick={() => setEditing(null)} disabled={!a.text.trim()}>다 고쳤어요</button></div>
                      </>
                    ) : (
                      <>
                        {a.check_note && <AiLine who="사진 AI">{a.check_note}</AiLine>}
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
      <div className="bbar">
        <p className="why" role="status">{err || (limit ? `대표 사진은 하루 ${MAX_COVERS}장까지라 활동은 ${MAX_COVERS}개까지 고를 수 있어요.` : picked.length ? "식단은 다음 단계에서 같이 확인해요." : "활동을 한 개 이상 골라 주세요.")}</p>
        <button type="button" className={`b1${picked.length && acts.length && !create.isPending ? "" : " off"}`} disabled={!picked.length || !acts.length || create.isPending || editing !== null} onClick={() => create.mutate()}>
          {redoInput ? "고른 활동으로 초안 다시 만들기" : picked.length > 1 ? `활동 ${picked.length}개로 초안 만들기` : "이 활동으로 초안 만들기"}
        </button>
      </div>
    </>
  );
}

/** 활동 후보 사진: 잘리지 않게 칸 안에 통째로(세로·가로 사진이 섞여 있다) */
function ThumbFit({ url }: { url: string }) {
  const src = usePhotoUrl(url).data;
  return <span style={{ width: 96, height: 72, borderRadius: 10, background: "var(--fill)", flex: "none", overflow: "hidden", display: "grid", placeItems: "center" }}>{src && <img src={src} alt="" style={{ maxWidth: "100%", maxHeight: "100%", objectFit: "contain" }} />}</span>;
}

/* ③ 초안 만드는 중: GET /daily-notes/drafts/{input_id}를 1.5초마다 본다 */
function DraftProgress({ inputId, onFail }: { inputId: string; onFail: () => void }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const kids = useKids().data?.length ?? 0;
  const [startedAt] = useState(() => Date.now()); /* 다시 만들 때 지난번 '끝남'을 캐시에서 읽지 않게 */
  const job = useQuery({ queryKey: ["v2-draft", inputId, startedAt], queryFn: () => api<{ draft_status: string; error?: { message?: string } | null }>(`/api/v1/daily-notes/drafts/${inputId}`), refetchInterval: (q) => (q.state.data?.draft_status === "succeeded" || q.state.data?.draft_status === "failed" ? false : 1500) });
  const st = job.data?.draft_status;
  useEffect(() => {
    if (st !== "succeeded") return;
    void qc.invalidateQueries({ queryKey: ["v2-today-notes"] }).then(() => nav("/teacher/notes/check", { replace: true }));
  }, [st, qc, nav]);
  return (
    <>
      <NotesHeader />
      <main className="main">
        <NoteSteps at={2} />
        {st === "failed" ? (
          <>
            <AiLine who="알림장 AI" tone="warn">초안을 다 쓰지 못했어요. 활동을 다시 골라 주세요.</AiLine>
            <button type="button" className="b1" onClick={onFail}>활동 다시 고르기</button>
          </>
        ) : (
          <>
            <AiLine who="알림장 AI">{kids ? `${kids}명` : "아이별"} 초안을 쓰고 있어요. 다 쓰면 확인할 곳을 골라 보여 드려요.</AiLine>
            <section className="card" aria-busy="true">
              {[0, 1, 2].map((i) => <div key={i} style={{ height: 14, borderRadius: 7, background: "var(--fill)", width: `${90 - i * 18}%` }} />)}
            </section>
          </>
        )}
      </main>
    </>
  );
}

/* ⑤ 보내기 확인 시트(V2T08Send). 확인 화면 아래 버튼에서 연다 */
export function SendSheet({ notes, onClose }: { notes: TodayNote[]; onClose: () => void }) {
  const cls = useClassId();
  const { today } = thisWeek();
  const nav = useNavigate();
  const qc = useQueryClient();
  const [err, setErr] = useState("");
  const send = useMutation({
    onMutate: () => setErr(""),
    mutationFn: async () => {
      // 검사에 통과한 draft도 서버에서 ready로 확인한 뒤에만 보낼 수 있다.
      const latest = await api<{ items: TodayNote[] }>(`/api/v1/daily-notes?date=${today}&classroom_id=${cls}&size=100`);
      const previewedVersions = new Map(notes.map((n) => [n.id, n.version]));
      if (latest.items.length !== notes.length || latest.items.some((n) =>
        previewedVersions.get(n.id) !== n.version || n.open_checks.length > 0 || n.status === "needs_check"
      )) {
        throw new Error("note batch changed");
      }
      for (const note of latest.items.filter((n) => n.status === "draft")) {
        await api(`/api/v1/daily-notes/${note.id}`, {
          method: "PATCH",
          body: JSON.stringify({ version: note.version, confirm: true }),
        });
      }
      const result = await api<{ sent_count: number }>("/api/v1/daily-notes/send", {
        method: "POST",
        body: JSON.stringify({ classroom_id: cls, note_date: today }),
      });
      if (!result.sent_count && latest.items.some((n) => n.status !== "sent")) throw new Error("no notes sent");
    },
    onSuccess: async () => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["v2-today-notes", cls, today] }),
        qc.invalidateQueries({ queryKey: ["v2-notes", cls, today] }),
        qc.invalidateQueries({ queryKey: ["v2-sent-one", cls, today] }),
      ]);
      nav("/teacher/notes/sent", { replace: true });
    },
    onError: () => {
      void qc.invalidateQueries({ queryKey: ["v2-today-notes", cls, today] });
      setErr("보내지 못했어요. 계속 확인하기를 눌러 알림장을 다시 살펴봐 주세요.");
    },
  });
  /* 보내기 전 최종 모습(12/04 결정 + 12/21): 모든 가정이 받는 공통 알림장 한 장만. 아이별 내용은 ④ 확인에서 AI가 걸러 냈고, 보낸 뒤 '보낸 알림장'에서 아이별로 본다 */
  const first = notes[0];
  const common = first ? { ...first, content: { items: first.content.items.filter((l) => COMMON_KEYS.includes(l.key)) } } : null;
  const src = (l: { source?: unknown }) => (l.source as { type?: string } | undefined)?.type;
  const story = notes.filter((x) => x.content.items.some((l) => !COMMON_KEYS.includes(l.key) && src(l) !== "request")).length;
  const req = notes.filter((x) => x.content.items.some((l) => src(l) === "request")).length;
  return (
    <>
      <div className="scrim" onClick={send.isPending ? undefined : onClose} />
      <div className="sheet" role="dialog" aria-label="알림장 보내기" style={{ maxHeight: "92%", overflowY: "auto" }}>
        <span className="grab" />
        <p className="hl dp" style={{ fontSize: 22 }}>{notes.length}명에게 보낼까요?</p>
        <p className="hl" style={{ fontSize: 15 }}>모든 가정이 받는 알림장</p>
        {common && <NotePreview note={common} day={today} />}
        <p className="cap">{[story && `아이별 이야기 ${story}명`, req && `보호자 요청 결과 ${req}명`].filter(Boolean).join(", ") || "아이별 내용"}은 그 아이 보호자에게만 보여요.</p>
        {err && <p className="cap" style={{ color: "var(--ink)" }}>{err}</p>}
        <div className="row" style={{ gap: 8 }}>
          <button type="button" className="btn gray" style={{ height: 52, flex: 1 }} disabled={send.isPending} onClick={onClose}>계속 확인하기</button>
          <button type="button" className={`b1${send.isPending ? " off" : ""}`} style={{ flex: 1.4 }} disabled={send.isPending} onClick={() => send.mutate()}>{notes.length}명에게 보내기</button>
        </div>
      </div>
    </>
  );
}

/* ⑥ 보낸 뒤(V2T05Sent) /teacher/notes/sent */
export function SentV2() {
  const notes = useTodayNotes();
  const { today } = thisWeek();
  const [open, setOpen] = useState(true);
  if (notes.isLoading) return <NotesHeader />;
  if (notes.isError && !notes.data) return <NotesLoadError onRetry={() => void notes.refetch()} />;
  const sent = (notes.data ?? []).filter((n) => n.status === "sent");
  if (!sent.length) return <Navigate to="/teacher/notes" replace />;
  const replies = sent.reduce((a, n) => a + (n.replies?.length ?? 0), 0);
  const rows = [...sent].sort((x, y) => (y.replies?.length ?? 0) - (x.replies?.length ?? 0)); /* 답장 온 아이 먼저 */
  return (
    <>
      <NotesHeader sub={dayLong(today)} />
      <main className="main">
        <NoteSteps at={5} />
        {/* 12/21 성주 시안: 가운데 온 캐릭터 + 체크, 보낸 결과 한 줄, 아이별 알림장 접기 */}
        <section className="card" style={{ alignItems: "center", textAlign: "center", padding: "24px 20px", gap: 8 }}>
          <span style={{ position: "relative", width: 72, height: 72 }}>
            <img src="/v2/on.svg" alt="" style={{ width: 72, height: 72 }} />
            <span aria-hidden style={{ position: "absolute", right: -6, bottom: -6, width: 30, height: 30, borderRadius: "50%", background: "var(--blue)", color: "#fff", display: "grid", placeItems: "center", boxShadow: "0 0 0 3px var(--card)" }}><span style={{ transform: "scale(1.4)", display: "grid" }}>{TICK}</span></span>
          </span>
          <p className="hl dp" style={{ fontSize: 21, marginTop: 6 }}>알림장을 가정에 보냈어요</p>
          <p className="cap" style={{ fontSize: 14 }}>보낸 알림장에서 언제든 다시 볼 수 있어요.{replies ? ` 보호자 답장 ${replies}개가 왔어요.` : ""}</p>
        </section>
        <section className="card flush">
          <button type="button" className="li" aria-expanded={open} onClick={() => setOpen((v) => !v)} style={{ width: "100%", textAlign: "left" }}>
            <div className="f1"><p className="t">보낸 알림장 {sent.length}명 보기</p></div>
            <span className="chev" style={{ transform: open ? "rotate(90deg)" : undefined }}><Chev /></span>
          </button>
          {open && <div className="list"><KidNoteRows list={rows.map((n) => ({ ...n, note_date: today, sent_at: n.sent_at ?? null, replies: n.replies ?? [] }))} date={today} inline /* 보낸 직후엔 이 자리에서만 간단히, 보낸 알림장 화면으로 안 넘김(12/21) */ /></div>}
        </section>
      </main>
    </>
  );
}

function Stat({ n, unit, label }: { n: number; unit: string; label: string }) {
  return (
    <div className="f1" style={{ textAlign: "center", padding: "6px 2px 2px" }}>
      <p className="num" style={{ fontFamily: "var(--disp)", fontSize: 24, fontWeight: 700, lineHeight: 1.1, color: n ? "var(--ink)" : "var(--ink3)" }}>{n}<span style={{ fontSize: 14, marginLeft: 2 }}>{unit}</span></p>
      <p className="cap" style={{ marginTop: 4 }}>{label}</p>
    </div>
  );
}
