import { LoadFail } from "./OnState";
import { AGENT } from "@/domain/agentNames";
import { useRef, useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { loadInputId, notesQueryOptions, replaceNote, type NotePage } from "@/api/notes";
import { Chev } from "./Icons";
import { AiLine, EditField, Face, lenOf, thisWeek, useClassId, useKids } from "./media";
import { NoteSteps, NotesHeader, SendPreview, useTodayNotes, type TodayNote } from "./NotesFlowV2";
import { hasPersonalDiff, NoteBody, noteDifferences, sharedNote } from "./SentNotesV2";
import { careLineText, isCareLine, receivedLabel, receivedLines, sortChildNotes } from "@/domain/notes";

/**
 * 오늘 알림장 · ④ 확인(v2, 캔버스 V2T07Check). 12/18 설계 5·6번.
 * 데이터: GET /daily-notes?date&classroom_id (status needs_check, open_checks[], content.items[] NoteLine).
 * 12/29 성주: 짚은 내용이 있는 아이만 한 명씩 확인한다. 짚은 줄을 맨 위에 두고 서버가 준 말(problem·action)을 그대로 보여 준다.
 * 초안은 처음부터 입력칸에 들어 있어 바로 고친다. 안 고쳤으면 [확인했어요], 고쳤으면 [고친 대로 저장] 버튼 하나다. 에이전트 말은 그 칸 아래 작은 글로만 둔다.
 * 나머지는 두 묶음으로 접어 두고, 펼쳐서 글을 봐야 [N명 확인했어요]가 나온다. 하나를 마치면 다음 것이 저절로 펼쳐져 누르는 횟수를 줄인다.
 * 서버에 일괄 확인이 없어 아이마다 PATCH를 이어서 보낸다.
 * 처리: PATCH /daily-notes/{id} — 그대로 확정(resolved_checks + confirm) 또는 고친 문장(content)으로 확정.
 * 모두 선생님이 확인하면 반 전체 미리보기와 보내기 버튼을 보여 준다.
 */
type Check = { id: string; item_key?: string; kind?: string; problem: string; action?: string | null; sentence?: string | null; request_id?: string | null };
type Note = Omit<TodayNote, "open_checks"> & { open_checks: Check[] };

/** vals: 고친 줄만(줄 이름+차례), memo: 아이 메모 줄이 없을 때 새로 쓰는 글, sup: 준비물 줄이 없을 때 새로 쓰는 글 */
type Draft = { id: string; vals: Record<string, string>; memo: string; sup: string };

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
  /* 선생님이 고친 글. 어느 아이 것인지 함께 두어, 목록이 바뀌어 다른 아이가 펼쳐져도 섞이지 않는다 */
  const [draft, setDraft] = useState<Draft | null>(null);
  const [addMemo, setAddMemo] = useState<string | null>(null); /* [아이 이야기 쓰기]를 누른 아이 */
  const [, setSameOpen] = useState(false); /* 접힌 칸은 높이를 못 재서, 펼칠 때 다시 그려 글 길이에 맞춘다 */
  const [unsaved, setUnsaved] = useState<{ childId: string; body: string } | null>(null); /* 알림장에는 들어갔지만 오늘 기록에 못 남긴 글 */
  const [group, setGroup] = useState<"own" | "common" | "none" | null>(null); /* null이면 알아서 다음 묶음을 펼친다 */
  const main = useRef<HTMLElement>(null);
  const nav = useNavigate();
  const [err, setErr] = useState("");
  const [bulk, setBulk] = useState<{ kind: "own" | "common"; done: number; total: number } | null>(null); /* 묶음 확인이 저장되는 동안의 수 */
  const [bulkErr, setBulkErr] = useState("");
  const [undo, setUndo] = useState<Record<string, true>>({});
  if (q.isLoading) return <NotesHeader />;
  const notes = (q.data ?? []) as Note[];
  const queryKey = notesQueryOptions(cls, today).queryKey;
  if (!q.isError && notes.length === 0) return <Navigate to="/teacher/notes" replace />;
  if (notes.some((n) => n.status === "sent")) return <Navigate to="/teacher/notes/sent" replace />;
  const left = notes.filter((n) => n.status !== "ready");
  const names = Object.fromEntries((kids.data ?? []).map((kid) => [kid.id, kid.display_name]));
  /* 짚은 내용(새 투약·하원 요청 포함)이 있거나 글이 비어 있으면 한 명씩, 나머지는 묶어서 확인한다 */
  const allCommon = sharedNote(notes as TodayNote[]);
  const first = sortChildNotes(left.filter((n) => n.open_checks.length > 0 || !receivedLines(n.content.items).length), names, (n) => hasPersonalDiff(n as TodayNote, allCommon));
  const rest = left.filter((n) => !first.includes(n));
  const common = sharedNote(rest as TodayNote[]);
  const ownItems = (n: Note) => receivedLines(noteDifferences(n as TodayNote, common).content.items);
  const hasPersonal = (n: Note) => hasPersonalDiff(n as TodayNote, common);
  const own = sortChildNotes(rest.filter(hasPersonal), names, hasPersonal);
  const commonOnly = sortChildNotes(rest.filter((n) => !own.some((item) => item.id === n.id)), names, hasPersonal);
  const cur = left.find((n) => n.id === pick) ?? first[0]; /* 고르지 않았으면 먼저 확인할 첫 아이를 펼쳐 둔다 */
  const openGroup = own.some((n) => n.id === pick) ? "own" : commonOnly.some((n) => n.id === pick) ? "common"
    : group === "own" && own.length ? "own" : group === "common" && commonOnly.length ? "common" : group === "none" || first.length ? null : own.length ? "own" : "common";
  const toTop = () => main.current?.scrollTo({ top: 0 });
  const kid = (id: string) => kids.data?.find((k) => k.id === id);
  const closeEdit = () => { setDraft(null); setAddMemo(null); };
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
      if (first.some((x) => x.id === n.id)) toTop();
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
  /* 화면에 펼쳐 둔 글 그대로 한 명씩 이어서 확인한다. 그 사이 바뀐 아이는 판(version)이 달라 서버가 막고, 목록에 남는다 */
  const confirmAll = async (kind: "own" | "common", list: Note[]) => {
    if (saving.current) return;
    saving.current = true;
    setPending(true);
    setPick(null);
    setBulkErr("");
    const saved: Note[] = [];
    try {
      for (const n of list) {
        setBulk({ kind, done: saved.length, total: list.length });
        try {
          saved.push((await api<{ note: Note }>(`/api/v1/daily-notes/${n.id}`, { method: "PATCH", body: JSON.stringify({ version: n.version, resolved_checks: [], confirm: true }) })).note);
        } catch (e) {
          if (!(e instanceof ApiError && e.status === 409)) break; /* 연결·권한 문제면 남은 아이도 같으므로 멈춘다 */
        }
      }
      qc.setQueryData<NotePage>(queryKey, (page) => saved.reduce<NotePage | undefined>((p, n) => replaceNote(n)(p), page));
      setGroup(null);
      toTop();
      if (saved.length < list.length) setBulkErr(`${list.length - saved.length}명은 저장하지 못했어요. 남은 알림장을 보고 다시 눌러 주세요.`);
      await qc.invalidateQueries({ queryKey });
    } finally {
      saving.current = false;
      setBulk(null);
      setPending(false);
    }
  };
  /* AI가 고칠 문장(sentence)을 낸 확인은 미리 고쳐 둔 채로 보여 준다(12/21). 선생님은 읽고 [확인했어요]만, 원하면 되돌린다 */
  const fixesOf = (n: Note) => n.open_checks.flatMap((c) => {
    if (!c.sentence || c.kind !== "care") return [];
    const targets = n.content.items.flatMap((line, at) => {
      const source = line.source as { type?: string; request_id?: string; request_ids?: string[] } | undefined;
      if (c.request_id) return source?.type === "request" && (source.request_id === c.request_id || source.request_ids?.includes(c.request_id)) ? [at] : [];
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
  /* 고친 줄에 더해, 새로 쓴 아이 메모는 반 공통 줄 바로 뒤에, 준비물은 맨 뒤에 넣는다 */
  const editedItems = (n: Note, vals: string[], memo: string, sup: string) => {
    const lines = n.content.items.map((l, i) => ({ ...l, value: vals[i].trim() }));
    const mine = { type: "teacher_input" as const };
    if (memo.trim() && !hasChild(n)) lines.splice(1, 0, { key: "child", label: "아이 메모", value: memo.trim(), source: mine });
    if (sup.trim() && needsSup(n)) lines.push({ key: "supplies", label: "준비물", value: sup.trim(), source: mine });
    return lines;
  };
  /* 확인할 이유와 할 일은 서버가 준 말 그대로 그 줄 아래에 보인다. 투약·귀가는 시스템이 보호자 요청으로 만든 것이라 에이전트 이름을 붙이지 않는다 */
  const why = (list: Check[], line?: string) => list.map((c) => (
    <p key={c.id} className="nwhy">
      {c.item_key !== "medication" && c.item_key !== "pickup" && <img src="/v2/on.svg" alt={AGENT.note} width="14" height="14" />}
      <span>{c.sentence && c.kind !== "care" && line?.includes(c.sentence) && line.trim() !== c.sentence.trim() && <>‘{c.sentence}’ </>}<b>{c.problem}</b>{c.action && <> <span>{c.action}</span></>}</span>
    </p>
  ));
  const total = notes.length;
  const ready = total > 0 && left.length === 0 && !q.isError;
  const canRedo = !!loadInputId(cls, today) || notes.some((note) => note.input_id);
  const toSource = () => nav("/teacher/notes?step=source");
  const details = (cur: Note) => {
    const fx = fixesOf(cur); const vals = shown(cur);
    const name = kid(cur.child_id)?.display_name;
    const items = cur.content.items;
    const d: Draft = draft?.id === cur.id ? draft : { id: cur.id, vals: {}, memo: "", sup: "" };
    const set = (next: Partial<Draft>) => setDraft({ ...d, ...next });
    const lineId = (i: number) => items[i].key + i;
    /* 입력칸에 넣을 초안. 투약·하원 줄은 서버가 붙인 상태 말을 빼고 보여 주되, 고치지 않으면 원래 글 그대로 저장한다 */
    const drafted = (i: number) => (isCareLine(items[i]) ? careLineText({ ...items[i], value: vals[i] }) : vals[i]);
    const typed = items.map((_, i) => { const v = d.vals[lineId(i)]; return v !== undefined && v !== drafted(i) ? v : undefined; });
    const final = items.map((_, i) => typed[i] ?? vals[i]);
    const edited = typed.some((v) => v !== undefined) || !!d.memo.trim() || !!d.sup.trim();
    const bad = typed.some((v) => v !== undefined && !v.trim()) || lenOf(d.memo) > 500; /* 오늘 기록에도 남겨서 서버 한도가 500자 */
    const checksOf = (i: number) => cur.open_checks.filter((c) => c.item_key === items[i].key && items.findIndex((x) => x.key === items[i].key) === i);
    const all = sharedNote(notes as TodayNote[])?.content.items ?? [];
    const flagged = items.flatMap((_, i) => (checksOf(i).length || fx.some((f) => f.at === i) ? [i] : []));
    /* 짚은 줄 → 이 아이 줄 → 모든 아이가 같은 반 공통 줄(접어 둠) 순서 */
    const same = items.flatMap((l, i) => (!flagged.includes(i) && all.some((x) => x.key === l.key && x.value === l.value) ? [i] : []));
    const others = items.flatMap((_, i) => (flagged.includes(i) || same.includes(i) ? [] : [i]));
    const row = (i: number) => {
      const l = items[i]; const f = fx.find((x) => x.at === i); const fixed = f && !undo[f.c.id];
      const from = l.source?.type === "document" ? l.source.document_title?.split(" — ")[0] : null;
      return (
        <div key={lineId(i)} className="nline">
          <p className="npart-k">{l.key === "medication" ? "투약 요청" : l.key === "pickup" ? "하원 요청" : receivedLabel(l, name)}{from && ` ${from}에서`}{fixed && <span style={{ color: "var(--blue)" }}> {AGENT.note}가 고친 문장</span>}</p>
          <EditField still label={`${l.label} 문장`} max={2000} value={d.vals[lineId(i)] ?? drafted(i)} onChange={(t) => set({ vals: { ...d.vals, [lineId(i)]: t } })} />
          {why(checksOf(i), l.value)}
          {f && typed[i] === undefined && (
            <button type="button" className="cap" style={{ alignSelf: "flex-end", color: "var(--blue)", fontWeight: 700, minHeight: 32 }} onClick={() => setUndo((v) => { const n = { ...v }; if (n[f.c.id]) delete n[f.c.id]; else n[f.c.id] = true; return n; })}>{fixed ? "원래 문장으로" : "AI가 고친 문장으로"}</button>
          )}
        </div>
      );
    };
    const noChild = !hasChild(cur); const noSup = needsSup(cur);
    const childChecks = noChild ? cur.open_checks.filter((c) => c.item_key === "child") : [];
    const supChecks = noSup ? cur.open_checks.filter((c) => c.item_key === "supplies") : [];
    const loose = cur.open_checks.filter((c) => !childChecks.includes(c) && !supChecks.includes(c) && !items.some((l) => l.key === c.item_key));
    /* 아이 줄이 없을 때: 짚은 것이 아이 줄이거나 글이 비었거나 고치려고 연 아이면 바로 칸을 둔다. 그 밖에는 눌러서 연다 */
    const memoOpen = noChild && (childChecks.length > 0 || !receivedLines(items).length || !first.includes(cur) || addMemo === cur.id || !!d.memo);
    return (
      <section className="nbox">
        {flagged.map(row)}
        {memoOpen && (
          <div className="nline">
            <p className="npart-k">{name ?? "아이"} 이야기</p>
            <EditField still label="아이 메모 쓰기" max={500} soft placeholder={`오늘 ${name ?? "아이"} 이야기를 써 주세요`} value={d.memo} onChange={(t) => set({ memo: t })} />
            {why(childChecks)}
            {canRedo && childChecks.some((c) => c.kind === "draft_failed") && <button type="button" className="cap" disabled={pending} style={{ alignSelf: "flex-end", color: "var(--blue)", fontWeight: 700, minHeight: 32 }} onClick={toSource}>초안 다시 만들기</button>}
          </div>
        )}
        {noSup && (
          <div className="nline">
            <p className="npart-k">준비물</p>
            <EditField still label="준비물 쓰기" max={2000} placeholder="챙길 것이 있으면 써 주세요" value={d.sup} onChange={(t) => set({ sup: t })} />
            {why(supChecks)}
          </div>
        )}
        {loose.length > 0 && <div>{why(loose)}</div>}
        {others.map(row)}
        {(same.length > 0 || (noChild && !memoOpen)) && (
          <div className="row" style={{ alignItems: "flex-start", flexWrap: "wrap", gap: "0 16px" }}>
            {same.length > 0 && <details className="nsame f1" onToggle={(e) => setSameOpen(e.currentTarget.open)}><summary>같이 나가는 반 공통 내용</summary>{same.map(row)}</details>}
            {noChild && !memoOpen && <button type="button" className="s-now" style={{ minHeight: 44, fontSize: 14 }} onClick={() => setAddMemo(cur.id)}>아이 이야기 쓰기</button>}
          </div>
        )}
        {err && <p className="cap" role="alert" style={{ color: "var(--ink)" }}>{err}</p>}
        <div className="row" style={{ gap: 8 }}>
          {edited && <button type="button" className="btn gray" style={{ flex: "none" }} disabled={pending} onClick={closeEdit}>되돌리기</button>}
          <button type="button" className={`btn pri f1${bad ? " off" : ""}`} disabled={pending || bad} onClick={() => {
            const changed = edited || final.some((v, i) => v !== items[i].value);
            void patch(cur, changed ? { content: { items: editedItems(cur, final, d.memo, d.sup) } } : {}, noChild ? d.memo.trim() : undefined);
          }}>{edited ? "고친 대로 저장" : "확인했어요"}</button>
        </div>
      </section>
    );
  };
  const kidRow = (n: Note) => (
    <div className="row" style={{ gap: 10, minHeight: 44 }}>
      <Face name={kid(n.child_id)?.display_name ?? ""} photo={kid(n.child_id)?.profile_photo} size={32} />
      <span className="t f1" style={{ fontWeight: 700 }}>{kid(n.child_id)?.display_name ?? "아이"}</span>
      <button type="button" className="s-now" aria-label={`${kid(n.child_id)?.display_name ?? "아이"} 알림장 ${n.id === pick ? "접기" : "고치기"}`} disabled={pending} style={{ minHeight: 44, padding: "0 4px", fontSize: 13 }}
        onClick={() => { setErr(""); closeEdit(); setPick(n.id === pick ? null : n.id); }}>{n.id === pick ? "접기" : "고치기"}</button>
    </div>
  );
  const confirmButton = (kind: "own" | "common", list: Note[]) => {
    const writing = list.some((n) => n.id === draft?.id); /* 고치던 글이 저장되지 않은 채 확인되지 않게 */
    return (
      <button type="button" className={`btn pri${writing ? " off" : ""}`} style={{ flex: "none" }} disabled={pending || writing} onClick={() => void confirmAll(kind, list)}>
        {bulk?.kind === kind ? `확인 저장 중 ${bulk.done}/${bulk.total}` : writing ? "고치던 글을 먼저 저장해 주세요" : `${list.length}명 확인했어요`}
      </button>
    );
  };
  const groupCard = (kind: "own" | "common", list: Note[]) => {
    if (!list.length) return null;
    const on = openGroup === kind;
    const names = list.slice(0, 3).map((n) => kid(n.child_id)?.display_name).filter(Boolean).join(", ");
    return (
      <section className={`card ngrp${on ? " on" : ""}`} aria-label={kind === "own" ? "아이별 내용이 있는 아이" : "반 공통 내용만 있는 아이"}>
        <button type="button" className="ngrp-h" aria-expanded={on} disabled={pending} onClick={() => { setPick(null); closeEdit(); setGroup(on ? "none" : kind); }}>
          <span className="f1"><span className="hl num" style={{ display: "block", fontSize: 16 }}>{kind === "own" ? "아이별 내용이 있는 아이" : "반 공통 내용만 있는 아이"} {list.length}명</span>
            {!on && names && <span className="fn">{names}{list.length > 3 ? ` 외 ${list.length - 3}명` : ""}</span>}</span>
          <span className="s-now" style={{ fontSize: 14 }}>{on ? "접기" : "읽기"}</span>
        </button>
        {on && (
          <>
            {!!common?.content.items.length && <div className="ncommon"><p className="cap" style={{ fontWeight: 700 }}>모든 아이에게 같이 나가요</p><NoteBody items={receivedLines(common.content.items)} /></div>}
            {kind === "own"
              ? list.map((n) => <div key={n.id} className="nchk">{kidRow(n)}{n.id === pick ? details(n) : ownItems(n).length ? <NoteBody items={ownItems(n)} child={kid(n.child_id)?.display_name} /> : <p className="cap">아이 사진이 들어갔어요.</p>}</div>)
              : <details className="nsame" open={list.some((n) => n.id === pick) || undefined}><summary>한 아이만 고치기</summary>{list.map((n) => <div key={n.id} className="nchk">{kidRow(n)}{n.id === pick && details(n)}</div>)}</details>}
            {confirmButton(kind, list)}
          </>
        )}
      </section>
    );
  };
  return (
    <>
      <NotesHeader back={canRedo ? { to: "/teacher/notes?step=source", label: "자료" } : undefined} />
      <main className="main bb" ref={main}>
        <NoteSteps at={3} only={0} onStep={canRedo && !pending ? toSource : undefined} />
        {unsaved && (
          <section className="card" role="alert">
            <p className="t" style={{ fontWeight: 700 }}>오늘 기록에는 못 남겼어요</p>
            <p className="cap">쓴 글은 알림장에 저장했어요. 오늘 기록에 없으면 초안을 다시 만들 때 이 글이 빠져요.</p>
            <button type="button" className="btn" onClick={() => void keepRecord(unsaved)}>다시 남기기</button>
          </section>
        )}
        {q.isError && <LoadFail title="알림장을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {left.length > 0 && (
          <AiLine who={AGENT.note}>{first.length ? "초안이에요. 바로 고쳐도 돼요." : "읽고 한 번에 확인해 주세요."}</AiLine>
        )}
        {first.length > 0 && (
          <>
            <h2 className="gt">먼저 확인할 아이 <span className="s-now num">{first.length}명</span></h2>
            <section className="col" aria-label="아이별 확인 사유" style={{ gap: 10 }}>
              {first.map((n) => {
                const on = n.id === cur?.id; const c = n.open_checks[0];
                return (
                  <div key={n.id} className={`card nfirst${on ? " on" : ""}`}>
                    <button type="button" className="li" aria-expanded={on} disabled={pending} onClick={() => { if (!on) { setErr(""); closeEdit(); setPick(n.id); } }}>
                      {/* 12/24 QA: 아이 목록을 못 찾으면 물음표가 떴다. 이름을 모르면 빈 동그라미로 둔다 */}
                      <Face name={kid(n.child_id)?.display_name ?? ""} photo={kid(n.child_id)?.profile_photo} size={32} />
                      <span className="f1" style={{ minWidth: 0 }}>
                        <span className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                          <span className="t" style={{ fontWeight: 700 }}>{kid(n.child_id)?.display_name ?? "아이"}</span>
                          {c && <span className="chip">{c.item_key === "pickup" ? "하원 요청" : c.item_key === "medication" ? "투약 요청" : "초안 검사"}</span>}
                        </span>
                        {!on && <span className="m" style={{ display: "block", color: "var(--ink)", marginTop: 4 }}>{c?.problem ?? "알림장에 들어간 글이 없어요."}{n.open_checks.length > 1 && ` 외 ${n.open_checks.length - 1}건`}</span>}
                      </span>
                      {!on && <span className="chev"><Chev /></span>}
                    </button>
                    {on && details(n)}
                  </div>
                );
              })}
            </section>
          </>
        )}
        {bulkErr && <p className="cap" role="alert" style={{ color: "var(--ink)", padding: "0 4px" }}>{bulkErr}</p>}
        {rest.length > 0 && <h2 className="gt">한 번에 확인 <span className="s-now num">{rest.length}명</span></h2>}
        {groupCard("own", own)}
        {groupCard("common", commonOnly)}
        {ready && <p className="cap num" role="status" style={{ fontWeight: 700, padding: "0 4px" }}>선생님이 {total}명 알림장을 모두 확인했어요. 아래 내용을 보고 보내 주세요.</p>}
        {ready && <SendPreview notes={q.data ?? []} />}
        {canRedo && <button type="button" className="ln" disabled={pending} onClick={toSource} style={{ alignSelf: "center", width: "auto", minHeight: 44, color: "var(--blue)", fontWeight: 700, fontSize: 14 }}>자료부터 다시 보기</button>}
      </main>
      {left.length > 0 && (
        <div className="bbar">
          <p className="why num">{left.length}명 확인이 남았어요. 모두 확인하면 보낼 수 있어요</p>
          <button type="button" className="b1" disabled>{total}명에게 보내기</button>
        </div>
      )}
    </>
  );
}
