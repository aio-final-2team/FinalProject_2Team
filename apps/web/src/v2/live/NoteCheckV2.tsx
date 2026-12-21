import { useRef, useState } from "react";
import { Navigate } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { Chev } from "./Icons";
import { AiLine, EditField, Face, thisWeek, useClassId, useKids } from "./media";
import { Empty } from "./InboxV2";
import { NoteSteps, NotesHeader, SendSheet, useTodayNotes, type TodayNote } from "./NotesFlowV2";

/**
 * 오늘 알림장 · ④ 확인(v2, 캔버스 V2T07Check). 12/18 설계 5·6번.
 * 데이터: GET /daily-notes?date&classroom_id (status needs_check, open_checks[], content.items[] NoteLine).
 * 확인할 아이가 여럿이면 맨 앞 아이만 펼치고 나머지는 한 줄.
 * 처리: PATCH /daily-notes/{id} — 그대로 확정(resolved_checks + confirm) 또는 고친 문장(content)으로 확정.
 * 모두 끝나면 [N명에게 보내기] → 보내기 확인 시트(⑤).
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
  const [pick, setPick] = useState<string | null>(null);
  const [edit, setEdit] = useState<string[] | null>(null);
  const [sheet, setSheet] = useState(false);
  const [err, setErr] = useState("");
  const [undo, setUndo] = useState<Record<string, true>>({});
  if (q.isLoading) return <NotesHeader />;
  const notes = (q.data ?? []) as Note[];
  if (!q.isError && notes.length === 0) return <Navigate to="/teacher/notes" replace />;
  if (notes.some((n) => n.status === "sent")) return <Navigate to="/teacher/notes/sent" replace />;
  const left = notes.filter((n) => n.status === "needs_check" && n.open_checks.length > 0);
  const cur = left.find((n) => n.id === pick) ?? left[0];
  const kid = (id: string) => kids.data?.find((k) => k.id === id);
  const patch = async (n: Note, body: Record<string, unknown>) => {
    if (saving.current) return;
    saving.current = true;
    setPending(true);
    setErr("");
    try {
      const { note } = await api<{ note: Note }>(`/api/v1/daily-notes/${n.id}`, { method: "PATCH", body: JSON.stringify({ version: n.version, resolved_checks: n.open_checks.map((c) => c.id), confirm: true, ...body }) });
      qc.setQueryData<Note[]>(["v2-today-notes", cls, today], (list) =>
        list?.map((current) => current.id === note.id ? note : current)
      );
      setPick(null);
      setEdit(null);
      void qc.invalidateQueries({ queryKey: ["v2-today-notes"] });
    } catch {
      setErr("저장하지 못했어요. 잠시 뒤 다시 눌러 주세요.");
      void qc.invalidateQueries({ queryKey: ["v2-today-notes"] });
    } finally {
      saving.current = false;
      setPending(false);
    }
  };
  /* AI가 고칠 문장(sentence)을 낸 확인은 미리 고쳐 둔 채로 보여 준다(12/21). 선생님은 읽고 [확인했어요]만, 원하면 되돌린다 */
  const fixesOf = (n: Note) => n.open_checks.flatMap((c) => {
    if (!c.sentence) return [];
    const targets = n.content.items.flatMap((line, at) => {
      const source = line.source as { type?: string; request_id?: string } | undefined;
      if (c.request_id) return source?.type === "request" && source.request_id === c.request_id ? [at] : [];
      return line.key === c.item_key || (c.kind === "care" && source?.type === "request") ? [at] : [];
    });
    return targets.length === 1 ? [{ at: targets[0], c }] : [];
  });
  const shown = (n: Note) => {
    const fx = fixesOf(n).filter((f) => !undo[f.c.id]);
    return n.content.items.map((l, i) => fx.find((f) => f.at === i)?.c.sentence ?? l.value);
  };
  const total = notes.length;
  const ready = total > 0 && left.length === 0;
  return (
    <>
      <NotesHeader back={{ to: "/teacher/notes?step=activity", label: "활동 고르기" }} />
      <main className="main bb">
        <NoteSteps at={3} />
        {q.isError && <Empty title="알림장을 불러오지 못했어요" sub="잠시 뒤 다시 열어 주세요." />}
        {left.length > 0 && <p className="cap" style={{ fontWeight: 700 }}>확인할 아이 {left.length}명 남았어요</p>}
        {cur && (
          <section className="card">
            <div className="sh"><div className="row" style={{ gap: 8 }}><Face name={kid(cur.child_id)?.display_name ?? "?"} photo={kid(cur.child_id)?.profile_photo} size={32} /><p className="hl">{kid(cur.child_id)?.display_name}</p></div><span className="s-now" style={{ fontSize: 13 }}>{cur.open_checks.length > 1 ? `확인 ${cur.open_checks.length}개` : "확인 필요"}</span></div>
            {(() => {
              const fx = fixesOf(cur); const vals = shown(cur);
              return (
                <>
                  {cur.content.items.map((l, i) => {
                    const f = fx.find((x) => x.at === i); const fixed = f && !undo[f.c.id];
                    return (
                      <div key={l.key + i} className="col" style={{ gap: 6, ...(i ? { borderTop: ".5px solid var(--sep)", paddingTop: 10 } : {}) }}>
                        <div className="chips"><span className="chip">{l.label}</span>{fixed && <span className="cap" style={{ color: "var(--blue)", fontWeight: 700 }}>알림장 AI가 고친 문장</span>}{(l.source as { type?: string })?.type === "document" && l.key === "supplies" && <span className="cap">알림장 AI가 {(l.source as { document_title?: string }).document_title?.split(" — ")[0] ?? "가정통신문"}에서 가져왔어요</span>}</div>
                        {edit ? (
                          <EditField label={`${l.label} 문장`} value={edit[i]} onChange={(t) => setEdit((v) => v!.map((x, j) => (j === i ? t : x)))} />
                        ) : (
                          <p className="bd15">{vals[i]}</p>
                        )}
                        {f && !edit && (
                          <div className="col" style={{ gap: 4 }}>
                            <AiLine who="알림장 AI">{fixed ? `${f.c.problem} 기록에 맞춰 고쳐 두었어요.` : f.c.problem}</AiLine>
                            <button type="button" className="cap" style={{ alignSelf: "flex-end", color: "var(--blue)", fontWeight: 700 }} onClick={() => setUndo((v) => { const n = { ...v }; if (n[f.c.id]) delete n[f.c.id]; else n[f.c.id] = true; return n; })}>{fixed ? "원래 문장으로" : "AI가 고친 문장으로"}</button>
                          </div>
                        )}
                      </div>
                    );
                  })}
                  {cur.open_checks.filter((c) => !fx.some((f) => f.c.id === c.id)).map((c) => <AiLine key={c.id} who="알림장 AI">{c.problem}</AiLine>)}
                </>
              );
            })()}
            {err && <p className="cap" style={{ color: "var(--ink)" }}>{err}</p>}
            {edit ? (
              <div className="row" style={{ gap: 8 }}>
                <button type="button" className="btn gray f1" onClick={() => setEdit(null)}>취소</button>
                <button type="button" className={`btn pri f1${edit.some((v) => !v.trim()) ? " off" : ""}`} style={{ flex: 2 }} disabled={pending || edit.some((v) => !v.trim())} onClick={() => patch(cur, { content: { items: cur.content.items.map((l, i) => ({ ...l, value: edit[i].trim() })) } })}>고친 대로 저장</button>
              </div>
            ) : (
              <div className="row" style={{ gap: 8 }}>
                <button type="button" className="btn gray f1" onClick={() => setEdit(shown(cur))}>고치기</button>
                <button type="button" className="btn pri f1" style={{ flex: 2 }} disabled={pending} onClick={() => { const v = shown(cur); patch(cur, v.some((x, i) => x !== cur.content.items[i].value) ? { content: { items: cur.content.items.map((l, i) => ({ ...l, value: v[i] })) } } : {}); }}>확인했어요</button>
              </div>
            )}
          </section>
        )}
        {left.length > 1 && (
          <section className="card flush"><div className="list">
            {left.filter((n) => n !== cur).map((n) => (
              <button key={n.id} type="button" className="li" disabled={pending} style={{ width: "100%", textAlign: "left" }} onClick={() => { setPick(n.id); setEdit(null); }}>
                <Face name={kid(n.child_id)?.display_name ?? "?"} photo={kid(n.child_id)?.profile_photo} size={32} />
                <div className="f1"><p className="t">{kid(n.child_id)?.display_name} · 확인 {n.open_checks.length}개</p></div>
                <span className="chev"><Chev /></span>
              </button>
            ))}
          </div></section>
        )}
        {ready && <Empty title="확인할 아이가 없어요" sub={`알림장 AI가 ${total}명 초안을 모두 확인했어요.`} />}
      </main>
      <div className="bbar">
        <p className="why">{ready ? `${total}명 모두 보낼 수 있어요` : left.length ? "확인할 아이가 남아 있어 아직 보낼 수 없어요" : " "}</p>
        <button type="button" className={`b1${ready ? "" : " off"}`} disabled={!ready} onClick={() => setSheet(true)}>{total ? `${total}명에게 보내기` : "보내기"}</button>
      </div>
      {sheet && <SendSheet notes={notes as TodayNote[]} onClose={() => setSheet(false)} />}
    </>
  );
}
