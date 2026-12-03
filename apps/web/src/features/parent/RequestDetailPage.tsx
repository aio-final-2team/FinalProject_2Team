import { Fragment, useState } from "react";
import { Link, useParams } from "react-router";
import { slotLabel, TYPE_LABEL, useCancelRequest, useConfirmRequest, usePatchCare, usePostMessage, useRequest, type CareInput } from "@/api/requests";
import { ApiError } from "@/api/client";
import { Button } from "@/components/Button";
import { ConsultSlots } from "./ConsultSlots";
import { Sheet } from "@/components/Sheet";
import { PrimaryButton } from "@/components/Dock";
import { Icon } from "@/components/Icon";
import { BuddyLine, BuddyThinking, RequestsTabLink } from "./chat";
import { statusTone } from "./parts";
import { ScreenTop } from "@/components/ScreenTop";
import { QueryState } from "@/components/QueryState";
import { MemoryCandidates } from "./MemoryCandidates";
import { term } from "@/domain/wording";

const STEPS = ["접수", "선생님 확인", "답변", "완료"];
/** 유형별 3번째 단계 이름: 상담은 예약, 투약·귀가는 처리, 문의·민원은 답변 */
const THIRD: Record<string, string> = { consultation: "예약", medication: "처리", pickup: "처리" };
/** 요청 상태 → 진행 단계 (디자인 시스템 7.12 가로 점 단계). escalated면 2단계 이름이 '원장님 확인' */
const STEP_OF: Record<string, number> = { received: 0, classified: 0, needs_info: 1, assigned: 1, awaiting_review: 1, escalated: 1, on_hold: 1, approved: 1, sent_or_booked: 2, completed: 3, rejected: 3 };

/** 서버 진행 기록(timeline)의 학부모용 문구 → 단계. 단계마다 처음 닿은 시각을 상태바 아래에 쓴다 */
const LABEL_STEP: Record<string, number> = {
  "접수됨": 0, "정보가 더 필요해요": 1, "시간을 골라 주세요": 1, "선생님께 전달됨": 1, "선생님 확인 중": 1, "원장님 확인 중": 1, "담당 선생님 배정 중": 1,
  "확인이 늦어지고 있어요": 1, "선생님 확인 대기": 0, "선생님 확인 완료": 1, "답변 도착": 2, "예약 확정": 2, "확인함 · 선생님이 마무리하고 있어요": 2,
  "투약 완료": 3, "인계 완료": 3, "완료": 3, "처리할 수 없는 요청이에요": 3, "취소함": 3,
};
/* 등록 보호자를 고르면 서버가 관계를 코드로 준다(mother·father·grandparent·other). 직접 적은 관계는 그대로 */
const RELATION: Record<string, string> = { mother: "엄마", father: "아빠", grandparent: "조부모", other: "보호자" };
const hm = (iso: string) => new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(iso));

/** P-04 요청 상세: 대화·추가 요청을 먼저 보여 주고 진행 기록은 맨 아래에 둔다. */
export function RequestDetailPage() {
  const { requestId } = useParams();
  return <RequestThread requestId={requestId} />;
}

/**
 * 요청 하나의 대화(상태바 + 말풍선 + 이어서 말하기). 요청 탭 상세와 유치온 친구 대화가 같이 쓴다.
 * embedded: 유치온 친구 안에서 보낸 직후 이어 붙일 때. 머리 제목 대신 작은 제목줄을 두고, 아래에 '새로 말하기'를 단다(12/03 성주: 탭을 옮기지 않고 대화 안에서 이어지게).
 */
export function RequestThread({ requestId, embedded, onNew }: { requestId?: string; embedded?: boolean; onNew?: () => void }) {
  const q = useRequest(requestId, true);
  const confirm = useConfirmRequest(requestId ?? "");
  const post = usePostMessage(requestId ?? "");
  /* 대화 화면이라 토스트 대신 버디가 대화 안에서 알려 준다(12/03). 새로고침하면 사라지는 한때 안내만 여기에 둔다 */
  const [said, setSaid] = useState<{ text: string; error?: boolean }[]>([]);
  const say = (text: string, error?: boolean) => setSaid((x) => [...x, { text, error }]);
  const [text, setText] = useState("");
  const cancel = useCancelRequest(requestId ?? "");
  const patch = usePatchCare(requestId ?? "");
  const [sheet, setSheet] = useState<null | "cancel" | "edit">(null);
  const [edit, setEdit] = useState<CareInput>({});
  const d = q.data;
  const r = d?.request;
  const step = r ? STEP_OF[r.status] ?? 1 : 0;
  const closed = r?.status === "completed" || r?.status === "rejected";
  const isCare = r?.type === "medication" || r?.type === "pickup";
  const careEditable = isCare && !closed;
  /* AI가 요청을 정리해 담임에게 넘기기 전(received·classified). 투약·귀가는 AI를 거치지 않으므로 해당 없음 */
  const chosen = d?.consultation?.slots.filter((x) => x.status === "chosen_by_parent") ?? [];
  const booking = d?.consultation?.booking ?? null;
  const thinking = !!r && !isCare && (r.status === "received" || r.status === "classified");
  const canConfirm = r?.type === "complaint" && r.status === "sent_or_booked" && !r.parent_confirmed_at;
  const stepAt: (string | undefined)[] = [r?.created_at];
  for (const t of d?.timeline ?? []) { const k = LABEL_STEP[t.label]; if (k !== undefined && k > 0 && !stepAt[k]) stepAt[k] = t.at; }

  return (
    <div className={embedded ? "" : "mx-auto max-w-[680px] px-4 pb-[220px] lg:pb-44"}>
      {!embedded && <ScreenTop audience="parent" back={{ to: "/parent/requests", label: "요청" }} title={r?.title ?? "요청"} sub={r ? <>{TYPE_LABEL[r.type] ?? r.type} · <span className={`font-bold ${statusTone(r.status, r.type)}`}>{term(r.status_label)}</span></> : undefined} />}
      <QueryState queries={[q]} skeleton={3} errorTitle="이 요청을 불러오지 못했어요">
      {r && (
        <>
          {!embedded && <ol className="sticky top-2 z-10 mt-4 grid grid-cols-4 gap-1 rounded-lg bg-card p-3 shadow-card" aria-label="진행 단계">
            {STEPS.map((name, i) => { const s = i === 2 ? (THIRD[r.type] ?? name) : name; return (
              <li key={s} className="grid justify-items-center gap-1 text-center">
                <span className={`size-3.5 rounded-full border-2 ${i < step ? "border-accent bg-accent" : i === step ? "border-accent shadow-[0_0_0_3px_var(--tint)]" : "border-fill2"}`} />
                <span className={`text-caption ${i === step ? "font-bold text-ink" : "text-ink2"}`}>{i === 1 && r.status === "escalated" ? "원장님 확인" : s}</span>
                {i <= step && stepAt[i] && <time className="-mt-0.5 text-caption tabular-nums text-ink2">{hm(stepAt[i]!)}</time>}
              </li>
            ); })}
          </ol>}

          {!!d!.memory_candidates?.length && <MemoryCandidates items={d!.memory_candidates} onSay={say} />}

          {/* 대화(12/03 대화 4A·5A): 내 말은 오른쪽 파랑, 선생님 답은 이름 줄, AI가 직접 보낸 안내는 'AI 안내' 표시, 버디는 정해진 안내 문구 */}
          <div className={`${embedded ? "mt-2.5" : "mt-4"} grid gap-2.5`} aria-live="polite">
            {d!.messages.map((m, k) => {
              const mine = m.sender_role === undefined ? m.sender_type === "user" : m.sender_role === "parent";
              const firstMine = mine && d!.messages.findIndex((x) => (x.sender_role === undefined ? x.sender_type === "user" : x.sender_role === "parent")) === k;
              if (m.sender_type === "system") return <p key={m.id} className="text-center text-caption text-ink2">{m.body}</p>;
              return (
                <Fragment key={m.id}>
                  {mine ? (
                    <p className="ml-auto max-w-[80%] whitespace-pre-line rounded-2xl rounded-br-sm bg-brand-fill px-3.5 py-2.5 text-callout leading-relaxed text-on-brand">{m.body}</p>
                  ) : (
                    <div className="max-w-[86%]">
                      <span className="mb-1 block px-1 text-caption font-bold text-ink2">{m.sender_type === "agent" ? "유치온 AI" : m.sender_role === "director" ? "원장님" : "선생님"}</span>
                      <p className="whitespace-pre-line rounded-2xl rounded-tl-sm border-[1.5px] border-sep bg-card px-3.5 py-2.5 text-callout leading-relaxed">
                        {m.sender_type === "agent" && <span className="mb-1 mr-1.5 inline-flex h-5 items-center rounded-sm bg-[#FFF4DB] px-1.5 align-[1px] text-caption font-bold text-[#8A5A00] dark:bg-[#3a3322] dark:text-[#f3d38c]">AI 안내</span>}
                        {m.body}
                      </p>
                    </div>
                  )}
                  {firstMine && !thinking && (embedded ? (
                    /* 유치온 친구 대화 안: 상태 바 대신 버디 말풍선이 지금 어디까지 왔는지 알려 준다(12/03 성주). 상태가 바뀌면 이 말풍선이 바뀐다 */
                    <BuddyLine live={!closed && step < 2 && r.status !== "needs_info" && !canConfirm}>
                      <b className="font-semibold">{TYPE_LABEL[r.type]}{r.type === "consultation" || r.type === "complaint" || r.type === "medication" ? "으" : ""}로 선생님께 전했어요.</b>
                      <span aria-label={`진행 단계 ${step + 1}/4`} className="mt-2 flex items-center gap-1">
                        {STEPS.map((_, i) => <span key={i} className={`h-1.5 flex-1 rounded-full ${i <= step ? "bg-accent" : "bg-fill2"}`} />)}
                      </span>
                      <span className="mt-1 flex justify-between text-caption text-ink2">{STEPS.map((name, i) => <span key={name} className={i === step ? "font-bold text-ink" : ""}>{i === 2 ? (THIRD[r.type] ?? name) : name}</span>)}</span>
                      <span className="mt-2 block">
                        {closed ? "끝난 요청이에요." : step >= 2 ? (isCare ? "선생님이 처리했어요." : "선생님 답이 왔어요. 아래에서 확인해 주세요.") : r.status === "needs_info" || canConfirm ? ""
                          : isCare ? (r.status === "assigned" ? `선생님이 확인했어요. ${r.type === "medication" ? "투약" : "인계"}하면 알려 드릴게요.` : "선생님이 확인하면 알림으로 알려 드릴게요.")
                          : chosen.length ? "선생님이 확인하고 있어요."
                          : <>선생님이 확인하고 있어요. 답이 오면 알림으로 알려 드리고, <RequestsTabLink />에서도 볼 수 있어요.</>}
                      </span>
                    </BuddyLine>
                  ) : <BuddyLine>{isCare ? "선생님께 전했어요. 확인하면 알려 드릴게요." : "선생님께 전했어요. 답이 오면 알려 드릴게요."}</BuddyLine>)}
                </Fragment>
              );
            })}
            {/* 실제로 기다리는 동안만: 접수 직후 AI가 정리해 선생님께 넘기는 중(received·classified), 이어서 쓴 말을 보내는 중 */}
            {thinking && <BuddyThinking label="선생님께 전하고 있어요" />}
            {/* 보호자 차례일 때만 떠다니는 버디가 무엇을 하면 되는지 한 줄로 알려 준다 */}
            {/* 보호자 차례: 상담 시간 고르기는 대화 칩으로, 그 밖에는 버디가 한 줄로 무엇을 하면 되는지 알려 준다 */}
            {r.type === "consultation" && d!.consultation && <ConsultSlots requestId={requestId ?? ""} status={r.status} consultation={d!.consultation} onSay={say} />}
            {!post.isPending && (canConfirm || (r.status === "needs_info" && !(r.type === "consultation" && d!.consultation?.slots.length))) && (
              <BuddyLine live>{canConfirm ? "답을 보시고 아래 ‘확인했어요’를 눌러 주세요." : "선생님이 더 알고 싶은 게 있어요. 아래에 이어서 적어 주세요."}</BuddyLine>
            )}
            {/* 서버는 이런 안내 말을 대화에 넣지 않는다(서버 말은 보호자·선생님 글과 AI 범위 밖 안내뿐). 지금 상태를 보고 버디가 정해진 문구로 알려 준다 */}
            {chosen.length > 0 && !booking && <BuddyLine>고른 시간을 선생님께 전했어요. 선생님이 하나로 확정하면 알림으로 알려 드리고, <RequestsTabLink />에서도 볼 수 있어요.</BuddyLine>}
            {booking && <BuddyLine>{slotLabel(booking.period)}{booking.room ? ` · ${booking.room}` : ""}로 상담이 확정됐어요.</BuddyLine>}
            {r.type === "complaint" && r.parent_confirmed_at && <BuddyLine>확인했다고 선생님께 알렸어요. 선생님이 마무리하면 이 요청이 끝나요.</BuddyLine>}
            {isCare && r.status === "rejected" && term(r.status_label) === "취소함" && <BuddyLine>요청을 취소했다고 선생님께 알렸어요.</BuddyLine>}
            {said.map((x, i) => <BuddyLine key={i} live={i === said.length - 1}><span className={x.error ? "text-danger" : undefined}>{x.text}</span></BuddyLine>)}
            {post.isPending && <BuddyThinking label="보내고 있어요" />}
          </div>

          {d!.sources && d!.sources.length > 0 && (
            <div className="mt-2 rounded-lg bg-card p-3 text-footnote shadow-card">
              <b className="text-ink2">답변에 참고한 원 자료</b>
              {d!.sources.map((s, i) => (
                <p key={i} className="mt-0.5 text-ink">{s.document_title}{s.location ? ` · ${s.location}` : ""}</p>
              ))}
            </div>
          )}
          {d!.rejection && (
            <div className="mt-3 rounded-lg bg-card p-3 text-footnote shadow-card">
              <b>처리할 수 없는 요청이에요</b>
              <p className="mt-0.5 text-ink2">{d!.rejection.reason_text}</p>
            </div>
          )}

          {isCare && d!.care && (
            <section className="mt-3 rounded-lg bg-card p-3 text-footnote shadow-card" aria-label="투약·귀가 내용">
              <b className="block text-callout">{r!.type === "medication" ? "투약 내용" : "귀가 내용"}</b>
              <dl className="mt-1.5 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
                {(r!.type === "medication"
                  ? [["약 이름", d!.care.medication_name], ["먹일 양", d!.care.medication_dose], ["먹일 시간", d!.care.medication_time]]
                  : [["데리러 오는 분", d!.care.pickup_name], ["관계", RELATION[d!.care.pickup_relation ?? ""] ?? d!.care.pickup_relation], ["오는 시간", d!.care.pickup_time?.slice(0, 5)]]
                ).map(([k, v]) => (
                  <div key={k} className="contents">
                    <dt className="text-ink2">{k}</dt>
                    <dd className={v ? "font-semibold" : "text-danger"}>{v || "아직 적지 않았어요"}</dd>
                  </div>
                ))}
              </dl>
              {careEditable && (
                <div className="mt-3 grid grid-cols-2 gap-2">
                  <button type="button" onClick={() => { setEdit({ medication_name: d!.care!.medication_name ?? "", medication_dose: d!.care!.medication_dose ?? "", medication_time: d!.care!.medication_time ?? "", pickup_name: d!.care!.pickup_name ?? "", pickup_relation: d!.care!.pickup_relation ?? "" }); setSheet("edit"); }} className="h-10 rounded-md bg-tint font-semibold text-accent-ink active:scale-[.97]">내용 고치기</button>
                  <button type="button" onClick={() => setSheet("cancel")} className="h-10 rounded-md bg-fill font-semibold text-ink active:scale-[.97]">요청 취소</button>
                </div>
              )}
            </section>
          )}




          {/* 아래 고정: 민원 확인 버튼 + 이어서 말하기. 끝난 요청은 새로 말하기로 잇는다(previous_request_id) */}
          <div data-bottom-bar className="glass fixed inset-x-0 bottom-[calc(64px+env(safe-area-inset-bottom))] z-20 border-t border-sep bg-bar px-4 py-2.5 backdrop-blur-xl lg:left-[232px] lg:bottom-0 lg:border-0 lg:bg-transparent lg:bg-gradient-to-t lg:from-page lg:from-55% lg:to-transparent lg:px-6 lg:pb-7 lg:pt-10 lg:shadow-none lg:backdrop-blur-none">
            <div className="mx-auto grid max-w-[680px] gap-2">
              {canConfirm && (
                <>
                  <p className="flex items-center justify-center gap-1.5 text-footnote font-semibold text-ink2"><Icon name="check" className="size-4" />답을 확인하면 선생님이 마무리해요</p>
                  <PrimaryButton loading={confirm.isPending} onClick={() => confirm.mutate(undefined, { onError: () => say("확인을 보내지 못했어요. 잠시 뒤 다시 눌러 주세요.", true) })}>확인했어요</PrimaryButton>
                </>
              )}
              {embedded && onNew && (
                <button type="button" onClick={onNew} className="mx-auto flex h-8 items-center gap-1 rounded-full bg-fill px-3 text-footnote font-semibold text-ink active:scale-[.97]"><Icon name="plus" className="size-3.5" />다른 내용 새로 말하기</button>
              )}
              {closed ? (
                <Link to={`/parent/requests/new?type=${r.type}&prev=${r.id}`} className="flex h-11 items-center justify-center gap-1 rounded-full bg-fill text-callout font-semibold text-ink active:scale-[.98]">끝난 요청이에요 · 이어서 새로 말하기<Icon name="chevR" className="size-4" /></Link>
              ) : (
                <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) post.mutate(text.trim(), { onSuccess: () => setText(""), onError: () => say("보내지 못했어요. 쓴 내용은 그대로 남아 있으니 잠시 뒤 다시 보내 주세요.", true) }); }}>
                  <textarea value={text} onChange={(e) => setText(e.target.value)} rows={1} maxLength={2000} aria-label="이어서 말하기" placeholder={r.type === "consultation" ? "상담하고 싶은 내용을 더 적어 주세요" : "이어서 말하기"} className="max-h-32 min-h-11 min-w-0 flex-1 resize-none rounded-[22px] border-[1.5px] border-line bg-card px-4 py-2.5 text-body outline-none focus:border-accent lg:shadow-card" />
                  <button type="submit" aria-label="보내기" disabled={!text.trim() || post.isPending} className="grid size-11 shrink-0 place-items-center rounded-full bg-brand-fill text-on-brand active:scale-95 disabled:opacity-40"><Icon name="chevR" className="size-5 -rotate-90" /></button>
                </form>
              )}
            </div>
          </div>
        </>
      )}
      </QueryState>
      <Sheet open={sheet === "cancel"} onClose={() => setSheet(null)} title="이 요청을 취소할까요?">
        <p className="text-footnote text-ink2">선생님에게 취소했다고 알려요. 이미 끝났거나 처리할 수 없게 된 요청은 취소할 수 없어요.</p>
        <Button
          variant="danger"
          loading={cancel.isPending}
          onClick={() => cancel.mutate(undefined, { onSuccess: () => setSheet(null), onError: (e) => { setSheet(null); say(e instanceof ApiError && e.status === 409 ? "이미 처리된 요청이라 취소할 수 없어요." : "취소하지 못했어요. 연결을 확인하고 다시 눌러 주세요.", true); } })}
        >
          요청 취소
        </Button>
        <Button variant="plain" size="sm" onClick={() => setSheet(null)}>닫기</Button>
      </Sheet>
      <Sheet open={sheet === "edit"} onClose={() => setSheet(null)} title="내용 고치기">
        <p className="text-footnote text-ink2">고치면 선생님이 다시 확인해요.</p>
        {(r?.type === "medication"
          ? ([["medication_name", "약 이름"], ["medication_dose", "먹일 양"], ["medication_time", "먹일 시간"]] as const)
          : ([["pickup_name", "데리러 오는 분 이름"], ["pickup_relation", "아이와의 관계"]] as const)
        ).map(([k, label]) => (
          <label key={k} className="grid gap-1.5">
            <span className="text-footnote font-semibold">{label}</span>
            <input value={edit[k] ?? ""} onChange={(e) => setEdit((x) => ({ ...x, [k]: e.target.value }))} maxLength={100} className="h-12 rounded-md border-[1.5px] border-line bg-card px-3 text-body outline-none focus:border-accent focus:shadow-[0_0_0_3px_var(--tint)]" />
          </label>
        ))}
        <Button
          loading={patch.isPending}
          onClick={() => {
            const keys = r?.type === "medication" ? (["medication_name", "medication_dose", "medication_time"] as const) : (["pickup_name", "pickup_relation"] as const);
            patch.mutate({ version: d!.care!.version, ...Object.fromEntries(keys.map((k) => [k, (edit[k] ?? "").trim() || null])) }, {
              onSuccess: () => { setSheet(null); say("내용을 고쳐서 선생님께 다시 전했어요. 선생님이 다시 확인해요."); },
              onError: (e) => { setSheet(null); say(e instanceof ApiError && e.status === 409 ? "방금 선생님이 상태를 바꿨어요. 최신 내용을 보고 다시 고쳐 주세요." : "고치지 못했어요. 최신 내용으로 다시 불러왔으니 확인하고 다시 눌러 주세요.", true); },
            });
          }}
        >
          고치기
        </Button>
        <Button variant="plain" size="sm" onClick={() => setSheet(null)}>닫기</Button>
      </Sheet>
    </div>
  );
}
