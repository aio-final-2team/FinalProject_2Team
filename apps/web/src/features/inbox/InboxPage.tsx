import { formatKST } from "@/domain/datetime";
import { showText } from "@/domain/wording";
import { useEffect } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { useCards, type TypeFilter, type InboxQueue } from "@/api/cards";
import { TYPE_LABEL as REQ_TYPE, useAiAnswered } from "@/api/requests";
import { ScreenTop } from "@/components/ScreenTop";
import { dateLabel, todayKST } from "@/domain/notes";
import { BackLink as SharedBackLink } from "@/components/BackLink";
import { SkeletonRows, StateView } from "@/components/StateView";
import { Pill, WeightIcon } from "@/components/Tags";
import { Icon } from "@/components/Icon";
import { ChildAvatar } from "@/components/ChildAvatar";
import { INBOX_FILTERS, INTENT_LABEL, TYPE_LABEL, type InboxFilter } from "@/domain/status";
import { reviewRank, type Card, type Role } from "@/domain/types";
import { allowDraftLeave } from "@/lib/draftGuard";
import { CardDetail } from "./CardDetail";

/** 카드를 열기 전 목록 스크롤 위치. 휴대폰에서 목록 → 상세 → 뒤로 갈 때 보던 자리로 돌아오게 한다 */
let listScroll = 0;

const EMPTY: Record<InboxFilter, string> = {
  review: "지금 확인할 카드가 없어요",
  judge: "판단이 필요한 요청이 없어요",
  unassigned: "담당을 정할 카드가 없어요",
  hold: "보류한 카드가 없어요",
  progress: "진행 중인 카드가 없어요",
  done: "완료한 카드가 없어요",
};

/** 카드 목록 응답에는 접수 시각이 없고 처리 기한(due_at)만 있다. 기한까지 남은 시간(지났으면 지난 시간)을 보여 준다 */
function ago(iso: string) {
  const m = Math.round((new Date(iso).getTime() - Date.now()) / 60000);
  const a = Math.abs(m);
  const unit = a < 60 ? `${a}분` : a < 60 * 24 ? `${Math.round(a / 60)}시간` : `${Math.round(a / 60 / 24)}일`;
  return m >= 0 ? `${unit} 남음` : `${unit} 지남`;
}

function weightOf(c: Card) {
  if (c.risk === "urgent") return "urgent" as const;
  if (c.status === "completed") return "done" as const;
  if (c.inboxFilter === "review" || c.inboxFilter === "judge") return "action" as const;
  return "normal" as const;
}

function Row({ c, active, to, role }: { c: Card; active: boolean; to: string; role: Exclude<Role, "parent"> }) {
  const w = weightOf(c);
  /* 제목은 한 번만 보여 준다. 접수 원문은 제목에 이미 담겨 있으면 다시 쓰지 않는다 */
  const head = c.risk === "urgent" ? (c.urgentReason ?? c.title) : c.title;
  const showOriginal = showText(c.original, head);
  const flags: { t: string; tone: "action" | "answered" | "done" | "wait" | "urgent" }[] = [];
  if (c.risk === "urgent") flags.push({ t: "초안 없음", tone: "urgent" });
  if (c.risk === "judge") flags.push({ t: "분류 확인 필요", tone: "action" });
  if (c.repeatCount && c.repeatCount >= 3) flags.push({ t: `반복 ${c.repeatCount}번째`, tone: "action" });
  if (role === "director" ? c.kind === "director_report" : c.escalated) flags.push({ t: "원장 보고", tone: "wait" });
  else if (role === "director" && c.inboxFilter === "review" && c.requestId !== "-") flags.push({ t: c.assignee?.role === "director" ? "원장님 차례" : "담임 차례", tone: "wait" });
  if (c.parentConfirmedAt && c.status === "sent_or_booked") flags.push({ t: "처리 완료 대기", tone: "answered" });
  if (c.parentChoiceCount) flags.push({ t: `학부모가 ${c.parentChoiceCount}개 고름`, tone: "wait" });
  if (c.groupedCount) flags.push({ t: `같은 질문 ${c.groupedCount}건`, tone: "wait" });
  return (
    <Link
      to={to}
      onClick={() => { listScroll = window.scrollY; }}
      aria-current={active ? "page" : undefined}
      className={`flex gap-3 rounded-2xl px-3.5 py-3 transition-colors ${active ? "bg-tint" : "bg-card hover:bg-fill"}`}
    >
      <WeightIcon weight={w} icon={c.risk === "urgent" || c.risk === "judge" ? "urgent" : c.type} />
      <span className="grid min-w-0 flex-1 gap-0.5">
        <span className="flex items-baseline justify-between gap-2">
          <b className="text-[14.5px]">{head}</b>
          <span className="shrink-0 text-[12px] text-ink2 tabular-nums">{c.dueAt && c.inboxFilter !== "done" ? ago(c.dueAt) : ""}</span>
        </span>
        <span className="text-[13px] text-ink2">
          {role === "director" && <span className="mr-1 font-semibold text-ink">{c.className} ·</span>}
          {c.childName && <span className="mr-1 font-semibold text-ink">{c.childName} ·</span>}
          {c.risk === "judge" ? "판단 필요 · " : ""}{c.kind === "rule_proposal" ? "규칙 제안" : TYPE_LABEL[c.type]}
          {c.intent && c.kind !== "rule_proposal" && <> · {INTENT_LABEL[c.intent]}</>}
          {c.kind === "rule_proposal" && " · 같은 이유로 세 번 이상 거절해서 제안했어요"}
          {showOriginal && <> · "{c.original}"</>}
        </span>
        {flags.length > 0 && (
          <span className="mt-1 flex flex-wrap gap-1">
            {flags.map((f) => (
              <Pill key={f.t} tone={f.tone}>{f.t}</Pill>
            ))}
          </span>
        )}
      </span>
    </Link>
  );
}


/* 12/18 선생님 받은함(프로토타입 v2): 탭 3개, 긴급은 맨 위 진한 카드, 나머지는 아이별 묶음.
   목록에는 AI 안내를 두지 않는다. 확인할 것 한 줄과 AI가 한 일은 카드 안에서 보여 준다 */
const TEACHER_TABS: { key: InboxFilter; label: string }[] = [
  { key: "review", label: "확인 필요" },
  /* #569 태웅님 점검: 새 받은함에 없는 판단 필요·보류 글을 여기서 열어 일반/긴급·재개를 고른다 */
  { key: "judge", label: "판단 필요" },
  { key: "hold", label: "보류" },
  { key: "progress", label: "진행 중" },
  { key: "done", label: "끝남" },
];

/* 12/18 줄 규칙: 제목 = 종류 · 요약, 보조 줄 = 지금 상태 하나. 기한·보낸 분은 목록에 쓰지 않는다 */
function nextStep(c: Card) {
  if (c.inboxFilter !== "review") return null;
  return { t: c.type === "consultation" ? "확정" : "확인", tone: "text-accent-ink" };
}
function stateOf(c: Card) {
  if (c.parentChoiceCount) return "보호자가 시간 고름";
  if (c.inboxFilter === "progress") return "진행 중";
  if (c.inboxFilter === "done") return "끝남";
  if (c.kind === "rule_proposal") return "켤지 정해 주세요";
  return c.check ? "AI 초안 있음" : "AI 초안 없음";
}

function TeacherList({ list, moving, base, q, cardId, aiCount }: { list: Card[]; moving: Card[]; base: string; q: string; cardId?: string; aiCount: number }) {
  const urgent = list.filter((c) => c.risk === "urgent");
  const groups = new Map<string, Card[]>();
  for (const c of list) if (c.risk !== "urgent") groups.set(c.childName, [...(groups.get(c.childName) ?? []), c]);
  /* 확인할 카드가 있는 아이는 진행 중인 카드도 같은 묶음에 함께 보여 준다(같은 아이 일을 한곳에서) */
  for (const c of moving) if (c.childName && groups.has(c.childName)) groups.get(c.childName)!.push(c);
  const remember = () => { listScroll = window.scrollY; };
  return (
    <>
      {urgent.map((c) => (
        <Link key={c.id} to={`${base}/${c.id}${q}`} onClick={remember} aria-current={c.id === cardId ? "page" : undefined} className="flex min-h-16 items-center gap-3 rounded-[20px] bg-ink px-4 py-3 text-card shadow-card transition-opacity active:opacity-80">
          <span className="grid size-9 shrink-0 place-items-center rounded-md bg-card text-ink"><Icon name="siren" className="size-5" /></span>
          <span className="grid min-w-0 flex-1">
            <b className="truncate text-body">{[c.childName, c.title].filter(Boolean).join(" · ")}</b>
            {c.escalated && <span className="truncate text-footnote opacity-75">원장님께도 전달됨</span>}
          </span>
          <Icon name="chevR" className="size-5 shrink-0 opacity-75" />
        </Link>
      ))}
      {[...groups].map(([child, cards]) => (
        <section key={child || "-"} className="rounded-[20px] bg-card px-4 pt-3 pb-1 shadow-card" aria-label={child || "반 전체"}>
          <div className="flex items-center gap-2 pb-1">
            {child ? <ChildAvatar name={child} size={28} textClass="text-footnote font-bold" /> : <span className="grid size-7 place-items-center rounded-full bg-fill"><Icon name="bell" className="size-4" /></span>}
            <b className="text-callout">{child || "반 전체"}</b>
          </div>
          <div className="grid [&>*+*]:border-t [&>*+*]:border-sep">
            {cards.map((c) => {
              const step = nextStep(c);
              const kind = c.kind === "rule_proposal" ? "규칙 제안" : TYPE_LABEL[c.type];
              const title = c.title.startsWith(kind) ? c.title : `${kind} · ${c.title}`;
              return (
                <Link key={c.id} to={`${base}/${c.id}${q}`} onClick={remember} aria-current={c.id === cardId ? "page" : undefined} className={`flex min-h-14 items-center gap-2 py-2.5 transition-opacity active:opacity-60 ${c.id === cardId ? "text-accent-ink" : ""}`}>
                  <span className="grid min-w-0 flex-1">
                    <span className="truncate text-body font-bold">{title}</span>
                    <span className="truncate text-footnote text-ink2">{stateOf(c)}</span>
                  </span>
                  {step && <span className={`shrink-0 text-footnote font-bold ${step.tone}`}>{step.t}</span>}
                  <Icon name="chevR" className="size-5 shrink-0 text-ink3" />
                </Link>
              );
            })}
          </div>
        </section>
      ))}
      {aiCount > 0 && (
        <section className="rounded-[20px] bg-card px-4 py-1 shadow-card" aria-label="따로 모아 보기">
          <div className="grid [&>*+*]:border-t [&>*+*]:border-sep">
            {aiCount > 0 && (
              <Link to={`${base}?filter=done`} className="flex min-h-14 items-center gap-3 py-2.5 active:opacity-60">
                <span className="grid size-9 shrink-0 place-items-center rounded-md bg-[rgba(90,79,216,.10)] text-lav"><Icon name="spark" className="size-5" /></span>
                <span className="grid min-w-0 flex-1"><b className="text-body">AI가 바로 답한 것 {aiCount}</b><span className="truncate text-footnote text-ink2">원 자료로 답한 문의 · 선생님 확인 없이 갔어요</span></span>
                <Icon name="chevR" className="size-5 shrink-0 text-ink3" />
              </Link>
            )}
          </div>
        </section>
      )}
    </>
  );
}

/**
 * T-01 · D-01 받은함. 교사와 원장이 같은 화면을 쓴다.
 * 1024px 이상: 왼쪽 목록 + 오른쪽 카드 상세. 좁은 화면: 목록 → 상세로 이동.
 * 고른 필터는 주소(?filter=)에 남아 뒤로 가도 유지된다.
 */
export function InboxPage({ role, base: baseProp }: { role: Exclude<Role, "parent">; base?: string }) {
  const { cardId } = useParams();
  const [params, setParams] = useSearchParams();
  const filter = (params.get("filter") as InboxFilter) || "review";
  const type = (params.get("type") as TypeFilter) || "all";
  const queue = params.get("queue") as InboxQueue | undefined;
  const { data, isLoading, isError, refetch, dataUpdatedAt } = useCards(filter, type, queue);
  /* 카드 없이 AI가 끝낸 요청은 끝난 일이므로 "완료" 필터 아래에 둔다 */
  const answered = useAiAnswered(!queue && (filter === "done" || role === "teacher"));
  const aiAnswered = queue ? [] : answered.data ?? [];
  const teacher = role === "teacher";
  /* 선생님 확인 필요 탭: 진행 중 카드도 같은 아이 묶음과 "밀린 것"에 쓴다 */
  const moving = useCards("progress", "all").data?.items ?? [];
  const counts = data?.counts ?? Object.fromEntries(INBOX_FILTERS.map((f) => [f.key, 0]));
  /* 원장 현황의 '처리 기한 지남'은 대기 중 목록에서 기한이 지난 것만 보여 준다(?delayed=1) */
  const lateOnly = queue === "delayed" || (filter === "review" && params.get("delayed") === "1");
  /* 12/24 QA: 보고 수를 지금 고른 탭·종류에서만 세서, 다른 탭에서는 보고가 있어도 0건으로 나왔다. 늘 확인 필요 전체에서 센다 */
  const reports = data?.summary?.reports ?? 0;
  const list = (data?.items ?? [])
    .filter((c) => !!queue || !lateOnly || c.delayed)
    .sort((a, b) => queue ? 0 : (filter === "review" ? reviewRank(a) - reviewRank(b) : 0) || +new Date(a.createdAt) - +new Date(b.createdAt));
  const q = `?filter=${filter}${queue ? `&queue=${queue}` : ""}${type === "all" ? "" : `&type=${type}`}`;
  const TYPES: { key: TypeFilter; label: string }[] = [{ key: "all", label: "전체" }, { key: "complaint", label: "민원" }, { key: "consultation", label: "상담" }, { key: "inquiry", label: "문의" }, ...(data?.typeCounts.rule || type === "rule" ? [{ key: "rule" as const, label: "규칙 제안" }] : [])];
  /* 12/22: 선생님은 새 받은함(v2)을 쓰고, 판단 필요·보류·거절은 /teacher/old/inbox의 이 화면에서 한다 */
  const base = baseProp ?? `/${role}/inbox`;
  /* 상세에서 목록으로 돌아오면(휴대폰) 보던 위치로 되돌린다. 받은함을 완전히 떠나면 위치를 지운다 */
  useEffect(() => {
    if (!cardId && !isLoading && listScroll > 0) window.scrollTo(0, listScroll);
  }, [cardId, isLoading]);
  useEffect(() => () => { if (!window.location.pathname.startsWith(base)) listScroll = 0; }, [base]);

  const listPane = (
    <section className={`min-w-0 ${cardId ? "hidden lg:block" : ""}`} aria-label="받은함 목록">
      <div className="sticky top-0 z-10 bg-g/90 px-4 pb-3 backdrop-blur-xl lg:px-5 lg:pt-4">
        <ScreenTop
          title="받은함"
          sub={
            <>
              {role === "teacher" ? "보호자 글" : "원 전체"} · {dateLabel(todayKST())}
              {role === "director" && reports > 0 && (
                <>
                  <br />원장 보고 <b className="text-ink">{reports}건</b>을 먼저 봐 주세요
                </>
              )}
            </>
          }
        />
        {teacher ? (
          <div className="-mx-4 mt-3 flex gap-5 overflow-x-auto [scrollbar-width:none] border-b border-sep px-4 lg:mx-0 lg:px-0" role="tablist" aria-label="받은함 필터">
            {TEACHER_TABS.map((f) => (
              <button key={f.key} role="tab" aria-selected={filter === f.key} onClick={() => { listScroll = 0; allowDraftLeave(); setParams({ filter: f.key }); }} className={`-mb-px h-11 shrink-0 whitespace-nowrap border-b-2 text-callout font-bold transition-colors ${filter === f.key ? "border-ink text-ink" : "border-transparent text-ink2"}`}>
                {f.label}
                {counts[f.key] > 0 && <span className={`ml-1 tabular-nums ${f.key === "review" ? "text-accent-ink" : ""}`}>{counts[f.key]}</span>}
              </button>
            ))}
          </div>
        ) : (
          <>
        {queue && <p className="mt-3 text-footnote font-semibold" role="status">{queue === "reports" ? "원장 보고" : queue === "waiting" ? "전체 대기" : queue === "delayed" ? "처리 기한 지남" : "오늘 끝낸 글"} · {list.length}건 <button type="button" className="ml-2 underline" onClick={() => setParams({ filter })}>필터 해제</button></p>}
        <div className="-mx-4 mt-3 flex gap-1.5 overflow-x-auto px-4 [scrollbar-width:none] lg:mx-0 lg:flex-wrap lg:px-0" role="tablist" aria-label="받은함 필터">
            {INBOX_FILTERS.map((f) => (
              <button
                key={f.key}
                role="tab"
                aria-selected={filter === f.key}
                onClick={() => { listScroll = 0; allowDraftLeave(); setParams({ filter: f.key, ...(type === "all" ? {} : { type }) }); }}
                className={`shrink-0 rounded-full px-3 py-1.5 text-[13px] font-medium transition-[transform,background] duration-200 active:scale-95 ${filter === f.key ? "bg-ink text-card" : "bg-card text-ink hover:bg-fill2"}`}
              >
                {f.label}
                <span className="ml-1 tabular-nums">{counts[f.key]}</span>
              </button>
            ))}
          </div>
          <div className="mt-1.5 flex items-center gap-1" role="group" aria-label="요청 종류">
            {TYPES.map((t) => (
              <button
                key={t.key}
                type="button"
                aria-pressed={type === t.key}
                onClick={() => { listScroll = 0; allowDraftLeave(); setParams({ filter, ...(queue ? { queue } : {}), ...(t.key === "all" ? {} : { type: t.key }) }); }}
                className={`inline-flex h-9 items-center rounded-md px-2.5 text-footnote transition-colors active:scale-95 ${type === t.key ? "bg-fill font-bold text-ink" : "font-medium text-ink2"}`}
              >
                {t.label}
                <span className="ml-1 tabular-nums">{data?.typeCounts[t.key] ?? 0}</span>
              </button>
            ))}
          </div>
          </>
        )}
      </div>
      <div className="grid gap-2 px-3 pb-6 lg:px-4">
        {lateOnly && (
          <p className="flex items-center justify-between gap-2 rounded-md bg-tint px-3 py-2 text-footnote font-medium text-accent-ink">
            처리 기한이 지난 요청만 보고 있어요
            <button type="button" onClick={() => { allowDraftLeave(); setParams(queue === "delayed" ? { queue: "waiting" } : { filter }); }} className="h-9 shrink-0 font-bold underline">모두 보기</button>
          </p>
        )}
        {isLoading && <SkeletonRows />}
        {isError && (
          <StateView kind="error" audience="staff" title="카드를 불러오지 못했어요" sub={dataUpdatedAt ? `마지막으로 불러온 시각 ${formatKST(dataUpdatedAt, { hour: "2-digit", minute: "2-digit" })}` : "연결을 확인해 주세요"} action={{ label: "다시 시도", run: () => refetch() }} />
        )}
        {data && list.length === 0 && <StateView kind="empty" audience="staff" title={EMPTY[filter]} sub="새 요청이 오면 숫자로 알려 드려요" />}
        {teacher && <TeacherList list={list} moving={filter === "review" ? moving : []} base={base} q={q} cardId={cardId} aiCount={filter === "done" ? 0 : aiAnswered.length} />}
        {aiAnswered.length > 0 && (!teacher || filter === "done") && (
          <section className="mt-4 grid gap-2" aria-label="바로 안내한 요청">
            <h3 className="px-1 text-sub font-medium text-ink2">바로 안내한 요청 <span className="tabular-nums">{aiAnswered.length}건</span></h3>
            {aiAnswered.map((r) => (
              <Link key={r.id} to={`${base}/ai/${r.id}`} className="grid gap-0.5 rounded-2xl bg-card px-3.5 py-3 transition-colors hover:bg-fill">
                <b className="text-[14.5px]">{r.title ?? REQ_TYPE[r.type]}</b>
                <span className="text-[13px] text-ink2">{[REQ_TYPE[r.type], r.child_name, r.requester_name].filter(Boolean).join(" · ")} · 바로 안내함</span>
              </Link>
            ))}
          </section>
        )}
        {!teacher && list.map((c) => (
          <Row key={c.id} c={c} role={role} active={c.id === cardId} to={`${base}/${c.id}${q}`} />
        ))}
      </div>
    </section>
  );

  return (
    <div className="lg:grid lg:h-dvh lg:grid-cols-[minmax(360px,440px)_1fr]">
      <div className="lg:h-dvh lg:overflow-y-auto">{listPane}</div>
      <div className={`min-w-0 lg:h-dvh lg:overflow-y-auto lg:border-l lg:border-sep ${cardId ? "" : "hidden lg:block"}`}>
        {cardId ? (
          <CardDetail key={cardId} id={cardId} role={role} backTo={`${base}${q}`} />
        ) : (
          <div className="grid h-full place-items-center">
            <StateView kind="empty" audience="staff" title="왼쪽에서 카드를 골라 주세요" sub="긴급 카드가 맨 위에 있어요" />
          </div>
        )}
      </div>
    </div>
  );
}

export function BackLink({ to }: { to: string }) {
  return <SharedBackLink to={to} label="받은함" className="lg:hidden" />;
}
