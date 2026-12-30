import { AGENT } from "@/domain/agentNames";
import { ScreenTop } from "@/components/ScreenTop";
import { useMemo, useRef, useState } from "react";
import { QueryState } from "@/components/QueryState";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { ApiError, api } from "@/api/client";
import { useChildren, useNotePage, usePatchNote } from "@/api/notes";
import { CorrectSheet } from "./CorrectSheet";
import { useSession } from "@/app/session";
import { Dock, PrimaryButton, SubButton } from "@/components/Dock";
import { useToast } from "@/components/Toast";
import { useRecords } from "@/features/records/store";
import { fmtDateTime } from "@/domain/datetime";
import { careStatusText } from "@/domain/notes";
import { useCareRequests } from "@/api/care";
import { COMMON_KEYS, NOTE_STATUS, checkActions, checkTitle, dateLabel, itemLabel, nameI, noMd, sortChildNotes, todayKST, type DailyNote, type MissingField, type NoteItem, type OpenCheck } from "@/domain/notes";
import { MissingHint } from "./MissingFields";
import { NotePhotos } from "./NotePhotos";
import { Icon } from "@/components/Icon";
import { AiLog, CheckLine, SourceChips } from "@/components/AiNote";

/** 투약·귀가 줄은 AI가 쓰지 않고 시스템이 보호자 요청으로 만든다. 그 줄의 확인 항목도 코드가 만든 것이라 '체크 에이전트'로 부르지 않는다 */
const isCare = (c: OpenCheck) => c.item_key === "medication" || c.item_key === "pickup";

/** 줄 끝 칩(기초규칙 7.18 ③): 출처 + 그 줄을 쓴 AI. 아이 이야기 줄만 알림장 에이전트가 쓴다 */
function lineSource(it: NoteItem): { source?: string; ai?: string } {
  if (it.source.type === "document") return { source: it.source.document_title ?? "원 자료" };
  if (it.source.type === "request") return { source: "보호자 요청" };
  if (it.key === "child") return { source: "관찰 기록" }; /* 12/18: 줄마다 AI 이름은 붙이지 않고 맨 아래 접은 기록에서 보여 준다 */
  if (COMMON_KEYS.includes(it.key)) return { source: "반 공통" };
  return { source: "선생님 입력" };
}

/** 투약·귀가 확인 옆에 보호자 원문을 나란히 둔다(요청 상세 API). 불러오지 못하면 아무것도 그리지 않는다 */
function CareOriginal({ requestId, label }: { requestId: string; label: string }) {
  const q = useQuery({
    queryKey: ["request", requestId],
    queryFn: () => api<{ request: { type: string; title: string }; messages: { body: string; sender_type: string }[] }>(`/api/v1/requests/${requestId}`),
  });
  const body = q.data?.messages.find((m) => m.sender_type === "user")?.body ?? q.data?.request.title;
  if (!body) return null;
  return (
    <div aria-label={`보호자 ${label} 요청 원문`} className="rounded-md bg-sun-tint px-3 py-2 text-callout">
      <b className="block text-caption text-ink2">보호자 요청 원문</b>
      {body}
    </div>
  );
}

/**
 * 아이별 알림장 (API 25 PATCH). 줄마다 출처, 체크 에이전트가 짚은 곳(제목=problem, 할 일=action, 버튼=kind),
 * AI 초안 테두리(디자인 시스템 7.16), 확인하면 ready, 보내기 전까지 되돌릴 수 있다.
 */
export function NoteDetail() {
  const { noteId } = useParams();
  const { user } = useSession();
  const cid = user?.classroom_ids[0];
  const date = todayKST();
  const notes = useNotePage(cid, date);
  const kids = useChildren(cid);
  const names = useMemo(() => Object.fromEntries((kids.data ?? []).map((k) => [k.id, k.display_name])), [kids.data]);
  const orderedNotes = useMemo(() => sortChildNotes(notes.data?.items ?? [], names), [notes.data?.items, names]);
  const note = notes.data?.items.find((n) => n.id === noteId);

  if (notes.isLoading || (notes.isError && notes.data === undefined))
    return (
      <div className="mx-auto max-w-[680px] px-4 pt-6">
        <QueryState queries={[notes]} errorTitle="알림장을 불러오지 못했어요">{null}</QueryState>
      </div>
    );
  if (!note)
    return (
      <div className="mx-auto max-w-[680px] px-4 pt-10">
        <p className="text-callout text-ink2">이 알림장을 찾지 못했어요.</p>
        <Link to="/teacher/notes?tab=notes" className="mt-3 inline-block font-semibold text-accent">
          오늘 알림장으로
        </Link>
      </div>
    );
  return <Detail key={note.id} note={note} notes={orderedNotes} missing={notes.isError ? undefined : notes.data?.missing_fields?.[note.child_id]} name={names[note.child_id] ?? "아이"} />;
}

function Detail({ note, notes, name, missing }: { missing?: MissingField[]; note: DailyNote; notes: DailyNote[]; name: string }) {
  const { user } = useSession();
  const cid = user?.classroom_ids[0];
  const date = todayKST();
  const patch = usePatchNote(cid, date);
  const toast = useToast();
  const nav = useNavigate();
  const [items, setItems] = useState<NoteItem[]>(note.content.items);
  const [editing, setEditing] = useState<number | null>(null);
  const [draftText, setDraftText] = useState("");
  /* 확인 항목에서 '직접 쓰기'로 새로 연 빈 아이 메모 줄. 취소하면 다시 뺀다 */
  const [added, setAdded] = useState(false);
  const [err, setErr] = useState("");
  const open = note.open_checks;
  const locked = note.status === "sent";
  const [correcting, setCorrecting] = useState(false);
  const next = notes.find((n) => n.status === "needs_check" && n.id !== note.id);
  /* 시안처럼 차례로 넘겨 본다(12/07 결정 C): 확인이 필요한 아이면 그 아이들 안에서, 아니면 반 전체 안에서 '1 / 3 ‹ ›' */
  const group = note.status === "needs_check" ? notes.filter((n) => n.status === "needs_check") : notes;
  const at = group.findIndex((n) => n.id === note.id);
  const prevNote = at > 0 ? group[at - 1] : undefined;
  const flaggedLeft = notes.some((n) => n.status === "needs_check");
  const careList = useCareRequests(cid).data ?? [];
  const careOf = (id?: string | null) => (id ? careList.find((r) => r.id === id) : undefined);
  const remaining = flaggedLeft ? notes.filter((n) => n.status === "needs_check").length : notes.filter((n) => n.status === "draft").length;
  const nextNote = at >= 0 && at < group.length - 1 ? group[at + 1] : undefined;
  const { records } = useRecords(cid, date);
  const entries = records[note.child_id] ?? [];

  /* 화면의 글은 저장된 뒤에만 바꾼다(after). 실패했는데 고친 글이 보이면 저장된 줄 알고 옛 글을 확인하게 된다 */
  const save = (body: Parameters<typeof patch.mutate>[0]["body"], done?: string, after?: (saved: DailyNote) => void) =>
    patch.mutate(
      { id: note.id, body },
      {
        onSettled: () => { lock.current = false; },
        onSuccess: (saved) => {
          setErr("");
          after?.(saved);
          if (done) toast({ kind: "ok", title: done });
        },
        onError: (e) => setErr(e instanceof ApiError ? e.message : "저장하지 못했어요. 다시 눌러 주세요."),
      },
    );

  /* 걸린 문장을 그 줄에서 빼고, 확인 항목을 해결로 보낸다 */
  const removeSentence = (c: OpenCheck) => {
    if (isCare(c)) return;
    const nextItems = items.map((it) => (it.key === c.item_key && c.sentence ? { ...it, value: it.value.replace(c.sentence, "").replace(/\s{2,}/g, " ").trim() } : it));
    save({ content: { items: nextItems }, resolved_checks: [c.id] }, "문장을 뺐어요", () => setItems(nextItems));
  };
  const keep = (c: OpenCheck) => save({ resolved_checks: [c.id] }, "확인할 곳을 해결했어요", (saved) => setItems(saved.content.items));
  /* 짚은 줄을 고치기 상태로 열고 입력칸에 커서를 둔다(#407 '답 한 줄 쓰기' 동작). 아이 메모나 준비물 줄이 빠졌으면 빈 줄을 하나 연다 */
  const canEdit = (c: OpenCheck) => c.item_key === "child" || c.item_key === "supplies" || items.some((it) => it.key === c.item_key);
  const editLine = (c: OpenCheck) => {
    let list = items;
    let i = items.findIndex((it) => it.key === c.item_key);
    if (i < 0) {
      if (c.item_key !== "child" && c.item_key !== "supplies") return;
      i = c.item_key === "child" ? Math.min(1, items.length) : items.length;
      list = [...items.slice(0, i), { key: c.item_key, label: c.item_key === "child" ? "아이 메모" : "준비물", value: "", source: { type: "teacher_input" } }, ...items.slice(i)];
      setItems(list);
      setAdded(true);
    }
    setEditing(i);
    setDraftText(list[i].value);
    window.setTimeout(() => document.querySelector<HTMLTextAreaElement>(`textarea[aria-label="${itemLabel(list[i])} 고치기"]`)?.focus(), 0);
  };
  const cancelEdit = () => {
    if (added && editing !== null) setItems(items.filter((_, j) => j !== editing));
    setAdded(false);
    setEditing(null);
    setErr("");
  };
  /* 빠진 보호자 요청은 요청 원문을 읽어 그 줄(귀가·투약·오늘 하루)로 넣는다 */
  const missed = open.find((c) => c.kind === "request_missed" && c.request_id);
  const req = useQuery({
    queryKey: ["request", missed?.request_id],
    queryFn: () => api<{ request: { type: string; title: string }; messages: { body: string; sender_type: string }[] }>(`/api/v1/requests/${missed!.request_id}`),
    enabled: !!missed,
  });
  const addRequest = (c: OpenCheck) => {
    const body = req.data?.messages.find((m) => m.sender_type === "user")?.body ?? req.data?.request.title;
    if (!body) return;
    const label = c.item_key === "pickup" ? "귀가" : c.item_key === "medication" ? "투약" : "보호자 요청";
    const nextItems = [...items, { key: c.item_key, label, value: body, source: { type: "request" as const, request_id: c.request_id ?? null } }];
    save({ content: { items: nextItems }, resolved_checks: [c.id] }, `${label} 줄을 넣었어요`, () => setItems(nextItems));
  };
  const saveEdit = (i: number) => {
    const nextItems = items.map((it, j) => (j === i ? { ...it, value: draftText.trim() } : it));
    save({ content: { items: nextItems }, resolved_checks: open.filter((c) => c.item_key === items[i].key).map((c) => c.id) }, "고친 내용을 저장했어요", (saved) => {
      setItems(saved.content.items);
      setEditing(null);
      setAdded(false);
    });
  };
  /* 확인·확인 취소·되돌리기가 같은 순간 두 번 눌려도 요청은 한 번만 보낸다(알림장 이력이 불어나지 않게) */
  const lock = useRef(false);
  const once = (run: () => void) => {
    if (lock.current) return;
    lock.current = true;
    run();
  };
  const confirm = () =>
    once(() => patch.mutate(
      { id: note.id, body: { confirm: true } },
      {
        onSettled: () => { lock.current = false; },
        onSuccess: () => {
          /* 다음 아이로 넘어가면 알림 대신 그 화면 맨 위 한 줄로 되돌리기를 둔다(12/07 성주: 넘어가는 움직임과 겹치지 않게) */
          if (next) {
            nav(`/teacher/notes/${next.id}`, { state: { undo: { id: note.id, name } } });
            return;
          }
          toast({
            kind: "undo",
            title: `${nameI(name)} 알림장을 확인했어요`,
            sub: "보내기 전까지 다시 고칠 수 있어요",
            action: { label: "되돌리기", run: () => once(() => patch.mutate({ id: note.id, body: { confirm: false } }, { onSettled: () => { lock.current = false; } })) },
          });
          nav("/teacher/notes?tab=notes");
        },
        onError: (e) => setErr(e instanceof ApiError ? e.message : "확인하지 못했어요. 다시 눌러 주세요."),
      },
    ));

  /* 앞 아이를 확인하고 넘어왔으면 맨 위 한 줄로 되돌리기 */
  const loc = useLocation();
  const [undo, setUndo] = useState<{ id: string; name: string } | null>(() => (loc.state as { undo?: { id: string; name: string } } | null)?.undo ?? null);
  const runUndo = () => {
    if (!undo) return;
    once(() => patch.mutate({ id: undo.id, body: { confirm: false } }, { onSettled: () => { lock.current = false; }, onSuccess: () => setUndo(null) }));
  };
  const st = NOTE_STATUS[note.status];
  /* 12/02 시안 3A: 짚은 문장이 본문에 있으면 그 줄 안에 밑줄 + 바로 아래 설명·버튼. 문장이 없으면(보호자 요청 누락 등) 위 카드로 */
  const inline = (c: OpenCheck) => !isCare(c) && !!c.sentence && items.some((it) => it.key === c.item_key && it.value.includes(c.sentence!));
  const topChecks = open.filter((c) => !inline(c));
  const checkBody = (c: OpenCheck) => {
    const k = checkActions(c);
    return (
      <>
        <b className="text-callout">
          {isCare(c) ? "알림장에 들어갈 요청 문구를 확인해 주세요" : checkTitle(c)}
        </b>
        {isCare(c) && c.request_id && <CareOriginal requestId={c.request_id} label={c.item_key === "pickup" ? "귀가" : "투약"} />}
        {/* 12/08 성주: 홈에서 처리한 결과(완료 때 남긴 한 줄)를 원문과 함께 보고 알림장을 보낸다. 상태 이름은 서버 status_label 그대로 */}
        {isCare(c) && careOf(c.request_id) && (
          <div className="rounded-md bg-tint px-3 py-2 text-callout">
            <b className="block text-caption text-accent-ink">처리 기록 · {careOf(c.request_id)!.status_label}</b>
            {careOf(c.request_id)!.result_line || (careOf(c.request_id)!.status === "completed" ? "처리를 마쳤어요" : "아직 처리 전이에요")}
          </div>
        )}
        {/* 12/08 성주·시안 33: 투약·귀가는 원문 아래 [알림장 문구 고치기] 하나. '먹여 주세요'를 '먹였어요'처럼 알림장 문구만 고치고, 저장하면 확인이 끝난다 */}
        {isCare(c) && !locked && (
          <>
            <p className="text-footnote text-ink2">요청 원문은 그대로 두고, 알림장에 보이는 문구만 고칠 수 있어요.</p>
            <SubButton className="h-11 w-full" onClick={() => editLine(c)} disabled={patch.isPending || editing !== null || !canEdit(c)}>알림장 문구 고치기</SubButton>
          </>
        )}
                {!isCare(c) && (c.action || !locked) && (
          <div className="flex flex-wrap items-center gap-2">
            {/* 할 일 한 줄(action)은 버튼 옆에. 버튼은 kind로만 고른다 */}
            {c.action && <p className="mr-auto text-footnote font-semibold text-accent-ink">{c.action}</p>}
            {!locked && c.kind === "request_missed" && (
              <SubButton small onClick={() => addRequest(c)} disabled={patch.isPending || !req.data || added}>
                {req.isLoading ? "요청을 불러오는 중…" : `요청 내용 넣기${req.data ? ` · “${req.data.request.title}”` : ""}`}
              </SubButton>
            )}
            {!locked && !isCare(c) && k.remove && c.sentence && (
              <SubButton small onClick={() => removeSentence(c)} disabled={patch.isPending || added}>
                {k.remove}
              </SubButton>
            )}
            {!locked && k.edit && canEdit(c) && (
              <SubButton small tone="gray" onClick={() => editLine(c)} disabled={patch.isPending || editing !== null}>
                {k.edit}
              </SubButton>
            )}
            {!locked && k.keep && (
              <SubButton small onClick={() => keep(c)} disabled={patch.isPending}>
                {k.keep}
              </SubButton>
            )}
          </div>
        )}
      </>
    );
  };
  return (
    <div className="mx-auto max-w-[680px] px-4 pb-48 lg:pb-10 lg:pt-6">
      <ScreenTop
        back={{ to: "/teacher/notes?tab=notes", label: "오늘 알림장" }}
        right={group.length > 1 && at >= 0 ? (
          <span className="flex items-center gap-1 text-footnote font-semibold text-ink2">
            <Link aria-label="앞 아이" aria-disabled={!prevNote} to={prevNote ? `/teacher/notes/${prevNote.id}` : "#"} onClick={(e) => { if (!prevNote) e.preventDefault(); }} className={`grid size-11 place-items-center rounded-md text-ink ${prevNote ? "active:bg-fill" : "opacity-30"}`}><Icon name="chevL" className="size-5" /></Link>
            <Link aria-label="다음 아이" aria-disabled={!nextNote} to={nextNote ? `/teacher/notes/${nextNote.id}` : "#"} onClick={(e) => { if (!nextNote) e.preventDefault(); }} className={`grid size-11 place-items-center rounded-md text-ink ${nextNote ? "active:bg-fill" : "opacity-30"}`}><Icon name="chevR" className="size-5" /></Link>
          </span>
        ) : undefined}
        title={`${name} 알림장`} sub={<>{user?.display_name} · {dateLabel(note.note_date)} · <span className={`font-bold ${st.cls}`}>{st.label}</span></>} />
      {/* 12/08 성주·시안 35: 넘길수록 바뀌는 '1 / 3' 대신 남은 아이 수를 고정 표현으로 */}
      {remaining > 0 && <p className="mb-3 mt-2 w-fit rounded-md bg-tint px-2 py-0.5 text-caption font-bold text-accent-ink">{note.status === "needs_check" || flaggedLeft ? `먼저 확인할 아이 ${remaining}명 남음` : `확인 전 ${remaining}명 남음`}</p>}
      <MissingHint fields={missing} />
      <div className="mb-4" />
      {undo && (
        <div role="status" className="m-fade mb-4 flex items-center justify-between gap-2 rounded-xl bg-tint px-3.5 py-3 text-callout text-ink">
          <span className="min-w-0 truncate">{nameI(undo.name)} 알림장을 확인했어요</span>
          <button type="button" onClick={runUndo} disabled={patch.isPending} className="-my-2 inline-flex min-h-11 shrink-0 items-center font-semibold underline underline-offset-2 active:opacity-70">되돌리기</button>
        </div>
      )}

      {open.length > 0 && (
        <section className="mb-4 grid gap-2">
          {/* 12/18 성주: 맨 위는 확인할 것 한 문장만(AI 이름 없이). 어떤 AI가 짚었는지는 맨 아래 접은 기록 */}
          <CheckLine>{open.every(isCare) ? "보호자 요청과 처리 상태를 확인해 주세요." : `표시한 문장 ${open.length}곳을 확인해 주세요.`}{open.length > topChecks.length ? ` 본문에 ${open.length - topChecks.length}곳 더 있어요.` : ""}</CheckLine>
          {topChecks.map((c) => (
            <div key={c.id} className="grid gap-2 rounded-[22px] bg-card p-3 shadow-card">
              <div className="flex gap-2">
                <div className="grid min-w-0 flex-1 gap-2">
                  {isCare(c) && <span className="inline-flex h-5 w-fit items-center gap-1 rounded-[6px] bg-g pl-1 pr-1.5 text-caption font-bold text-ink2"><Icon name={c.item_key === "pickup" ? "handover" : "medication"} className="size-3.5" />{c.item_key === "pickup" ? "귀가 요청" : "투약 요청"}</span>}
                  {checkBody(c)}
                </div>
              </div>
            </div>
          ))}
        </section>
      )}

      <h2 className="mb-2.5 px-1 font-display text-[18px] font-bold">보호자에게 이렇게 보여요</h2>
      <section className="rounded-lg rounded-tr-xs border-[1.5px] border-accent bg-card p-3">
        <NotePhotos photos={note.photos} teacher preview />
        {!!note.photos?.length && <p className="mb-2 text-caption text-ink2">{notes.length}가정 알림장에 같이 들어가는 대표 사진이에요.</p>}
        {items.map((it, i) => {
          return (
            <div key={i} className={`py-2.5 ${i ? "border-t border-sep" : ""}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-footnote font-semibold text-ink2">{it.key === "child" ? `${name} 이야기` : itemLabel(it)}</span>
                {careStatusText(it) && <span className="rounded-md bg-tint px-1.5 text-caption font-bold text-accent-ink">{careStatusText(it)}</span>}
                <span className="ml-auto" />
                <SourceChips {...lineSource(it)} />
                {!locked && editing !== i && !added && (
                  <button
                    type="button"
                    className="-my-2.5 inline-flex min-h-11 items-center text-footnote font-semibold text-accent active:opacity-70"
                    onClick={() => {
                      setEditing(i);
                      setDraftText(it.value);
                    }}
                  >
                    고치기
                  </button>
                )}
              </div>
              {editing === i ? (
                <div className="mt-1 grid gap-2">
                  <textarea
                    value={draftText}
                    onChange={(e) => setDraftText(e.target.value)}
                    rows={3}
                    autoFocus
                    readOnly={patch.isPending}
                    aria-label={`${itemLabel(it)} 고치기`}
                    className="resize-none rounded-md border-[1.5px] border-accent bg-card px-3 py-2 text-body outline-none shadow-[0_0_0_3px_var(--tint)]"
                  />
                  {err && <p role="alert" className="text-footnote font-medium text-danger">{err}</p>}
                  <div className="flex justify-end gap-2">
                    <SubButton small tone="gray" onClick={cancelEdit} disabled={patch.isPending}>
                      취소
                    </SubButton>
                    <SubButton small onClick={() => saveEdit(i)} disabled={patch.isPending || !draftText.trim()}>
                      저장
                    </SubButton>
                  </div>
                </div>
              ) : (
                <>
                  <p className="mt-0.5 text-body">{marked(noMd(it.value), open.filter((c) => c.item_key === it.key && c.sentence && it.value.includes(c.sentence)).map((c) => noMd(c.sentence!)))}</p>
                  {open.filter((c) => c.item_key === it.key && inline(c)).map((c) => (
                    <div key={c.id} className="relative mt-2 grid gap-2 rounded-xl bg-lav-tint p-3 before:absolute before:-top-1.5 before:left-5 before:size-3 before:rotate-45 before:bg-lav-tint">
                      {checkBody(c)}
                    </div>
                  ))}
                </>
              )}
            </div>
          );
        })}
      </section>
      <details className="mt-4 rounded-lg bg-g px-3 py-2.5 text-callout">
        <summary className="cursor-pointer font-semibold">선생님 기록 <span className="font-normal text-ink2">· 보호자에게 바로 보이지 않아요</span></summary>
        <div className="mt-2 border-t border-sep pt-2">
          {entries.length ? (
            <ul className="grid gap-1">
              {entries.map((e, i) => (
                <li key={i} className="flex gap-2">
                  <time className="text-footnote text-ink2 tabular-nums">{e.at}</time>
                  <span>{e.text}</span>
                </li>
              ))}
            </ul>
          ) : (
            <span className="text-ink2">남긴 기록이 없어요</span>
          )}
        </div>
      </details>
      <AiLog className="mt-3" steps={[
        ...(note.photos?.length ? [{ who: AGENT.photo, did: <>반 활동 대표 사진 {note.photos.length}장을 골랐어요.</> }] : []),
        { who: AGENT.note, did: <>관찰 기록으로 {name} 이야기 초안을 썼어요.</> },
        { who: AGENT.checker, did: open.some((c) => !isCare(c)) ? <>기록과 대조해 확인할 곳 {open.filter((c) => !isCare(c)).length}곳을 짚었어요.</> : <>기록과 대조해 검사를 마쳤어요.</> },
      ]} />
      {err && editing === null && (
        <p role="alert" className="mt-2 text-footnote font-medium text-danger">
          {err}
        </p>
      )}

      {locked && (
        <div className="mt-4 grid gap-2">
          <p className="rounded-md bg-tint p-3 text-footnote text-accent-ink">{note.corrected_at ? `${fmtDateTime(note.corrected_at)}에 정정했어요` : "보낸 알림장이에요"}</p>
          <SubButton tone="gray" className="h-[52px] w-full" onClick={() => setCorrecting(true)}>잘못된 내용 정정하기</SubButton>
          <CorrectSheet note={note} open={correcting} onClose={() => setCorrecting(false)} cid={cid} date={date} />
        </div>
      )}
      {!locked && (
        <Dock reason={open.length ? `확인할 곳 ${open.length}개를 먼저 정리해 주세요` : note.status === "ready" ? "확인했어요. 반 전체를 보낼 때 함께 나가요" : editing !== null ? "고치던 글을 먼저 저장하거나 취소해 주세요" : undefined} reasonIcon={open.length || note.status !== "ready" ? "lock" : "check"}>
          {note.status === "ready" ? (
            <SubButton tone="gray" className="h-[52px] w-full" disabled={patch.isPending} onClick={() => once(() => save({ confirm: false }, "확인을 취소했어요"))}>
              확인 취소하기
            </SubButton>
          ) : (
            <PrimaryButton disabled={open.length > 0 || editing !== null} loading={patch.isPending} onClick={confirm}>
              {next ? "확인하고 다음 아이" : "확인하기"}
            </PrimaryButton>
          )}
        </Dock>
      )}
    </div>
  );
}

/** 짚은 문장에 보라 밑줄을 그린다 */
function marked(text: string, sentences: string[]): React.ReactNode {
  const hit = sentences.find((x) => x && text.includes(x));
  if (!hit) return text;
  const i = text.indexOf(hit);
  return (
    <>
      {text.slice(0, i)}
      <mark className="rounded-xs px-0.5 text-inherit" style={{ backgroundColor: "transparent", textDecorationLine: "underline", textDecorationColor: "var(--lav)", textDecorationThickness: "3px", textUnderlineOffset: "3px" }}>{hit}</mark>
      {marked(text.slice(i + hit.length), sentences)}
    </>
  );
}
