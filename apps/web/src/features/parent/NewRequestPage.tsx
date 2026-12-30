import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { TYPE_LABEL, useCreateRequest, useMyRequests, usePickupGuardians, type CareInput, type RequestType } from "@/api/requests";
import { Icon } from "@/components/Icon";
import { ScreenTop } from "@/components/ScreenTop";
import { useSession } from "@/app/session";
import { isClosed } from "./parts";
import { RequestThread } from "./RequestDetailPage";
import { BuddyLine, BuddyThinking, Mine, Quick } from "./chat";

const TYPES: RequestType[] = ["inquiry", "consultation", "complaint", "medication", "pickup"];
const isRequestType = (value: string | null): value is RequestType => TYPES.some((type) => type === value);

/** 종류를 고른 뒤 버디가 하는 안내(정해진 문구, AI 대화 아님) */
const GUIDE: Record<RequestType, string> = {
  inquiry: "궁금한 점을 편하게 적어 주세요. 선생님이 확인하고 답해 드려요.",
  consultation: "상담하고 싶은 내용과 편한 때를 적어 주세요. 고를 수 있는 시간이 나오면 알려 드려요.",
  complaint: "불편했던 점을 적어 주세요. 선생님이 확인하고 답해 드려요.",
  medication: "투약 내용을 하나씩 여쭤볼게요. 모르는 칸은 건너뛰어도 선생님이 다시 물어봐요.",
  pickup: "오늘 누가 데리러 오는지 하나씩 여쭤볼게요.",
};

/**
 * 투약·귀가는 버디가 한 칸씩 묻는다(12/03 대화 3A). 양·시간은 보호자가 쓴 그대로 보내고 AI가 짐작하지 않는다(NFR-03).
 * key "who"는 등록 보호자 고르기, "body"는 선생님께 남길 말(서버 필수)이다.
 */
type Ask = { key: keyof CareInput | "who" | "body"; q: string; placeholder: string; quick?: string[]; skip?: boolean };
const ASKS: Partial<Record<RequestType, Ask[]>> = {
  medication: [
    { key: "medication_name", q: "어떤 약을 먹여야 하나요?", placeholder: "예: 해열 시럽" },
    { key: "medication_time", q: "언제 먹이면 될까요?", placeholder: "예: 점심 먹고, 12:30", quick: ["점심 먹고", "간식 먹고"], skip: true },
    { key: "medication_dose", q: "얼마나 먹이면 될까요? 약 봉투에 적힌 대로 적어 주세요.", placeholder: "예: 2.5ml", skip: true },
    { key: "body", q: "선생님께 남길 말을 적어 주세요.", placeholder: "예: 점심 먹고 시럽 먹여 주세요" },
  ],
  pickup: [
    { key: "who", q: "누가 데리러 오나요?", placeholder: "" },
    { key: "pickup_name", q: "데리러 오는 분 이름을 알려 주세요. 등록되지 않은 분이면 선생님이 한 번 더 확인해요.", placeholder: "예: 김미영" },
    { key: "pickup_relation", q: "아이와 어떤 관계인가요?", placeholder: "예: 이모", quick: ["할머니", "할아버지", "이모", "삼촌"] },
    { key: "pickup_time", q: "몇 시쯤 오시나요?", placeholder: "예: 16:30", skip: true },
    { key: "body", q: "선생님께 남길 말을 적어 주세요.", placeholder: "예: 오늘은 이모가 데리러 가요" },
  ],
};

/* 같은 기기를 여러 보호자가 쓸 수 있어 사용자별로 쓰던 대화를 나눠 저장한다. */
export const DRAFT_PREFIX = "yuchion.newRequest";
type Draft = { type: RequestType; care: CareInput; done: string[]; body: string; child?: string };
const loadDraft = (key: string | null): Draft | null => {
  if (!key) return null;
  try {
    localStorage.removeItem(DRAFT_PREFIX);
    const v = JSON.parse(localStorage.getItem(key) ?? "null");
    return v && isRequestType(v.type) ? { type: v.type, care: v.care ?? {}, done: Array.isArray(v.done) ? v.done : [], body: typeof v.body === "string" ? v.body : "", child: typeof v.child === "string" ? v.child : undefined } : null;
  } catch {
    return null;
  }
};

/**
 * P-03 유치온 친구(가운데 탭): 새 요청 하나를 대화로 보낸다(12/03 대화 1A·2A·3A).
 * 버디가 먼저 종류를 묻고(서버는 종류가 꼭 있어야 한다) → 문의·상담·민원은 한 번에 적어 보내고, 투약·귀가는 한 칸씩 묻는다.
 * 보내면 그 요청의 대화(요청 상세)로 넘어간다. 지난 대화는 요청 탭에서 연다.
 */
export function NewRequestPage() {
  const [params, setParams] = useSearchParams();
  /* 보낸 요청(?r=ID): 탭을 옮기지 않고 이 대화 아래에 그 요청의 상태·답·이어서 말하기를 붙인다 */
  const thread = params.get("r");
  const prev = params.get("prev");
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<{ children: { id: string; display_name: string }[] }>("/api/v1/me") });
  const reqs = useMyRequests();
  const create = useCreateRequest();
  const { user } = useSession();
  const draftKey = user ? `${DRAFT_PREFIX}.${user.id}` : null;
  const saved = useMemo(() => (prev ? null : loadDraft(draftKey)), [prev, draftKey]);
  const asked = params.get("type");
  const [type, setType] = useState<RequestType | null>(isRequestType(asked) ? asked : saved?.type ?? null);
  const [care, setCare] = useState<CareInput>(saved?.care ?? {});
  const [done, setDone] = useState<string[]>(saved?.done ?? []);
  const [text, setText] = useState(saved?.body ?? "");
  const [childId, setChildId] = useState<string | undefined>(saved?.child);
  const [err, setErr] = useState("");
  /* 보내는 동안(서버가 AI로 분류하느라 10초 넘게 걸릴 수 있다) 내 말은 바로 말풍선으로 올리고 입력창은 비운다. 실패하면 되돌린다 */
  const [pending, setPending] = useState("");
  const sent = useRef(false);
  const end = useRef<HTMLDivElement>(null);
  const kids = me.data?.children ?? [];
  const child = kids.find((kid) => kid.id === childId) ?? (kids.length === 1 ? kids[0] : undefined);
  const guardians = usePickupGuardians(type === "pickup" ? child?.id : undefined).data ?? [];
  const openCount = (reqs.data?.items ?? []).filter((r) => (r.type === "inquiry" || r.type === "consultation" || r.type === "complaint") && !isClosed(r.status)).length;

  /* 귀가에서 등록 보호자나 통학버스를 고르면 이름·관계 칸은 묻지 않는다 */
  const asks = (ASKS[type ?? "inquiry"] ?? []).filter((a) => !((care.pickup_guardian_id || care.pickup_method === "bus") && (a.key === "pickup_name" || a.key === "pickup_relation")));
  const current = type ? (ASKS[type] ? asks.find((a) => !done.includes(a.key)) : ({ key: "body", q: "", placeholder: type === "consultation" ? "예: 다음 주 오후에 상담하고 싶어요" : type === "complaint" ? "예: 오늘 아침 버스가 늦게 왔어요" : "예: 내일 준비물이 있나요?" } as Ask)) : undefined;
  const ready = !!type && !!ASKS[type] && !current;

  useEffect(() => {
    if (sent.current) return;
    try {
      if (!draftKey) return;
      if (type) localStorage.setItem(draftKey, JSON.stringify({ type, care, done, body: text || pending, child: child?.id })); // 보내는 중에 앱이 꺼져도 글이 남게 pending도 적는다
      else localStorage.removeItem(draftKey);
    } catch {
      /* 저장이 막혀도 이번 화면에서는 계속 쓸 수 있다 */
    }
  }, [type, care, done, text, pending, child?.id, draftKey]);
  useEffect(() => {
    if (!type || (done.length === 0 && !thread)) return;
    const timer = window.setTimeout(() => {
      const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      end.current?.scrollIntoView({ block: "end", behavior: reducedMotion ? "instant" : "smooth" });
    }, 60);
    return () => window.clearTimeout(timer);
  }, [type, done.length, thread]);

  const answer = (value: string) => {
    if (!current) return;
    const v = value.trim();
    if (current.key === "body") {
      if (!v) return setErr("한 줄 이상 적어 주세요.");
      setErr("");
      if (!ASKS[type!]) { setPending(v); setText(""); return send(v); }
      setText(v);
    } else if (current.key !== "who") setCare((c) => ({ ...c, [current.key]: v || undefined }));
    setDone((d) => [...d, current.key]);
    if (current.key !== "body") setText("");
  };
  const pickGuardian = (id?: string, name?: string) => {
    if (id === "bus") {
      setCare((c) => ({ ...c, pickup_method: "bus", pickup_guardian_id: undefined, pickup_name: undefined, pickup_relation: undefined }));
      setDone((d) => [...d, "who"]);
      return;
    }
    setCare((c) => ({ ...c, pickup_method: "person", pickup_guardian_id: id, pickup_name: name }));
    setDone((d) => [...d, "who"]);
  };
  const restart = () => { sent.current = false; setType(null); setCare({}); setDone([]); setText(""); setErr(""); if (thread || prev) setParams({}, { replace: true }); };
  /* 투약·귀가 마지막 말에 쓸 수 있는 한 줄(칸에 적은 것을 그대로 이어 붙임, 보호자가 눌러야 쓴다) */
  const suggestion = type === "medication"
    ? [care.medication_name, care.medication_time, care.medication_dose].filter(Boolean).join(", ") + (care.medication_name ? " 먹여 주세요" : "")
    : type === "pickup" && care.pickup_method === "bus"
      ? `${care.pickup_time ? `${care.pickup_time}에 ` : "오늘은 "}통학버스로 하원해요`
      : type === "pickup" && (care.pickup_name || care.pickup_relation)
      ? `${care.pickup_time ? `${care.pickup_time}에 ` : "오늘은 "}${care.pickup_relation || care.pickup_name}${care.pickup_relation && care.pickup_name ? `(${care.pickup_name})` : ""}가 데리러 가요`
      : "";

  const send = (body: string) => {
    if (!type) return;
    if (!child) return setErr(kids.length > 1 ? "누구의 요청인지 먼저 골라 주세요." : "아이 정보를 불러오지 못했어요. 잠시 뒤 다시 눌러 주세요.");
    setErr("");
    const fields = Object.fromEntries(Object.entries(care).filter(([, v]) => String(v ?? "").trim()).map(([k, v]) => [k, String(v).trim()]));
    const dropDraft = () => {
      try {
        /* 답이 오기 전에 다른 화면으로 갔다가 새 글을 쓰고 있으면 그 글은 지우지 않는다 */
        if (draftKey && JSON.parse(localStorage.getItem(draftKey) ?? "null")?.body === body) localStorage.removeItem(draftKey);
      } catch {
        /* 무시 */
      }
    };
    create.mutateAsync(
      { type, body, child_id: child.id, previous_request_id: prev, ...fields },
      {
        onSuccess: (r) => { sent.current = true; setPending(""); setParams({ r: r.request.id }, { replace: true }); },
        onError: (e) => { if (pending || !ASKS[type]) { setText(body); setPending(""); } setErr(e instanceof ApiError ? e.message : "보내지 못했어요. 잠시 뒤 다시 눌러 주세요."); },
      },
    ).then(dropDraft, () => { /* 실패 안내는 위 onError가 한다 */ }); // 화면을 떠나도 불린다
  };

  const shown = (k: string) => (k === "who" ? (care.pickup_method === "bus" ? "통학버스" : care.pickup_guardian_id ? care.pickup_name : "다른 분이 와요") : k === "body" ? text : (care as Record<string, string | undefined>)[k]) || "건너뛸게요";

  return (
    <div className="mx-auto max-w-[680px] px-4 pb-[200px] lg:pb-44">
      <ScreenTop audience="parent" title="유치온 친구" sub="선생님께 전할 내용을 함께 정리해요" />
      {kids.length > 1 && !thread && (
        <div className="mt-4">
          <p className="mb-2 px-1 text-footnote font-semibold text-ink2">누구의 요청인가요?</p>
          <div role="radiogroup" aria-label="아이" className="flex flex-wrap gap-2">
            {kids.map((kid) => (
              <button
                key={kid.id}
                type="button"
                role="radio"
                aria-checked={child?.id === kid.id}
                onClick={() => {
                  setChildId(kid.id);
                  setCare((currentCare) => ({ ...currentCare, pickup_guardian_id: undefined, pickup_name: currentCare.pickup_guardian_id ? "" : currentCare.pickup_name }));
                  setDone((currentDone) => currentDone.filter((key) => key !== "who"));
                }}
                className={`h-11 rounded-full px-4 text-callout font-semibold ${child?.id === kid.id ? "bg-brand-fill text-on-brand" : "bg-card text-ink shadow-card"}`}
              >
                {kid.display_name}
              </button>
            ))}
          </div>
        </div>
      )}
      <div className="mt-4 grid gap-2.5" aria-live="polite">
        <BuddyLine live={!type && !thread}>
          {child ? `${child.display_name} 보호자님, ` : ""}무엇을 도와드릴까요?<br />종류를 고르면 선생님께 정리해서 전해 드려요.
        </BuddyLine>
        {!type && !thread && (
          <>
            <Quick items={TYPES.map((t) => [t, TYPE_LABEL[t]])} onPick={(t) => setType(t as RequestType)} />
            {openCount > 0 && <Link to="/parent/requests" className="ml-[60px] text-footnote text-ink2">진행 중 {openCount}건은 <b className="text-accent-ink underline underline-offset-2">요청 탭</b>에서 볼 수 있어요 ›</Link>}
          </>
        )}
        {type && (
          <>
            <Mine>{TYPE_LABEL[type]}</Mine>
            <BuddyLine live={!ASKS[type] && !thread && !create.isPending}>{GUIDE[type]}</BuddyLine>
            {/* 앞선 질문은 접어서 현재 할 일과 보내기 확인이 한 화면에 들어오게 한다. */}
            {ASKS[type] && done.length > 0 && !thread && (
              <details className="ml-[60px] rounded-2xl border border-sep bg-card px-3.5 py-2.5 text-footnote">
                <summary className="cursor-pointer font-semibold text-ink2">지금까지 적은 내용 {done.length}개 보기</summary>
                <dl className="mt-3 grid gap-2 border-t border-sep pt-3">
                  {asks.filter((a) => done.includes(a.key)).map((a) => (
                    <div key={a.key} className="grid grid-cols-[92px_1fr] gap-2">
                      <dt className="text-ink2">{a.q}</dt><dd className="font-semibold">{shown(a.key)}</dd>
                    </div>
                  ))}
                </dl>
              </details>
            )}
            {current && ASKS[type] && <BuddyLine live>{current.q}</BuddyLine>}
            {current?.key === "who" && <Quick items={[...guardians.map((g) => [g.id, g.display_name] as [string, string]), ["bus", "통학버스"], ["", "다른 분이 와요"]]} onPick={(id) => { const g = guardians.find((x) => x.id === id); pickGuardian(id === "bus" ? "bus" : g?.id, g?.display_name); }} />}
            {current?.quick && <Quick items={current.quick.map((q) => [q, q])} onPick={answer} />}
            {current?.key === "body" && ASKS[type] && suggestion && <Quick items={[[suggestion, suggestion]]} onPick={(v) => setText(v)} />}
            {/* 보내기 직전 확인도 대화로(12/03 2A): 버디가 "이렇게 전할게요"로 요약하고 칩으로 답한다 */}
            {ready && !thread && !create.isPending && (
              <>
                <BuddyLine live>
                  이렇게 전할게요.
                  <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-footnote">
                    {asks.filter((a) => a.key !== "who" && a.key !== "body").map((a) => (
                      <div key={a.key} className="contents">
                        <dt className="text-ink2">{({ medication_name: "약", medication_time: "먹일 때", medication_dose: "먹일 양", pickup_name: "오는 분", pickup_relation: "관계", pickup_time: "오는 시간" } as Record<string, string>)[a.key]}</dt>
                        <dd className="min-w-0 font-semibold">{(care as Record<string, string | undefined>)[a.key] || <span className="font-normal text-ink2">비워 둠 · 선생님이 다시 물어봐요</span>}</dd>
                      </div>
                    ))}
                  </dl>
                  <p className="mt-3 border-t border-sep pt-2 text-footnote">{text}</p>
                </BuddyLine>
                <Quick items={[["send", "이대로 보내기"], ["again", "다시 쓰기"]]} onPick={(v) => (v === "send" ? send(text) : setDone([]))} />
              </>
            )}
            {!create.isPending && !thread && <button type="button" onClick={restart} className="ml-[60px] w-fit text-footnote font-semibold text-ink2 underline-offset-2 hover:underline">종류 다시 고르기</button>}
          </>
        )}
        {create.isPending && pending && <Mine>{pending}</Mine>}
        {create.isPending && <BuddyThinking label="선생님께 보내고 있어요" />}
        {thread && <RequestThread requestId={thread} embedded onNew={restart} />}
        {err && <p role="alert" className="ml-[60px] text-footnote font-medium text-danger">{err}</p>}
        <div ref={end} className="scroll-mb-[calc(150px+env(safe-area-inset-bottom))] lg:scroll-mb-28" />
      </div>

      {/* 아래 고정 입력창. 고를 차례(종류·보호자)나 확인 카드일 때는 잠근다. 보낸 뒤에는 그 요청의 입력창(RequestThread)이 대신한다 */}
      {!thread && <form
        data-bottom-bar
        onSubmit={(e) => { e.preventDefault(); answer(text); }}
        className="glass fixed inset-x-0 bottom-[calc(64px+env(safe-area-inset-bottom))] z-20 border-t border-sep bg-bar px-4 py-2.5 backdrop-blur-xl lg:left-[232px] lg:bottom-0 lg:border-0 lg:bg-transparent lg:bg-gradient-to-t lg:from-page lg:from-55% lg:to-transparent lg:px-6 lg:pb-7 lg:pt-10 lg:shadow-none lg:backdrop-blur-none"
      >
        <div className="mx-auto flex max-w-[680px] items-end gap-2">
          <textarea
            value={ready ? "" : text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); answer(text); } }}
            disabled={!current || current.key === "who" || create.isPending}
            rows={1}
            maxLength={current?.key === "body" ? 2000 : 100}
            placeholder={!type ? "종류를 먼저 골라 주세요" : current?.key === "who" ? "위에서 골라 주세요" : ready ? "위에서 골라 주세요" : current?.placeholder}
            aria-label="유치온 친구에게 말하기"
            className="max-h-32 min-h-11 min-w-0 flex-1 resize-none rounded-[22px] border-[1.5px] border-line bg-card px-4 py-2.5 text-body outline-none focus:border-accent lg:shadow-card disabled:opacity-60"
          />
          {current?.skip && !text.trim() ? (
            <button type="button" onClick={() => answer("")} className="h-11 shrink-0 rounded-full bg-fill px-4 text-callout font-semibold text-ink active:scale-[.97]">건너뛰기</button>
          ) : (
            <button type="submit" aria-label="보내기" disabled={!text.trim() || !current || current.key === "who" || create.isPending} className="grid size-11 shrink-0 place-items-center rounded-full bg-brand-fill text-on-brand active:scale-95 disabled:opacity-40">
              <Icon name="chevR" className="size-5 -rotate-90" />
            </button>
          )}
        </div>
      </form>}
    </div>
  );
}
