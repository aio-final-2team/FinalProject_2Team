import { AGENT } from "@/domain/agentNames";
import { ScreenTop } from "@/components/ScreenTop";
import { useNotebook } from "./notebookCtx";
import { clearCompose, loadCompose, saveCompose } from "./composeDraft";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { QueryState } from "@/components/QueryState";
import { loadInputId, saveInputId, useChildren, useCreateDraft, useDraftJob, useNotes, usePatchNote, useRegenerate, useResetNotes, useSendNotes } from "@/api/notes";
import { useSession } from "@/app/session";
import { Button } from "@/components/Button";
import { Dock, PrimaryButton, SubButton, BackRow } from "@/components/Dock";
import { Icon } from "@/components/Icon";
import { Sheet } from "@/components/Sheet";
import { useToast } from "@/components/Toast";
import { useAllCards } from "@/api/cards";
import { careStatusText } from "@/domain/notes";
import { NOTE_STATUS, checkTitle, dateLabel, itemLabel, nameI, noMd, todayKST, type ActivityItem, type DailyNote, type NoteItem } from "@/domain/notes";
import { MissingNotes } from "./MissingFields";
import { NotePhotos } from "./NotePhotos";
import { PickCard } from "./compose/PickCard";
import { suggestionFailure, useSuggestActivities } from "./compose/useSuggest";
import { useNextMeal } from "@/api/meals";
import { useClassPhotos } from "@/api/classPhotos";
import { AuthPhoto } from "@/components/AuthPhoto";
import { PhotosCard } from "./compose/PhotosCard";
import { useConfirmedCover } from "./compose/useConfirmedCover";
import { StepCard } from "./compose/ui";
import { NoteSteps } from "./NoteSteps";
import { NoteDelivery } from "./NoteDelivery";
import { BellLink } from "@/components/BellLink";
import { TeacherAvatar } from "@/components/ChildAvatar";
import { useCareRequests } from "@/api/care";
import { RECORDING, SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { RecordSheet } from "@/features/records/RecordSheet";
import { AiLine } from "@/components/AiNote";
import { SymbolMark } from "@/components/Brand";
import { useRecords } from "@/features/records/store";

/**
 * 오늘 알림장 (화면별 목업 A-03 · A-04 · A-05 · A-07).
 * 초안이 없으면 반 활동 입력, 만드는 중이면 에이전트 단계, 있으면 '걸린 아이만' 묶음 화면.
 */
export function NotesPage() {
  const { user } = useSession();
  const cid = user?.classroom_ids[0];
  const date = todayKST();
  const notes = useNotes(cid, date);
  const [jobId, setJobId] = useState<string>();
  /* 알림장이 아직 없는데 이 기기에 접수한 작업이 있으면 그 진행 상태를 이어서 본다 (API 23). 새로고침해도 입력을 다시 쓰지 않는다 */
  const stored = !notes.data?.length ? loadInputId(cid, date) : null;
  const resume = useDraftJob(stored ?? undefined);
  /* QA 초기화가 끝나면 보던 진행 화면을 닫고 처음 화면(활동 입력)으로 돌아간다 */
  useEffect(() => {
    const h = () => setJobId(undefined);
    window.addEventListener("yuchion:notes-reset", h);
    return () => window.removeEventListener("yuchion:notes-reset", h);
  }, []);

  if (notes.isLoading || (notes.isError && notes.data === undefined))
    return (
      <Frame>
        <QueryState queries={[notes]} errorTitle="알림장을 불러오지 못했어요">{null}</QueryState>
      </Frame>
    );
  if (jobId) return <Progress jobId={jobId} onDone={() => setJobId(undefined)} />;
  if (!notes.data?.length) {
    if (stored && resume.data && resume.data.draft_status !== "succeeded") return <Progress jobId={stored} onDone={() => setJobId(undefined)} />;
    return <Compose onStarted={setJobId} />;
  }
  return <Review notes={notes.data} />;
}

/* 공통 틀: 탭 화면이라 로고 없이 오른쪽 알림 종(12/07 결정 A), 큰 제목, 보조 줄 한 문장, 알림장 다섯 단계 막대(홈과 같은 막대).
   stage가 바뀌면 내용이 앞으로는 오른쪽에서, 뒤로는 왼쪽에서 들어온다 */
/** 3o3식 단계 머리(12/07 성주): 왼쪽 위 ‹, 단계 막대, 크고 굵은 한 문장 제목(+ AI가 말하면 '온' 크게) */
type Head = { back?: () => void; label?: string; text?: React.ReactNode; sub?: React.ReactNode; on?: "scan2" | "blink" | "curious" | "closed" | null };
/** 제목 속 숫자를 블루로 강조 */
const Hl = ({ children }: { children: React.ReactNode }) => <em className="not-italic text-accent">{children}</em>;

function Frame({ title = "알림장", sub, step, stage, back = false, head, children }: { title?: string; sub?: React.ReactNode; step?: number; stage?: string; back?: boolean; head?: Head; children: React.ReactNode }) {
  const { user } = useSession();
  const nb = useNotebook();
  return (
    <div className="mx-auto max-w-[680px] px-4 pb-48 lg:pb-10">
      {/* 12/07 1-가: 모든 알림장 화면은 같은 머리(알림장 · 선생님 · 날짜 · 단계 막대). 그 아래 요청을 크게 한 문장, AI 단계는 '온' + AI 이름을 한 덩어리로 */}
      <ScreenTop brand={false} right={<BellLink to="/teacher/notifications" />} title={nb?.title ?? title} sub={sub ?? `${user?.display_name} · ${dateLabel(todayKST())} · 17:00까지`} />
      {nb?.top}
      {stage === "gather" && <MissingNotes />}
      {step !== undefined && <NoteSteps step={step} className="mt-3" />}
      {head?.text && (
        <div key={`head-${stage}`} className="m-fade mt-5">
          {head.label && (
            <p className="mb-1.5 flex items-center gap-1.5 text-footnote font-bold text-ink">
              <SymbolMark motion={head.on ?? undefined} className="size-[22px] shrink-0" />
              {head.label}
            </p>
          )}
          <h2 className="whitespace-pre-line font-display text-[22px] font-bold leading-[1.36] tracking-[-0.01em]">{head.text}</h2>
          {head.sub && (typeof head.sub === "string" ? <p className="mt-1.5 text-callout text-ink2 text-pretty">{head.sub}</p> : <div className="mt-3">{head.sub}</div>)}
        </div>
      )}
      {/* 12/08 성주: 단계 사이 미끄러짐은 빼고(움직임은 '온' 눈 위주), 앞뒤 방향만 표시로 남긴다 */}
      <div key={stage} data-dir={back ? "back" : "forward"}>
        {children}
      </div>
      {QA_TOOLS && !RECORDING && <QaReset />}
    </div>
  );
}

/** 서버 QA 도구(QA_TOOLS)가 켜진 빌드에서만 보인다. 서버 값이 웹 빌드의 VITE_QA_TOOLS로 같이 들어간다 */
const QA_TOOLS = import.meta.env.VITE_QA_TOOLS === "true" || import.meta.env.VITE_QA_TOOLS === "1";

/** QA 전용: 오늘 알림장을 모두 지우고 처음부터 다시 시험한다(API 71). 서버의 QA 도구가 꺼져 있으면 쓸 수 없다고 알려 준다 */
function QaReset() {
  const { user } = useSession();
  const cid = user?.classroom_ids[0];
  const date = todayKST();
  const reset = useResetNotes(cid, date);
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const run = () =>
    reset.mutate(undefined, {
      onSuccess: (r) => {
        setOpen(false);
        toast({ kind: "ok", title: "알림장을 처음 상태로 돌렸어요", sub: `알림장 ${r.deleted.notes}개와 관련 카드 ${r.deleted.cards}개를 지웠어요` });
      },
      onError: (e) => {
        setOpen(false);
        const s = e instanceof ApiError ? e.status : 0;
        toast({ kind: "error", title: s === 404 ? "이 서버에서는 쓸 수 없어요" : s === 403 ? "담임 선생님만 쓸 수 있어요" : "초기화하지 못했어요", sub: s === 404 ? "QA 서버에서만 켜져 있어요" : s ? undefined : "연결을 확인하고 다시 눌러 주세요" });
      },
    });
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} className="mt-8 inline-flex h-9 items-center rounded-md px-2.5 text-footnote font-semibold text-ink2 active:scale-[.97]">알림장 다시 시험하기 (QA)</button>
      <Sheet open={open} onClose={() => setOpen(false)} title="알림장을 처음부터 다시 시험할까요?">
        <p className="text-callout text-ink">{dateLabel(date)} 알림장과 그에 딸린 카드·알림이 모두 지워져요. 이미 보낸 알림장도 포함돼요. 지운 뒤에는 되돌릴 수 없어요.</p>
        <p className="text-footnote text-ink2">시험용 서버에서만 쓸 수 있어요. 학부모 답장은 남고, 어느 알림장의 답장인지만 비워져요.</p>
        <Button variant="danger" loading={reset.isPending} onClick={run}>지우고 다시 시작</Button>
        <Button variant="plain" size="sm" onClick={() => setOpen(false)}>취소</Button>
      </Sheet>
    </>
  );
}

/* 카드 밖 구역 제목: 홈과 같은 굵은 제목 + 오른쪽 회색 설명·숫자(12/07 통일) */
function Label({ children, right }: { children: React.ReactNode; right?: React.ReactNode }) {
  return (
    <div className="mb-2.5 mt-6 flex items-end justify-between gap-3 px-1">
      <h2 className="shrink-0 font-display text-[18px] font-bold">{children}</h2>
      {right && <span className="truncate text-footnote font-semibold tabular-nums text-ink2">{right}</span>}
    </div>
  );
}


/* ── A-03 오늘 알림장(초안 전): 오늘 기록 현황 + 반 활동·준비물 + 자동으로 들어가는 식단 ── */
function Compose({ onStarted }: { onStarted: (id: string) => void }) {
  const { user } = useSession();
  const cid = user!.classroom_ids[0];
  const date = todayKST();
  const kids = useChildren(cid);
  const { records, memoOf } = useRecords(cid, date);
  const create = useCreateDraft();
  const saved = useMemo(() => loadCompose(cid, date), [cid, date]);
  const [manual, setManual] = useState(saved.activities);
  const [selection, setSelection] = useState<ActivityItem[]>(saved.activityItems ?? []);
  /* 확인 안내는 후보에서만 읽는다. 이전 임시 저장본도 다시 저장하거나 초안을 만들기 전에 분리한다. */
  const items = useMemo(() => selection.map(({ check_note: _checkNote, ...item }) => item), [selection]);
  const [supplies, setSupplies] = useState(saved.supplies);
  const [photoIds, setPhotoIds] = useState<string[]>([]);
  /* 대표 사진은 맨 처음 오늘 모인 사진에서 1장 고른다(12/04 성주). 서버는 같은 반·같은 날 사진이면 받는다(validate_covers) */
  const [savedCover, setCover] = useState<string | null>(() => saved.coverPhotoId ?? saved.activityItems?.find((i) => i.cover_photo_id)?.cover_photo_id ?? null);
  const { day } = useClassPhotos(cid, date);
  const cover = useConfirmedCover(savedCover, day.data?.review, setCover) ?? null;
  /* 12/04 시안 흐름: 1 오늘 모인 자료 → 2 포토 에이전트 후보·대표 사진 → 3 확정·나눠 쓰기 */
  const [stage, setStageRaw] = useState<"gather" | "pick" | "confirm">(saved.activityItems?.length ? "confirm" : "gather");
  /* 앞으로 가면 오른쪽에서, 뒤로 가면 왼쪽에서 들어온다 */
  const ORDER = { gather: 0, pick: 1, confirm: 2 } as const;
  const [back, setBack] = useState(false);
  const setStage = (next: "gather" | "pick" | "confirm") => { setBack(ORDER[next] < ORDER[stage]); setStageRaw(next); window.scrollTo({ top: 0 }); };
  /* 적는 대로 이 기기에 임시 저장해서, 다른 화면에 다녀와도 내용이 남는다 */
  useEffect(() => { saveCompose(cid, date, { activities: manual, supplies, activityItems: items, coverPhotoId: cover }); }, [cid, date, manual, supplies, items, cover]);
  const [err, setErr] = useState("");
  const navigate = useNavigate();
  const dayCount = (day.data?.items ?? []).filter((p) => p.status !== "removed").length;
  const dayUsable = (day.data?.items ?? []).filter((p) => p.status === "ready" || p.status === "published").length;
  const dayBlurry = (day.data?.items ?? []).filter((p) => p.status === "blurry").length;
  /* 대표는 필수(12/04 성주)지만, 고를 수 있는 사진이 모두 얼굴 확인을 기다리면 대표 없이 초안을 이어 간다(12/21 성주) */
  const dayCoverable = (day.data?.items ?? []).filter((p) => (p.status === "ready" || p.status === "published") && !day.data?.review.some((r) => r.photo_id === p.id)).length;
  const suggest = useSuggestActivities(cid, date, manual);
  const cands = suggest.data?.activities ?? [];
  const skipped = suggest.data?.skipped_photos ?? [];
  const skipNotice = skipped.length ? `${suggest.data!.skipped_photo_count}장은 동의·교사 확인이 필요해서 ${cands.length ? "빼고 찾았어요." : "활동 찾기에 쓰지 못했어요."} ${[...new Set(skipped.map(p => p.reason))].join(" ")}` : "";
  const families = kids.data?.length ?? 0;
  const recorded = (kids.data ?? []).filter((k) => records[k.id]?.length);
  const care = useCareRequests(cid).data ?? [];
  /* 알림장에는 그날 접수된 요청만 들어간다(서버). 목록에 접수 시각이 없어서 지금은 updated_at의 한국 날짜로 가린다 */
  const kstDay = (iso: string) => new Date(new Date(iso).getTime() + 9 * 3_600_000).toISOString().slice(0, 10);
  const meal = useNextMeal(date);
  const kidName = (id?: string) => (kids.data ?? []).find((k) => k.id === id)?.display_name;
  const careToday = care.filter((r) => r.status !== "rejected" && kstDay(r.created_at ?? r.updated_at) === date);
  /* 메모리 에이전트가 저장하고 선생님이 확정한 말투. 서버가 알림장 에이전트에 함께 넘긴다(runner load_tones, 최근 8개). 반영 여부는 서버 기록이 없어 말하지 않는다 */
  const coverPhoto = day.data?.items.find((p) => p.id === cover);
  const usable = SHOW_OPTIONAL_FEATURES ? photoIds : [];
  const field = "w-full rounded-md border-[1.5px] border-line bg-card px-3 text-body outline-none focus:border-accent focus:shadow-[0_0_0_3px_var(--tint)]";

  /* 후보를 본 뒤 돌아가 사진·반 활동 한 줄을 바꾸면 예전 후보 대신 바뀐 내용으로 다시 찾는다(12/08) */
  const inputKey = `${usable.join(",")}|${manual.trim()}`;
  const [foundFor, setFoundFor] = useState<string | null>(null);
  const fresh = cands.length > 0 && foundFor === inputKey;
  const find = () => { setErr(""); const key = inputKey; suggest.mutate(usable, { onSuccess: (r) => { setFoundFor(key); if (r.activities.length) setStage("pick"); } }); };
  const submit = () => {
    const text = manual.trim();
    if (!items.length && !text) {
      setErr("오늘 반 활동을 한 줄 이상 적어 주세요. 모든 아이 초안의 첫 문장이 돼요.");
      setStage("gather");
      return;
    }
    setErr("");
    create.mutate(
      {
        classroom_id: cid,
        note_date: date,
        /* 포토 에이전트 후보를 확정했으면 그 활동들로, 아니면 선생님이 적은 한 줄로 쓴다. 한 줄은 후보를 찾을 때 포토 에이전트에게 이미 넘겼다 */
        /* 대표 사진은 활동 항목에 붙여 보낸다. 포토 에이전트 후보 없이 한 줄만 적었으면 그 한 줄을 활동 항목 하나로 만든다 */
        activities: items.length || cover ? null : text,
        ...(items.length || cover ? { activity_items: (items.length ? items : [{ title: "반 활동", text, sources: ["teacher" as const], confirmed: true, cover_photo_id: null, photo_ids: [] } satisfies ActivityItem])
          .map((item, i) => ({ ...item, text: item.text.trim(), cover_photo_id: i === 0 ? cover : null })) } : {}),
        supplies: supplies.trim(),
        child_memos: recorded.map((k) => ({ child_id: k.id, memo: memoOf(k.id) })).filter((m) => m.memo),
      },
      { onSuccess: (job) => { try { sessionStorage.setItem("yuchion.lastActivityCount", String(items.length || 1)); } catch { /* 무시 */ } saveInputId(cid, date, job.input_id); clearCompose(cid, date); onStarted(job.input_id); }, onError: (e) => setErr(e instanceof ApiError ? e.message : "초안 만들기를 시작하지 못했어요. 잠시 뒤 다시 눌러 주세요.") },
    );
  };

  if (stage === "pick" && cands.length) {
    const checkCount = cands.filter((c) => c.check_note?.trim()).length;
    const sub = checkCount
      ? `후보 ${checkCount}개는 확인이 필요해요. 안내는 선생님에게만 보여요.`
      : "오늘 한 활동을 골라 주세요. 문장은 필요할 때만 고칠 수 있어요.";
    return (
      <Frame title="알림장 만들기" step={1} stage="pick" back={back} head={{ back: () => setStage("gather"), label: AGENT.photo, text: <>오늘 활동 <Hl>{cands.length}개</Hl>를 찾았어요</>, sub, on: "blink" }}>
        {skipNotice && <p role="status" className="text-footnote text-ink2">{skipNotice}</p>}
        <PickCard cid={cid} date={date} cands={cands} cover={cover} initial={items} onBack={() => setStage("gather")} onConfirm={(v) => { setSelection(v); setStage("confirm"); }} />
      </Frame>
    );
  }

  if (stage === "confirm")
    return (
      <Frame title="알림장 만들기" step={1} stage="confirm" back={back} head={{ back: () => setStage(fresh ? "pick" : "gather"), text: "아이별 초안을 만들기 전에", sub: "가정에 보낼 공통 내용을 확인해 주세요." }}>
        {/* 12/08: 확정 화면 = 가정에 보낼 공통 내용 한 장(대표 사진 · 오늘 활동 · 준비물 · 식단). 아이별 내용은 한 줄로만 */}
        <StepCard id="step-common" title="가정에 보낼 공통 내용">
          {/* 12/08 성주 시안: 대표 사진은 작게 + '대표 사진' 칩, 오늘 활동은 문장만, 준비물은 굵게 + 고치기 */}
          {coverPhoto && (
            <div className="mt-1.5 flex items-center gap-3 border-b border-sep pb-3">
              <AuthPhoto photo={coverPhoto} alt="대표 사진" className="h-[76px] w-[88px] shrink-0 rounded-xl object-cover" />
              <span className="grid gap-1.5">
                <span className="w-fit rounded-md bg-tint px-2 py-0.5 text-caption font-bold text-accent-ink">대표 사진</span>
                <span className="text-footnote text-ink">{families}가정 알림장에 함께 보여요</span>
              </span>
            </div>
          )}
          <div className="border-b border-sep py-3">
            <b className="block text-footnote">오늘 활동</b>
            <span className="mt-1 grid gap-0.5 text-callout">
              {(items.length ? items : [{ title: "", text: manual }]).map((it, k) => <span key={k} className="text-pretty">{it.text}</span>)}
            </span>
          </div>
          <ul>
            {supplies.trim() && (
              <li className="flex items-center gap-2 border-b border-sep py-3 text-callout">
                <span className="w-16 shrink-0 text-footnote text-ink2">준비물</span>
                <span className="min-w-0 flex-1 text-pretty"><b>{supplies.trim()}</b>
                  <button type="button" onClick={() => { setStage("gather"); setTimeout(() => document.getElementById("note-supplies")?.focus(), 300); }} className="ml-1.5 inline-flex min-h-8 items-center text-footnote font-semibold text-accent-ink">고치기</button>
                </span>
              </li>
            )}
            <li className="flex gap-2 pt-3 text-callout">
              <span className="w-16 shrink-0 text-footnote text-ink2">식단</span>
              {meal.data?.today ? <span className="min-w-0 flex-1 text-pretty">{[meal.data.lunch, meal.data.snack].filter(Boolean).join(" · ")}</span> : <span className="text-callout">{meal.isLoading ? "불러오는 중" : "오늘 등록된 식단이 없어요"}</span>}
            </li>
          </ul>
        </StepCard>
        <p className="mt-3 px-1 text-footnote text-ink2 text-pretty">아이별 관찰 기록과 보호자 요청은 각 아이 내용에 맞춰 들어가요.</p>
        {err && <p role="alert" className="mt-2 text-footnote font-medium text-danger">{err}</p>}
        <Dock>
          <p className="flex items-center justify-center gap-1.5 text-footnote font-semibold text-ink2"><SymbolMark motion="blink" className="size-4" />{AGENT.note}가 공통 내용과 아이별 기록으로 초안을 준비해요</p>
          <BackRow onBack={() => setStage(fresh ? "pick" : "gather")}>
            <PrimaryButton onClick={submit} loading={create.isPending}>아이별 초안 만들기</PrimaryButton>
          </BackRow>
        </Dock>
      </Frame>
    );

  const noPhotos = usable.length === 0;
  const needCover = !noPhotos && !cover && dayCoverable > 0;
  /* 포토 에이전트가 실패했거나 후보가 없으면 선생님이 적은 한 줄로 이어 간다(12/04 결정 4: AI 제안이 실패해도 직접 써서 진행) */
  const suggestFailed = suggest.isError || (!!suggest.data && !cands.length);
  const failure = suggestionFailure(suggest.error);
  const row = "flex min-h-11 items-center gap-2 border-t border-sep py-2.5 text-callout first:border-t-0";
  return (
    <Frame title="알림장 만들기" step={0} stage={suggest.isPending ? "finding" : suggestFailed ? "failed" : "gather"} back={back} head={
      suggest.isPending ? { back: () => navigate("/teacher/home"), label: AGENT.photo, text: "오늘 활동 글을\n준비하고 있어요", on: "scan2",
          /* 12/08: 무엇을 넣고 무엇이 나오는지 + 대표 사진과 활동 찾기 사진의 차이 */
          sub: `정리된 사진 ${usable.length}장과 선생님 기록을 바탕으로, 활동 글 후보를 만들어요.` }
      : suggestFailed ? { back: () => navigate("/teacher/home"), label: AGENT.photo, text: "활동을 찾지 못했어요", sub: skipNotice || failure.message, on: null }
      : noPhotos ? { back: () => navigate("/teacher/home"), text: "오늘 반에서 한 활동을\n적어 주세요", sub: "모든 아이 초안의 첫 문장이 돼요." }
      /* 12/08 성주: 포토 에이전트 줄은 큰 요청 바로 밑에 */
      : { back: () => navigate("/teacher/home"), text: <>오늘 사진 <Hl>{dayCount}장</Hl> 중{"\n"}알림장에 쓸 대표 사진을 골라 주세요</>,
          sub: dayUsable > 0 ? <AiLine who={AGENT.photo}>{dayBlurry > 0 ? `흐린 사진 ${dayBlurry}장을 제외했어요.` : `사진 ${dayUsable}장을 쓸게요.`}</AiLine> : undefined }
    }>
      {suggest.isPending ? null : <>
      {SHOW_OPTIONAL_FEATURES && !suggestFailed && <PhotosCard cid={cid} date={date} picked={photoIds} onPick={setPhotoIds} cover={cover} onCover={setCover} families={families} hideHead />}
      <StepCard id="step-gathered" title="오늘 모인 기록">
        <Link to="/teacher/records" className={row}>
          <span className="w-20 shrink-0 text-footnote text-ink2">관찰 기록</span>
          <b className="tabular-nums">{recorded.length}명</b>
          <span className="min-w-0 flex-1 truncate text-footnote text-ink2">{families > recorded.length ? `${families - recorded.length}명은 아직 없어요` : ""}</span>
          <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
        </Link>
        {/* 12/08: 보호자 요청은 누구의 무엇인지까지, 누르면 투약·귀가 목록. 식단은 식단표의 오늘 메뉴(홈 '오늘 식단'과 같은 데이터) */}
        {careToday.length ? (
          <Link to="/teacher/care" className={row}>
            <span className="w-20 shrink-0 text-footnote text-ink2">보호자 요청</span>
            <b className="min-w-0 flex-1 truncate">{careToday.slice(0, 2).map((r) => `${r.child_name ?? kidName(r.child_id) ?? ""} ${r.type === "medication" ? "투약" : "귀가"}`.trim()).join(" · ")}{careToday.length > 2 ? ` 외 ${careToday.length - 2}` : ""}</b>
            <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
          </Link>
        ) : (
          <div className={row}><span className="w-20 shrink-0 text-footnote text-ink2">보호자 요청</span><b>없어요</b></div>
        )}
        <div className={row}>
          <span className="w-20 shrink-0 text-footnote text-ink2">식단</span>
          {meal.data?.today ? <b className="min-w-0 flex-1 truncate">{[meal.data.lunch, meal.data.snack].filter(Boolean).join(" · ")}</b> : <span className="text-footnote text-ink2">{meal.isLoading ? "불러오는 중" : "식단표에 오늘 식단이 없어요"}</span>}
        </div>
      </StepCard>
      <StepCard id="step-line" title={noPhotos ? "오늘 반 활동" : "반 활동 한 줄"} tag={noPhotos || suggestFailed ? "필수" : "선택"} tone={noPhotos || suggestFailed ? "req" : "plain"}>
        <input id="note-activities" aria-label="오늘 반 활동" maxLength={2000} value={manual} onChange={(e) => setManual(e.target.value)} placeholder="예: 낙엽을 살펴보고 왕관을 만들었어요" className={`${field} h-12 ${err && !manual.trim() ? "border-danger" : ""}`} />
      </StepCard>
      {/* 12/08: 준비물은 자료 단계에서 입력(반 활동 한 줄 바로 아래). 확정 화면에서는 결과와 '고치기'만 */}
      <StepCard id="step-prep" title="가정에 부탁할 준비물" tag="선택">
        <input id="note-supplies" aria-label="가정에 부탁할 준비물" value={supplies} maxLength={2000} onChange={(e) => setSupplies(e.target.value)} placeholder="예: 금요일 숲 체험에 운동화를 보내 주세요" className={`${field} h-12`} />
        <p className="mt-1.5 text-footnote text-ink2">준비물이 없으면 비워 두세요.</p>
      </StepCard>
      </>}
      {/* 포토 에이전트가 찾는 동안: 단계 머리의 '온'이 말하고, 아래는 나올 후보 카드 모양 스켈레톤 */}
      {suggest.isPending && (
        <section aria-busy className="mt-5 m-fade">
          <div className="grid gap-2" aria-hidden>
            {[0, 1, 2].map((i) => (
              <div key={i} className="rounded-2xl border-[1.5px] border-sep p-3">
                <span className="skel block h-4 w-1/3 rounded-md" />
                <span className="skel mt-2 block h-3.5 w-11/12 rounded-md" />
                <span className="skel mt-1.5 block h-3.5 w-2/3 rounded-md" />
                <span className="mt-2.5 flex gap-1.5"><span className="skel size-14 rounded-lg" /><span className="skel size-14 rounded-lg" /></span>
              </div>
            ))}
          </div>
        </section>
      )}
      {err && <p role="alert" className="mt-2 text-footnote font-medium text-danger">{err}</p>}
      <Dock reason={noPhotos && !manual.trim() ? "활동을 적어 주세요" : needCover ? "대표 사진 1장을 골라 주세요" : undefined}>
        {noPhotos ? (
          <PrimaryButton disabled={!manual.trim()} onClick={() => setStage("confirm")}>다음</PrimaryButton>
        ) : suggestFailed ? (
          <>
            {failure.canRetry && <PrimaryButton disabled={needCover} onClick={find} loading={suggest.isPending}>다시 찾기</PrimaryButton>}
            <SubButton tone="tint" className="h-12 w-full" disabled={needCover} onClick={() => { if (manual.trim()) setStage("confirm"); else { setErr("오늘 반 활동을 한 줄 이상 적어 주세요. 모든 아이 초안의 첫 문장이 돼요."); document.getElementById("note-activities")?.focus(); } }}>활동 글 직접 적고 계속</SubButton>
            {failure.canRetry && <Link to="/teacher/photos?return=notes" className="mx-auto inline-flex min-h-11 items-center text-footnote font-semibold text-accent-ink active:opacity-70">활동 사진에 사진 더 넣기</Link>}
          </>
        ) : (
          <>
            {/* 버튼 위 안내는 한 줄만: 잠겼으면 잠긴 이유(Dock reason), 풀렸으면 넘김 문장(12/07 통일) */}
            <PrimaryButton disabled={needCover} onClick={fresh ? () => setStage("pick") : find} loading={suggest.isPending}>{fresh ? "활동 후보 다시 보기" : cands.length ? "바뀐 내용으로 후보 다시 찾기" : "사진 속 활동 찾기"}</PrimaryButton>
          </>
        )}
      </Dock>
    </Frame>
  );
}

/* ── A-04 초안 만드는 중: 서버 상태(대기·작성 중·실패)만 한 줄로 (기초규칙 7.18 ②). 가짜 단계·타이머는 쓰지 않는다 ── */
function Progress({ jobId, onDone }: { jobId: string; onDone: () => void }) {
  const { user } = useSession();
  const cid = user!.classroom_ids[0];
  const date = todayKST();
  const qc = useQueryClient();
  const job = useDraftJob(jobId);
  const regen = useRegenerate();
  const kids = useChildren(cid);
  const { records } = useRecords(cid, date);
  const st = job.data?.draft_status ?? "queued";
  const [activityCount] = useState(() => { try { return Number(sessionStorage.getItem("yuchion.lastActivityCount") ?? 0); } catch { return 0; } });
  /* 알림장 에이전트는 관찰 기록(메모)이 있는 아이만 쓴다. 기록이 없는 아이는 반 활동만 들어간다 */
  const written = (kids.data ?? []).filter((k) => records[k.id]?.length).length;
  /* queued·running이 시작한 지 300초(DAILY_NOTE_WRITER_TIMEOUT)를 넘기면 서버가 다시 접수할 수 있다 (3.26) */
  const [late, setLate] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setLate(true), 300_000);
    return () => clearTimeout(t);
  }, []);
  useEffect(() => {
    if (st === "succeeded") qc.invalidateQueries({ queryKey: ["notes", cid, date] }).then(onDone);
  }, [st, qc, cid, date, onDone]);
  return (
    <Frame title="알림장 만들기" step={2} stage="progress" >
      {st === "failed" && <MissingNotes />}
      {st === "failed" ? (
        /* 12/08 성주 시안: 실패는 카드 한 장(무슨 일 · 무엇이 남았는지 · 같은 입력으로 다시). 같은 작업을 다시 접수한다(regen) */
        <section className="mt-4 grid gap-1.5 rounded-[22px] bg-card p-4 shadow-card">
          <h2 className="font-display text-[22px] font-bold leading-[1.36]">초안을 만들지 못했어요</h2>
          <p className="text-callout text-ink2 text-pretty">{AGENT.note}의 응답을 받지 못했어요. 입력한 활동·준비물·아이별 기록은 저장돼 있어요.</p>
          <div className="mt-3"><PrimaryButton onClick={() => regen.mutate(jobId)} loading={regen.isPending} disabled={regen.isPending}>같은 내용으로 다시 만들기</PrimaryButton></div>
        </section>
      ) : (
        /* 12/04 시안 4: AI가 일하는 동안 '온'(서버 상태로 눈 동작) + 알림장 에이전트 → 체크 에이전트 → 선생님 역할 순서. 단계는 서버가 주지 않아 차례로 켜지 않는다 */
        <section className="mt-4 rounded-[22px] bg-card p-4 shadow-card">
          <h2 className="font-display text-headline font-bold">{AGENT.note}가 아이별 초안을 쓰고 있어요</h2>
          {/* 12/07: '온'은 대기·작성 모두 둘러보기 눈 동작만, 보라 칸은 숨 쉬듯 빛남 */}
          <div role="status" aria-live="polite" className="mt-3 flex items-center gap-3 rounded-2xl bg-lav-tint px-3.5 py-3">
            <SymbolMark motion="scan2" className="size-11 shrink-0" />
            <div className="min-w-0">
              <b className="flex items-center gap-1 text-callout">
                {st === "queued" ? "접수했어요" : "작성·검사 중"}
                {st !== "queued" && <span aria-hidden className="ml-0.5 inline-flex gap-0.5">{[0, 1, 2].map((i) => <i key={i} className="size-1.5 rounded-full bg-lav [animation:y-dot_1.2s_ease-in-out_infinite]" style={{ animationDelay: `${i * 0.15}s` }} />)}</span>}
              </b>
              <span className="block text-footnote text-ink2">{written ? `${written}명` : "아이별"} · 다른 화면으로 가도 계속 만들어요</span>
            </div>
          </div>
          <ol className="mt-2">
            {([
              ["알림장", `${AGENT.note}가 써요`, (activityCount ? `확정한 활동 ${activityCount}개와 관찰 기록으로 아이마다 써요.` : "확정한 활동과 관찰 기록으로 아이마다 써요."), "ai"],
              /* 12/08: 서버 초안 작성(runner)이 선생님이 확정한 말투 기억(최대 8개)을 함께 넘긴다 */
              ["기억", `${AGENT.memory}가 말투를 알려 줘요`, "선생님이 확정해 둔 말투가 있으면 작성에 참고해요.", "ai"],
              ["체크", `${AGENT.checker}가 대조해요`, "메모에 없는 말 · 다른 아이 이름 · 빠진 요청을 찾아요.", "ai"],
              ["나", "남은 것만 선생님께", "완료되면 확인이 필요한 아이부터 살펴보고 보내요.", "me"],
            ] as const).map(([tag, title, text, who], i) => (
              <li key={tag} className="relative grid grid-cols-[40px_1fr] gap-3 py-3">
                {i < 3 && <span aria-hidden className="absolute bottom-[-6px] left-[19px] top-[52px] w-0.5 bg-sep" />}
                {/* AI 역할은 '온'(7.18), 선생님은 회색 '나'(12/07 통일) */}
                {who === "ai" ? <span className="grid size-10 place-items-center"><SymbolMark motion="blink" className="size-8" /></span> : <span className="grid size-10 place-items-center rounded-xl bg-fill text-footnote font-bold text-ink">{tag}</span>}
                <span className="min-w-0">
                  <b className="block text-callout">{title}</b>
                  <span className="mt-0.5 block text-footnote text-ink2 text-pretty">{text}</span>
                </span>
              </li>
            ))}
          </ol>
          {written > 0 && kids.data && kids.data.length > written && <p className="mt-1 text-footnote text-ink2">기록이 없는 {kids.data.length - written}명은 반 활동과 식단만 들어가요.</p>}
          {/* 아이별 초안이 들어올 자리(스켈레톤). 끝나면 이 자리가 확인 화면 목록으로 바뀐다(12/07 스켈레톤 통일) */}
          {kids.data && kids.data.length > 0 && (
            <div aria-hidden className="mt-4 border-t border-sep pt-3">
              <p className="mb-2 text-footnote font-semibold text-ink2">아이별 초안 {kids.data.length}명</p>
              <ul className="overflow-hidden rounded-2xl border border-sep">
                {kids.data.slice(0, 4).map((k, i) => (
                  <li key={k.id} style={{ "--i": i * 3 } as React.CSSProperties} className="flex items-center gap-3 px-3 py-2.5 [&+&]:border-t [&+&]:border-sep">
                    <TeacherAvatar name={k.display_name} photo={k.profile_photo} />
                    <span className="min-w-0 flex-1">
                      <span className="skel block h-3.5 w-1/4 rounded-md" />
                      <span className="skel mt-1.5 block h-3 w-4/5 rounded-md" />
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {late && st !== "succeeded" && (
            <div className="mt-3 flex items-center justify-between gap-2 rounded-md bg-g p-3 text-footnote">
              <span>오래 걸리고 있어요. 멈춘 것 같으면 다시 접수할 수 있어요.</span>
              <SubButton small onClick={() => regen.mutate(jobId)} disabled={regen.isPending}>다시 만들기</SubButton>
            </div>
          )}
        </section>
      )}
      {st !== "failed" && (
        <Dock>
          <PrimaryButton disabled loading>
            만드는 중
          </PrimaryButton>
        </Dock>
      )}
    </Frame>
  );
}

/* ── A-05 걸린 아이만: 체크 에이전트가 짚은 아이 → 기록 없는 아이 → 검사 통과(접힘) ── */
function Review({ notes }: { notes: DailyNote[] }) {
  const { user } = useSession();
  const cid = user!.classroom_ids[0];
  const date = todayKST();
  const kids = useChildren(cid);
  const names = useMemo(() => Object.fromEntries((kids.data ?? []).map((k) => [k.id, k.display_name])), [kids.data]);
  const photos = useMemo(() => Object.fromEntries((kids.data ?? []).map((k) => [k.id, k.profile_photo])), [kids.data]);
  const { records, add } = useRecords(cid, date);
  const patch = usePatchNote(cid, date);
  const send = useSendNotes(cid, date);
  const toast = useToast();
  const navigate = useNavigate();
  const [sheet, setSheet] = useState(false);
  const [, setSentCount] = useState<number | null>(null);
  const [peek, setPeek] = useState(0); /* 보내기 시트에서 넘겨 보는 아이 */
  const [busy, setBusy] = useState(false);
  const [scan, setScan] = useState(false);
  const [writeFor, setWriteFor] = useState<DailyNote | null>(null);
  const lastWrite = useRef<DailyNote | null>(null);
  if (writeFor) lastWrite.current = writeFor;
  const shownWrite = writeFor ?? lastWrite.current; /* 닫히는 동안에도 시트를 둔다 */
  const regen = useRegenerate();
  const [regenSheet, setRegenSheet] = useState(false);
  const [inputId, setInputId] = useState(() => loadInputId(cid, date));
  /* 알림장 목록이 항목마다 input_id를 주므로, 다른 기기에서 만든 알림장도 이 값으로 이어 받는다 */
  const serverInputId = notes.find((n) => n.input_id)?.input_id;
  useEffect(() => {
    if (serverInputId && serverInputId !== inputId) { saveInputId(cid, date, serverInputId); setInputId(serverInputId); }
  }, [serverInputId, inputId, cid, date]);
  /* 보내기가 409 NOTE_BATCH_BLOCKED로 막혔을 때 details.blocked[]를 보여 준다. 빈 목록은 초안 작업이 만드는 중(queued·running)이거나 실패(failed)일 때 온다 (3.19) */
  const draftJob = useDraftJob(inputId ?? undefined);
  const [blocked, setBlocked] = useState<{ note_id: string; child_id: string; open_checks?: { problem?: string }[] }[] | null>(null);

  /* 다시 만들기: 보낸 알림장이 하나라도 있으면 서버가 409 INVALID_TRANSITION으로 막는다 (API 3.26) */
  const runRegen = () => {
    if (!inputId) return;
    regen.mutate(inputId, {
      onSuccess: (r) => {
        setRegenSheet(false);
        setBlocked(null);
        toast({ kind: "ok", title: "초안을 다시 만들고 있어요", sub: r.kept_edited ? `고친 알림장 ${r.kept_edited}개는 그대로 두었어요` : undefined });
      },
      onError: (e) => {
        setRegenSheet(false);
        if (e instanceof ApiError && e.status === 409) toast({ kind: "error", title: "다시 만들 수 없어요", sub: "이미 보낸 알림장이 있어요. 보낸 알림장은 새로 만들 수 없어요" });
        else toast({ kind: "error", title: "초안을 다시 만들지 못했어요", sub: "관찰 기록은 그대로 있어요.\n잠시 뒤 다시 눌러 주세요", action: { label: "다시 시도", run: runRegen } });
      },
    });
  };
  const c = { needs_check: 0, draft: 0, ready: 0, sent: 0 };
  notes.forEach((n) => c[n.status]++);
  const allSent = c.sent === notes.length;
  const hasChild = (n: DailyNote) => n.content.items.some((i) => i.key === "child");
  const flagged = notes.filter((n) => n.status === "needs_check");
  /* AI 검사를 통과한 알림장(draft). 훑어보기 시트에서 본문을 보고 한 번에 확인한다(보지 않고 넘기는 버튼은 두지 않는다) */
  const clean = notes.filter((n) => n.status === "draft");
  const notReady = notes.filter((n) => n.status === "needs_check" || n.status === "draft").length;
  /* 검사 마침 = 알림장 에이전트가 쓰고 검사를 통과한 아이, 기록 없음 = 기록이 없어 반 활동만 들어간 아이(AI가 쓰지 않음) */
  /* 확인을 눌러도 숫자가 0으로 바뀌지 않게, 검사에 걸리지 않은 모든 알림장(확인 전·확인함)으로 센다 */
  const passed = notes.filter((n) => n.status === "draft" || n.status === "ready");
  const checked = passed.filter(hasChild).length;
  const noRecord = passed.length - checked;
  /* AI가 한 일(실제 상태 수로만): 알림장 에이전트가 쓴 초안 = 아이 줄이 있는 알림장, 체크 에이전트가 다시 쓰게 한 뒤에도 남은 문제 = return_limit */
  const aiWritten = notes.filter(hasChild).length;

  /* 한꺼번에 확인하는 API가 없어서 아이마다 PATCH를 차례로 부른다 */
  const cleanLock = useRef(false); /* 한 번에 확인을 두 번 눌러도 알림장마다 확인은 한 번만 보낸다 */
  const confirmClean = async () => {
    if (cleanLock.current) return;
    cleanLock.current = true;
    setBusy(true);
    let ok = 0;
    for (const n of clean) {
      try {
        await patch.mutateAsync({ id: n.id, body: { confirm: true } });
        ok++;
      } catch {
        /* 실패한 아이는 목록에 남는다 */
      }
    }
    setBusy(false);
    cleanLock.current = false;
    setScan(false);
    toast({ kind: "ok", title: `${ok}명 알림장을 확인했어요` });
  };

  /* 기록 없는 아이에게 한 줄을 쓰면 오늘 기록에도 남기고, 그 아이 알림장에 child 줄로 넣는다 */
  const writing = useRef(new Set<string>()); /* 같은 아이에게 한 줄이 두 번 들어가 오늘 기록이 겹쳐 쌓이지 않게 */
  const writeLine = async (n: DailyNote, text: string) => {
    if (writing.current.has(n.id) || n.content.items.some((i) => i.key === "child")) return;
    writing.current.add(n.id);
    const items: NoteItem[] = [...n.content.items, { key: "child", label: "아이 메모", value: text, source: { type: "teacher_input" } }];
    try {
      /* 알림장에 들어간 뒤에 오늘 기록을 남긴다. 실패하고 다시 눌러도 기록이 두 번 쌓이지 않는다 */
      await patch.mutateAsync({ id: n.id, body: { content: { items } } });
    } catch (e) {
      toast({ kind: "error", title: "한 줄을 넣지 못했어요", sub: "쓴 내용은 그대로 있어요.\n연결을 확인하고 다시 눌러 주세요" });
      throw e;
    } finally {
      writing.current.delete(n.id);
    }
    add(n.child_id, text);
    toast({ kind: "ok", title: `${nameI(names[n.child_id] ?? "아이")} 한 줄을 넣었어요` });
  };

  const sendLock = useRef(false); /* 같은 순간 두 번 눌려도 발송 요청은 한 번만 보낸다 */
  const doSend = () => {
    if (sendLock.current) return;
    sendLock.current = true;
    send.mutate(undefined, {
      onSettled: () => { sendLock.current = false; },
      onSuccess: (r) => {
        setSheet(false);
        /* 토스트·홈 이동 대신 이 화면 맨 위 완료 카드로 결과를 보여 준다(12/04). 서버가 보낸 수를 그대로 쓴다 */
        setSentCount(r.sent_count);
      },
      onError: (e) => {
        setSheet(false);
        const isBlocked = e instanceof ApiError && e.code === "NOTE_BATCH_BLOCKED";
        const list = isBlocked ? (((e.details as { blocked?: typeof blocked })?.blocked ?? []) as NonNullable<typeof blocked>) : [];
        if (isBlocked) { setBlocked(list); draftJob.refetch(); }
        toast({
          kind: "error",
          title: isBlocked ? (list.length ? `확인이 안 끝난 알림장이 ${list.length}개 있어요` : "확인이 안 끝난 알림장이 있어요") : "알림장을 보내지 못했어요",
          sub: isBlocked ? "표시된 아이를 먼저 확인해 주세요" : "연결을 확인하고 다시 보내 주세요",
        });
      },
    });
  };

  /* 답장의 요청 ID로 받은함 카드를 찾는다. 아직 목록에 없으면 받은함으로 보낸다 */
  const allCards = useAllCards();
  const replyCard = (requestId: string) => {
    const card = allCards.find((c) => c.requestId === requestId);
    return card ? `/teacher/inbox/${card.id}` : "/teacher/inbox";
  };

  /* 목록 줄(7.5): 네모 이름표 + 이름 + 상태 색 글자 + 이유 한 줄 + ›. 처음 그릴 때 줄마다 차례로 들어온다(최대 8줄까지만 늦춤) */
  const row = (n: DailyNote, sub: string, right?: React.ReactNode, i = 0) => {
    const st = NOTE_STATUS[n.status];
    return (
      <li key={n.id} style={{ "--i": Math.min(i, 8) } as React.CSSProperties} className="flex min-h-16 items-center gap-3 px-3 py-2.5 [&+&]:border-t [&+&]:border-sep">
        <TeacherAvatar name={names[n.child_id] ?? "?"} photo={photos[n.child_id]} />
        <div className="min-w-0 flex-1">
        <Link to={`/teacher/notes/${n.id}`} className="block">
          <span className="flex items-baseline gap-2">
            <b className="text-headline font-semibold">{names[n.child_id] ?? "아이"}</b>
            {!(allSent && n.status === "sent") && <span className={`text-caption font-bold ${st.cls}`}>{st.label}</span>}
            {n.supplies_checked_at && <span className="shrink-0 text-caption font-bold text-accent">준비물 챙김</span>}
          </span>
          <span className="block truncate text-footnote text-ink2">{sub}</span>
        </Link>
          {!!n.replies?.length && (
            /* 학부모 답장은 새 문의로 접수되어 받은함 카드로 온다. 누르면 그 카드로 간다 */
            <Link to={replyCard(n.replies[n.replies.length - 1].request_id)} className="mt-0.5 flex items-center gap-1.5 text-footnote">
              <span className="shrink-0 text-caption font-bold text-accent-ink">답장 {n.replies.length}</span>
              <span className="min-w-0 truncate font-semibold text-accent-ink">{n.replies[n.replies.length - 1].body}</span>
            </Link>
          )}
        </div>
        {right ?? <Icon name="chevR" className="size-4 text-ink2" />}
      </li>
    );
  };

  /* 먼저 확인할 아이 줄: 무엇이 문제인지(problem) 크게, 할 일(action)은 아래, 누가 짚었는지(체크 에이전트 또는 보호자 요청) 칩으로 */
  const flaggedRow = (n: DailyNote, i: number) => {
    const first = n.open_checks[0];
    const care = first && (first.item_key === "medication" || first.item_key === "pickup");
    return (
      <li key={n.id} style={{ "--i": Math.min(i, 8) } as React.CSSProperties} className="[&+&]:border-t [&+&]:border-sep">
        <Link to={`/teacher/notes/${n.id}`} className="flex items-start gap-3 px-3 py-3 active:bg-g">
          <TeacherAvatar name={names[n.child_id] ?? "?"} photo={photos[n.child_id]} />
          <span className="min-w-0 flex-1">
            <span className="flex flex-wrap items-center gap-1.5">
              <b className="text-callout">{names[n.child_id] ?? "아이"}</b>
              {/* 5-가: '누가 짚었나' 배지는 한 모양(회색 + 아이콘) */}
              <span className="inline-flex h-5 shrink-0 items-center gap-1 rounded-[6px] bg-g pl-1 pr-1.5 text-caption font-bold text-ink2">
                {care ? <Icon name={first.item_key === "pickup" ? "handover" : "medication"} className="size-3.5" /> : <SymbolMark motion="blink2" className="size-3.5" />}
                {care ? (first.item_key === "pickup" ? "귀가 요청" : "투약 요청") : AGENT.checker}
              </span>
              {n.open_checks.length > 1 && <span className="text-caption font-bold text-ink2">외 {n.open_checks.length - 1}건</span>}
            </span>
            <span className="mt-0.5 block truncate text-callout font-semibold text-ink">{care ? "보호자 요청 문구와 처리 상태 확인" : first ? checkTitle(first) : "확인이 필요해요"}</span>
          </span>
          <span className="mt-1 inline-flex shrink-0 items-center gap-0.5 text-footnote font-semibold text-accent">확인<Icon name="chevR" className="size-4" /></span>
        </Link>
      </li>
    );
  };

  /* 발송 완료 문구의 앨범 문장은 오늘 가정에 보낸 사진이 없을 때만(이미 보냈으면 틀린 말) */
  const photosPublished = (useClassPhotos(cid, date).day.data?.items ?? []).some((p) => p.status === "published");
  const peekNote = notes[Math.min(peek, notes.length - 1)];
  return (
    <Frame title="알림장 확인" step={allSent ? 5 : notReady ? 3 : 4} stage={allSent ? "sent" : "review"} head={allSent ? { back: () => navigate("/teacher/home") } : {
      back: () => navigate("/teacher/home"),
      /* 보내려면 확인 전 모두(짚은 아이 + 훑어볼 아이)를 확인해야 한다(서버 NOTE_BATCH_BLOCKED). 제목과 아래 고정 칸이 같은 수를 말하게 */
      /* 12/07 성주: '확인해야 할 아이가 N명 있어요'처럼 직관적으로. 나머지 훑어볼 아이 수는 설명 줄에 */
      /* 12/08 성주·시안 31: '먼저 확인할 아이 N명' + 나머지 훑어볼 아이 수 */
      text: c.needs_check ? <>먼저 확인할 아이 <Hl>{c.needs_check}명</Hl></> : notReady ? <><Hl>{notReady}명</Hl>을 훑어보고{"\n"}확인해 주세요</> : <>모두 확인했어요{"\n"}이제 보낼 수 있어요</>,
      sub: c.needs_check && notReady > c.needs_check ? `나머지 ${notReady - c.needs_check}명도 훑어본 뒤 확인해야 보낼 수 있어요.` : undefined,
      on: "blink",
    }}>
      {/* 12/07 제안: AI가 한 일을 알림장 에이전트 → 체크 에이전트 순서로 실제 수와 함께, 21명을 한 막대로(검사 통과 · 반 활동만 · 확인 필요, 합이 전체) */}
      {!allSent && (
        /* 12/08 성주·시안 31: 초안 준비 결과 = 한 문장 + 칸 3개(검사 통과 · 먼저 확인 · 반 활동만, 합이 전체) */
        <section className="mt-4 rounded-[22px] bg-card p-4 shadow-card">
          <h3 className="font-display text-[18px] font-bold">초안 준비 결과</h3>
          <p className="mt-1 text-footnote text-ink2 text-pretty">{AGENT.note}가 아이 {aiWritten}명의 기록을 반영했어요. {AGENT.checker}가 {c.needs_check ? "확인할 문장을 찾았어요." : "확인을 마쳤어요."}</p>
          <ul className="mt-3 grid grid-cols-3 gap-1.5 text-center">
            {([["검사 통과", checked], ["먼저 확인", c.needs_check], ["반 활동만", noRecord]] as const).map(([label, v]) => (
              <li key={label} className="rounded-md bg-g px-1 py-2.5">
                <span className="block text-caption text-ink2">{label}</span>
                <b className="mt-0.5 block font-display text-[20px] tabular-nums">{v}명</b>
              </li>
            ))}
          </ul>
          {c.ready > 0 && <p className="mt-2 text-footnote text-ink2">확인함 <b className="tabular-nums text-ink">{c.ready}</b>명 · 남은 <b className="tabular-nums text-ink">{notReady}</b>명</p>}
        </section>
      )}

      {!allSent && <MissingNotes />}

      {blocked && !allSent && (
        <section role="alert" className="mt-3 rounded-2xl bg-danger-tint p-3 text-callout">
          <b className="text-danger">보내기가 막혔어요</b>
          {blocked.length ? (
            <ul className="mt-1.5 grid gap-1 text-footnote text-ink">
              {blocked.map((b) => (
                <li key={b.note_id}>
                  <Link to={`/teacher/notes/${b.note_id}`} className="font-semibold underline">{names[b.child_id] ?? "아이"}</Link>
                  <span className="text-ink2"> · {b.open_checks?.map((o) => o.problem).filter(Boolean).join(", ") || "확인 필요"}</span>
                </li>
              ))}
            </ul>
          ) : draftJob.data?.draft_status === "failed" ? (
            <div className="mt-1.5 grid gap-2">
              <p className="text-footnote text-ink2">초안을 만들지 못했어요. 관찰 기록은 그대로 있어요.</p>
              <SubButton small onClick={() => setRegenSheet(true)}>다시 만들기</SubButton>
            </div>
          ) : (
            <p className="mt-1 text-footnote text-ink2">초안이 아직 만들어지는 중이에요. 잠시 뒤 다시 보내 주세요.</p>
          )}
        </section>
      )}

      {!allSent && flagged.length > 0 && (
        <>
          <Label right={`${flagged.length}명`}>먼저 확인할 아이</Label>
          <ul className="overflow-hidden rounded-[22px] bg-card shadow-card">{flagged.map((n, i) => flaggedRow(n, i))}</ul>
        </>
      )}

      {!allSent && clean.length > 0 && (
        <>
          <Label>나머지 {clean.length}명 훑어보기</Label>
          <section className="rounded-[22px] bg-card p-3 shadow-card">
            <p className="mb-2.5 text-footnote text-ink2">아이별 문장을 보고 고칠 아이는 따로 열 수 있어요.</p>
            <div className="flex items-center gap-2.5">
              {/* 이름표가 두 글자라 겹치면 읽히지 않아서 나란히 둔다(12/07) */}
              <span className="flex shrink-0 gap-1">
                {clean.slice(0, 4).map((n) => (
                  <TeacherAvatar key={n.id} name={names[n.child_id] ?? "?"} photo={photos[n.child_id]} size={32} />
                ))}
              </span>
              {clean.length > 4 && <span className="min-w-0 truncate text-footnote text-ink2">외 {clean.length - 4}명</span>}
            </div>
            <SubButton tone="tint" className="mt-2.5 h-11 w-full" onClick={() => setScan(true)}>{clean.length}명 훑어보고 확인하기</SubButton>
          </section>
        </>
      )}

      {!allSent && c.ready > 0 && (
        <>
          <Label right={`${c.ready}명`}>확인함</Label>
          <ul className="overflow-hidden rounded-[22px] bg-card shadow-card">{notes.filter((n) => n.status === "ready").map((n, i) => row(n, n.content.items.find((x) => x.key === "child")?.value ?? "반 활동만 들어갔어요", undefined, i))}</ul>
        </>
      )}

      {/* 다시 만들기는 예외 기능이라 맨 아래 작은 글씨로만. 대표 사진은 보내기 시트에서 확인한다 */}
      {!allSent && inputId && c.sent === 0 && (
        <button type="button" onClick={() => setRegenSheet(true)} className="mx-auto mt-6 block text-footnote font-semibold text-ink2 underline underline-offset-2">초안이 이상하면 다시 만들기</button>
      )}

      {/* 12/07 제안: 완료를 크게 · 보호자가 받은 모습 바로 · 다음 할 일 버튼 · 보낸 목록은 접기 */}
      {allSent && (
        <>
          <section className="mt-4 grid justify-items-center gap-1.5 rounded-[22px] bg-card px-5 py-6 text-center shadow-card">
            <span className="relative mb-2">
              <SymbolMark motion="blink" className="size-20" />
              <span className="absolute -bottom-1 -right-1.5 grid size-8 place-items-center rounded-full bg-accent text-white ring-[3px] ring-card"><Icon name="check" className="size-5" /></span>
            </span>
            <b className="font-display text-title2">알림장을 가정에 보냈어요</b>
            <p className="max-w-[300px] text-footnote text-ink2 text-pretty">홈의 오늘의 알림장에서 언제든 다시 볼 수 있어요.{photosPublished ? "" : " 아이별 사진 앨범은 아직 공개하지 않았어요."}</p>
          </section>
          {serverInputId && <NoteDelivery inputId={serverInputId} versions={notes.map((n) => n.version)} />}
          {/* 3o3식 완료: 다음 할 일 두 버튼(아이 사진 따로 보내기 · 홈으로) */}
          <Dock>
            <div className={`grid gap-2 ${SHOW_OPTIONAL_FEATURES ? "grid-cols-2" : ""}`}>
              {SHOW_OPTIONAL_FEATURES && <SubButton tone="tint" className="h-[52px]" onClick={() => navigate("/teacher/photos?send=1")}>아이 사진 따로 보내기</SubButton>}
              <PrimaryButton onClick={() => navigate("/teacher/home")}>홈으로</PrimaryButton>
            </div>
          </Dock>
          <details className="mt-4 rounded-[22px] bg-card shadow-card">
            <summary className="flex min-h-12 cursor-pointer items-center justify-between px-3.5 text-callout font-semibold">보낸 알림장 {c.sent}명 보기<Icon name="chevR" className="size-4 text-ink2" /></summary>
            <ul className="border-t border-sep">{notes.map((n, i) => row(n, n.content.items.find((x) => x.key === "child")?.value ?? "반 활동만 들어갔어요", undefined, i))}</ul>
          </details>
        </>
      )}

      {/* 보내기는 반 전체 한 번(서버 409 NOTE_BATCH_BLOCKED, 기획서 AC-04). 버튼 위엔 남은 수 한 줄만(12/02 흐름 다듬기 1B, 위 목록과 겹치지 않게) */}
      {!allSent && (
        <Dock reason={notReady ? `${notes.length}명 모두 확인해야 보낼 수 있어요` : `${notes.length}명 모두 확인했어요`} reasonIcon={notReady ? "lock" : "check"}>
          <PrimaryButton disabled={!!notReady} onClick={() => setSheet(true)}>
            {notes.length}명에게 보내기
          </PrimaryButton>
        </Dock>
      )}

      {/* 통과한 아이 훑어보기 (12/02 시안 2A): 본문을 보고 한 번에 확인, 고칠 아이는 눌러서 들어간다 */}
      <Sheet open={scan} onClose={() => setScan(false)} title={`확인 전 ${clean.length}명 훑어보기`}>
        <p className="-mt-1 text-footnote text-ink2">아이마다 반 활동과 그 아이 내용이 들어갔어요. 고칠 아이는 눌러 주세요.</p>
        <ul className="grid max-h-[52dvh] gap-2 overflow-auto">
          {clean.map((n) => {
            const own = n.content.items.find((i) => i.key === "child")?.value;
            const day = n.content.items.find((i) => i.key === "day")?.value;
            return (
              <li key={n.id} className="rounded-xl border border-sep p-3">
                <Link to={`/teacher/notes/${n.id}`} className="flex items-center gap-2">
                  <TeacherAvatar name={names[n.child_id] ?? "?"} photo={photos[n.child_id]} size={32} />
                  <b className="flex-1 text-callout">{names[n.child_id] ?? "아이"}</b>
                  <span className="text-caption font-semibold text-accent-ink">고치기 ›</span>
                </Link>
                <p className="mt-1.5 line-clamp-2 text-footnote">{noMd(own ?? day ?? "")}</p>
                {!own && (
                  <button type="button" onClick={() => setWriteFor(n)} className="mt-1 text-caption font-semibold text-accent-ink">반 활동만 들어갔어요 · 내용 추가</button>
                )}
              </li>
            );
          })}
        </ul>
        <PrimaryButton loading={busy} disabled={!clean.length} onClick={confirmClean}>{clean.length}명 확인했어요</PrimaryButton>
      </Sheet>

      {/* A-07 일괄 발송 시트 */}
      <Sheet open={sheet} onClose={() => setSheet(false)} title={`${notes.length}명에게 한 번에 보내기`}>
        <p className="-mt-1 text-footnote text-ink2">보호자가 받을 모습을 확인해 주세요. 보낸 뒤에는 정정으로 고칠 수 있어요.</p>
        {peekNote && (
          <div className="grid gap-2">
            <div className="flex items-center justify-between text-callout font-semibold">
              <span>{nameI(names[peekNote.child_id] ?? "아이")} 보호자가 받는 알림장</span>
              <span className="flex items-center gap-1 text-footnote text-ink2">
                <button type="button" aria-label="앞 아이" disabled={peek === 0} onClick={() => setPeek((v) => Math.max(0, v - 1))} className="grid size-8 place-items-center rounded-md bg-fill font-bold text-ink disabled:opacity-40">‹</button>
                <span className="tabular-nums">{peek + 1} / {notes.length}</span>
                <button type="button" aria-label="다음 아이" disabled={peek >= notes.length - 1} onClick={() => setPeek((v) => Math.min(notes.length - 1, v + 1))} className="grid size-8 place-items-center rounded-md bg-fill font-bold text-ink disabled:opacity-40">›</button>
              </span>
            </div>
            <div key={peekNote.id} className="m-fade max-h-[38dvh] overflow-auto rounded-lg border border-sep bg-card p-3">
              <NotePhotos photos={peekNote.photos} />
              {/* 12/08 시안 36: 항목 사이 구분선, 투약·귀가는 처리 상태(서버 request_status) */}
              <ul className="mt-2">
                {peekNote.content.items.filter((it) => it.value.trim()).map((it, i) => (
                  <li key={i} className="border-t border-sep py-2 text-callout first:border-t-0">
                    <span className="flex items-center gap-1.5">
                      <b className="text-footnote text-ink2">{it.key === "child" ? `${names[peekNote.child_id] ?? "아이"} 이야기` : itemLabel(it)}</b>
                      {careStatusText(it) && <span className="rounded-md bg-tint px-1.5 text-caption font-bold text-accent-ink">{careStatusText(it)}</span>}
                    </span>
                    {noMd(it.value)}
                  </li>
                ))}
              </ul>
            </div>
          </div>
        )}
        {/* 12/08 성주: 공통·아이별로 가는 것을 맨 아래 고정 안내로 */}
        <p className="rounded-md bg-tint px-3 py-2 text-footnote text-accent-ink">대표 사진·오늘 활동·준비물은 공통으로 가요. 아이별 이야기와 보호자 요청·처리 상태는 해당 보호자에게만 보여요.</p>
        <div className="grid grid-cols-[5fr_7fr] gap-2">
          <SubButton tone="tint" className="h-[52px]" onClick={() => setSheet(false)}>
            계속 확인하기
          </SubButton>
          <PrimaryButton onClick={doSend} loading={send.isPending}>
            {notes.length}명에게 보내기
          </PrimaryButton>
        </div>
      </Sheet>

      <Sheet open={regenSheet} onClose={() => setRegenSheet(false)} title="초안 다시 만들기">
        <p className="text-callout text-ink2">내가 고친 알림장과 이미 확인한 알림장은 그대로 두고, 나머지만 새로 써요.</p>
        <p className="rounded-md bg-g p-3 text-footnote text-ink2">처음 접수한 반 활동·준비물·아이별 메모로 다시 만들어요. 그 뒤에 새로 쓴 관찰 기록은 반영되지 않으니, 필요한 내용은 아이 상세에서 직접 추가해 주세요. 식단과 보호자 요청은 다시 모아요.</p>
        <div className="grid grid-cols-[1fr_2fr] gap-2">
          <SubButton tone="tint" className="h-[52px]" onClick={() => setRegenSheet(false)}>취소</SubButton>
          <PrimaryButton loading={regen.isPending} onClick={runRegen}>
            다시 만들기
          </PrimaryButton>
        </div>
      </Sheet>

      {shownWrite && (
        <RecordSheet
          key={shownWrite.id}
          open={!!writeFor}
          name={names[shownWrite.child_id] ?? "아이"}
          entries={records[shownWrite.child_id] ?? []}
          onClose={() => setWriteFor(null)}
          onSave={(t) => writeLine(shownWrite, t)}
        />
      )}
    </Frame>
  );
}
