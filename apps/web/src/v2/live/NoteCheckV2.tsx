import { LoadFail } from "./OnState";
import { AGENT } from "@/domain/agentNames";
import { useRef, useState } from "react";
import { Navigate, useLocation } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { loadInputId, notesQueryOptions, replaceNote, type NotePage } from "@/api/notes";
import { Chev } from "./Icons";
import { EditField, Face, lenOf, thisWeek, useClassId, useKids } from "./media";
import { NoteSteps, NotesHeader, SendPreview, useTodayNotes, type TodayNote } from "./NotesFlowV2";
import { COMMON_KEYS } from "./SentNotesV2";

/**
 * 오늘 알림장 · ④ 확인(v2, 캔버스 V2T07Check). 12/18 설계 5·6번.
 * 데이터: GET /daily-notes?date&classroom_id (status needs_check, open_checks[], content.items[] NoteLine).
 * 모든 아이의 초안을 접힌 목록에서 골라 읽고 확인한다.
 * 처리: PATCH /daily-notes/{id} — 그대로 확정(resolved_checks + confirm) 또는 고친 문장(content)으로 확정.
 * 모두 선생님이 확인하면 반 전체 미리보기와 일괄 발송 버튼을 보여 준다.
 */
type Check = { id: string; item_key?: string; kind?: string; problem: string; action?: string | null; sentence?: string | null; request_id?: string | null };
type Note = Omit<TodayNote, "open_checks"> & { open_checks: Check[] };

export default function NoteCheckV2() {
  const kids = useKids();
  const q = useTodayNotes();
  const qc = useQueryClient();
  const cls = useClassId();
  const { today } = thisWeek();
  const saving = useRef(false);
  const [pending, setPending] = useState(false);
  const location = useLocation();
  const [pick, setPick] = useState<string | null>(() => (location.state as { noteId?: string } | null)?.noteId ?? null);
  const [edit, setEdit] = useState<string[] | null>(null);
  const [unsaved, setUnsaved] = useState<{ childId: string; body: string } | null>(null); /* 알림장에는 들어갔지만 오늘 기록에 못 남긴 글 */
  const [newMemo, setNewMemo] = useState(""); /* 초안을 못 만든 아이처럼 아이 메모 줄이 없을 때 새로 쓰는 글 */
  const [newSup, setNewSup] = useState(""); /* 통신문에서 준비물을 확인하지 못해 줄이 없을 때 새로 쓰는 글 */
  const [err, setErr] = useState("");
  const [undo, setUndo] = useState<Record<string, true>>({});
  if (q.isLoading) return <NotesHeader />;
  const notes = (q.data ?? []) as Note[];
  const queryKey = notesQueryOptions(cls, today).queryKey;
  if (!q.isError && notes.length === 0) return <Navigate to="/teacher/notes" replace />;
  if (notes.some((n) => n.status === "sent")) return <Navigate to="/teacher/notes/sent" replace />;
  const left = notes.filter((n) => n.status !== "ready");
  const cur = left.find((n) => n.id === pick);
  const recorded = notes.filter((n) => n.content.items.some((line) => line.key === "child")).length;
  const commonOnly = notes.filter((n) => n.content.items.every((line) => COMMON_KEYS.includes(line.key))).length;
  const kid = (id: string) => kids.data?.find((k) => k.id === id);
  const closeEdit = () => { setEdit(null); setNewMemo(""); setNewSup(""); };
  /* 알림장 저장은 그대로 두고, 기록이 실패하면 알려서 다시 남기게 한다 */
  const keepRecord = async (r: { childId: string; body: string }) => {
    try {
      await api(`/api/v1/classrooms/${cls}/records`, { method: "POST", body: JSON.stringify({ child_id: r.childId, body: r.body, note_date: today }) });
      setUnsaved(null);
      void qc.invalidateQueries({ queryKey: ["v2-day-records"] });
    } catch {
      setUnsaved(r);
    }
  };
  const patch = async (n: Note, body: Record<string, unknown>, memo?: string) => {
    if (saving.current) return;
    saving.current = true;
    setPending(true);
    setErr("");
    try {
      const { note } = await api<{ note: Note }>(`/api/v1/daily-notes/${n.id}`, { method: "PATCH", body: JSON.stringify({ version: n.version, resolved_checks: n.open_checks.map((c) => c.id), confirm: true, ...body }) });
      qc.setQueryData<NotePage>(queryKey, replaceNote(note));
      setPick(null);
      closeEdit();
      /* 새로 쓴 아이 글은 오늘 기록에도 남긴다. 그래야 초안을 다시 만들 때 사라지지 않는다(옛 화면과 같음) */
      if (memo) void keepRecord({ childId: n.child_id, body: memo });
      void qc.invalidateQueries({ queryKey });
    } catch (e) {
      /* 그 사이 알림장이 바뀌었으면 새로 받아 온다. 그 밖에 서버가 까닭을 주면 그대로 보인다 */
      setErr(e instanceof ApiError && e.code === "CARD_VERSION_CONFLICT" ? "그 사이 알림장이 바뀌어서 새로 불러왔어요. 내용을 보고 다시 눌러 주세요."
        : e instanceof ApiError && e.status < 500 ? (e.details as { problem?: string } | undefined)?.problem ?? e.message : "저장하지 못했어요. 다시 눌러 주세요.");
      void qc.invalidateQueries({ queryKey });
    } finally {
      saving.current = false;
      setPending(false);
    }
  };
  /* AI가 고칠 문장(sentence)을 낸 확인은 미리 고쳐 둔 채로 보여 준다(12/21). 선생님은 읽고 [확인했어요]만, 원하면 되돌린다 */
  const fixesOf = (n: Note) => n.open_checks.flatMap((c) => {
    if (!c.sentence || c.kind !== "care") return [];
    const targets = n.content.items.flatMap((line, at) => {
      const source = line.source as { type?: string; request_id?: string } | undefined;
      if (c.request_id) return source?.type === "request" && source.request_id === c.request_id ? [at] : [];
      return line.key === c.item_key || source?.type === "request" ? [at] : [];
    });
    return targets.length === 1 ? [{ at: targets[0], c }] : [];
  });
  const shown = (n: Note) => {
    const fx = fixesOf(n).filter((f) => !undo[f.c.id]);
    return n.content.items.map((l, i) => fx.find((f) => f.at === i)?.c.sentence ?? l.value);
  };
  const hasChild = (n: Note) => n.content.items.some((l) => l.key === "child");
  /* 준비물을 봐 달라는 확인이 있는데 줄이 없으면 직접 쓸 칸을 연다 */
  const needsSup = (n: Note) => n.open_checks.some((c) => c.item_key === "supplies") && !n.content.items.some((l) => l.key === "supplies");
  const openEdit = (n: Note) => { closeEdit(); setEdit(shown(n)); };
  /* 고친 줄에 더해, 새로 쓴 아이 메모는 반 공통 줄 바로 뒤에, 준비물은 맨 뒤에 넣는다 */
  const editedItems = (n: Note, vals: string[], memo: string, sup: string) => {
    const lines = n.content.items.map((l, i) => ({ ...l, value: vals[i].trim() }));
    const mine = { type: "teacher_input" as const };
    if (memo.trim() && !hasChild(n)) lines.splice(1, 0, { key: "child", label: "아이 메모", value: memo.trim(), source: mine });
    if (sup.trim() && needsSup(n)) lines.push({ key: "supplies", label: "준비물", value: sup.trim(), source: mine });
    return lines;
  };
  /* 확인할 이유와 할 일은 그 줄 바로 아래에 함께 보인다. 줄이 없는 확인은 맨 아래에 모은다 */
  const why = (list: Check[], line?: string) => list.map((c) => (
    <p key={c.id} className="cap" style={{ color: "var(--ink)" }}>
      {c.sentence && c.kind !== "care" && line?.includes(c.sentence) && line.trim() !== c.sentence.trim() && <>‘{c.sentence}’ </>}<b>{c.problem}</b>{c.action && ` ${c.action}`}
    </p>
  ));
  const total = notes.length;
  const ready = total > 0 && left.length === 0 && !q.isError;
  const checkDetails = cur && (
    <section className="card flush" style={{ padding: "0 16px 16px" }}>
    {(() => {
      const fx = fixesOf(cur); const vals = shown(cur);
      return (
        <>
          {cur.content.items.map((l, i) => {
            const f = fx.find((x) => x.at === i); const fixed = f && !undo[f.c.id];
            return (
              <div key={l.key + i} className="col" style={{ gap: 6, ...(i ? { borderTop: ".5px solid var(--sep)", paddingTop: 10 } : {}) }}>
                <div className="chips"><span className="chip">{l.label}</span>{fixed && <span className="cap" style={{ color: "var(--blue)", fontWeight: 700 }}>{AGENT.note}가 고친 문장</span>}{(l.source as { type?: string })?.type === "document" && l.key === "supplies" && <span className="cap">{AGENT.note}가 {(l.source as { document_title?: string }).document_title?.split(" — ")[0] ?? "가정통신문"}에서 가져왔어요</span>}</div>
                {edit ? (
                  <EditField label={`${l.label} 문장`} max={2000} value={edit[i]} onChange={(t) => setEdit((v) => v!.map((x, j) => (j === i ? t : x)))} />
                ) : (
                  <p className="bd15">{vals[i]}</p>
                )}
                {why(cur.open_checks.filter((c) => c.item_key === l.key && cur.content.items.findIndex((x) => x.key === l.key) === i), l.value)}
                {f && !edit && (
                  <button type="button" className="cap" style={{ alignSelf: "flex-end", color: "var(--blue)", fontWeight: 700 }} onClick={() => setUndo((v) => { const n = { ...v }; if (n[f.c.id]) delete n[f.c.id]; else n[f.c.id] = true; return n; })}>{fixed ? "원래 문장으로" : "AI가 고친 문장으로"}</button>
                )}
              </div>
            );
          })}
          {edit && !hasChild(cur) && (
            <div className="col" style={{ gap: 6, borderTop: ".5px solid var(--sep)", paddingTop: 10 }}>
              <div className="chips"><span className="chip">아이 메모</span><span className="cap">오늘 {kid(cur.child_id)?.display_name ?? "아이"} 이야기를 직접 써 주세요</span></div>
              <EditField label="아이 메모 쓰기" max={500} soft value={newMemo} onChange={setNewMemo} />
            </div>
          )}
          {edit && needsSup(cur) && (
            <div className="col" style={{ gap: 6, borderTop: ".5px solid var(--sep)", paddingTop: 10 }}>
              <div className="chips"><span className="chip">준비물</span><span className="cap">챙길 것이 있으면 직접 써 주세요</span></div>
              <EditField label="준비물 쓰기" max={2000} value={newSup} onChange={setNewSup} />
            </div>
          )}
          {why(cur.open_checks.filter((c) => !cur.content.items.some((l) => l.key === c.item_key)))}
        </>
      );
    })()}
    {err && <p className="cap" style={{ color: "var(--ink)" }}>{err}</p>}
    {edit ? (
      <div className="row" style={{ gap: 8 }}>
        <button type="button" className="btn gray f1" onClick={closeEdit}>취소</button>
        <button type="button" className={`btn pri f1${edit.some((v) => !v.trim()) || lenOf(newMemo) > 500 ? " off" : ""}`} style={{ flex: 2 }} disabled={pending || edit.some((v) => !v.trim()) || lenOf(newMemo) > 500 /* 오늘 기록에도 남겨서 서버 한도가 500자 */} onClick={() => patch(cur, { content: { items: editedItems(cur, edit, newMemo, newSup) } }, !hasChild(cur) ? newMemo.trim() : undefined)}>고친 대로 저장</button>
      </div>
    ) : (
      <div className="row" style={{ gap: 8 }}>
        <button type="button" className="btn gray f1" onClick={() => openEdit(cur)}>{!hasChild(cur) && cur.open_checks.some((c) => c.kind === "draft_failed") ? "아이 이야기 쓰기" : "고치기"}</button>
        <button type="button" className="btn pri f1" style={{ flex: 2 }} disabled={pending} onClick={() => { const v = shown(cur); patch(cur, v.some((x, i) => x !== cur.content.items[i].value) ? { content: { items: cur.content.items.map((l, i) => ({ ...l, value: v[i] })) } } : {}); }}>확인했어요</button>
      </div>
    )}
    </section>
  );
  return (
    <>
      <NotesHeader back={loadInputId(cls, today) || notes.some((note) => note.input_id) ? { to: "/teacher/notes?step=activity", label: "초안 다시 만들기" } : undefined} />
      <main className="main bb">
        <NoteSteps at={3} />
        {unsaved && (
          <section className="card" role="alert">
            <p className="t" style={{ fontWeight: 700 }}>오늘 기록에는 못 남겼어요</p>
            <p className="cap">쓴 글은 알림장에 저장했어요. 오늘 기록에 없으면 초안을 다시 만들 때 이 글이 빠져요.</p>
            <button type="button" className="btn" onClick={() => void keepRecord(unsaved)}>다시 남기기</button>
          </section>
        )}
        {q.isError && <LoadFail title="알림장을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {left.length > 0 && (
          <>
            <h2 className="gt">확인할 알림장 <span className="s-now num">{left.length}명</span></h2>
            <section className="card" aria-labelledby="note-preparation-results">
              <h3 id="note-preparation-results" className="hl">초안 준비 결과</h3>
              <p className="cap" style={{ fontSize: 14, lineHeight: 1.5 }}>
                {recorded ? `아이별 기록을 ${recorded}명 알림장에 반영했어요.` : "아이별 관찰 기록을 반영한 초안이 없어요."} {commonOnly ? `${commonOnly}명은 반 공통 내용만 있어요. ` : ""}아이별 내용을 모두 읽고 확인해 주세요.
              </p>
              <p className="cap num">확인 완료 {notes.length - left.length}명 · 남음 {left.length}명</p>
            </section>
            <section className="card flush" aria-label="아이별 확인 사유"><div className="list">
              {left.map((n) => (
                <div key={n.id}>
                  <button type="button" className="li" aria-expanded={n.id === pick} disabled={pending} style={{ width: "100%", textAlign: "left" }} onClick={() => { setPick(n.id === pick ? null : n.id); closeEdit(); }}>
                    {/* 12/24 QA: 아이 목록을 못 찾으면 물음표가 떴다. 이름을 모르면 빈 동그라미로 둔다 */}
                    <Face name={kid(n.child_id)?.display_name ?? ""} photo={kid(n.child_id)?.profile_photo} size={32} />
                    <div className="f1" style={{ minWidth: 0 }}>
                      <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                        <span className="t">{kid(n.child_id)?.display_name ?? "아이"}</span>
                        {/* 투약·귀가 확인은 시스템이 보호자 요청으로 만든 것이라 초안 검사로 부르지 않는다 */}
                        {n.open_checks[0]?.item_key === "medication" || n.open_checks[0]?.item_key === "pickup"
                          ? <span className="chip">{n.open_checks[0].item_key === "pickup" ? "하원 요청" : "투약 요청"}</span>
                          : n.open_checks.length > 0 ? <span className="chip"><img src="/v2/on.svg" alt="" width="14" height="14" />초안 검사</span> : <span className="chip">초안</span>}
                      </div>
                      {/* 펼치면 까닭이 그 줄 아래에 모두 보이므로 제목 줄에서는 뺀다 */}
                      {(n.id !== pick || n.open_checks.length === 0) && <p className="m" style={{ color: "var(--ink)", marginTop: 4 }}>
                        {n.open_checks[0]?.problem ?? "내용을 읽고 확인해 주세요."}{n.open_checks.length > 1 && <span className="cap"> 외 {n.open_checks.length - 1}건</span>}
                      </p>}
                    </div>
                    <span className="row s-now" style={{ flexShrink: 0, gap: 3, fontSize: 13 }}>
                      {n.id === pick ? "접기" : "확인"}
                      <span className="chev" style={{ transform: n.id === pick ? "rotate(90deg)" : undefined }}><Chev /></span>
                    </span>
                  </button>
                  {n.id === pick && checkDetails}
                </div>
              ))}
            </div></section>
          </>
        )}
        {ready && <p className="cap num" role="status" style={{ fontWeight: 700, padding: "0 4px" }}>선생님이 {total}명 알림장을 모두 확인했어요.</p>}
        {ready && <SendPreview notes={q.data ?? []} />}
      </main>
    </>
  );
}
