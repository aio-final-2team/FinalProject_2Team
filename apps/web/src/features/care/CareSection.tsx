import { pickupNotice } from "@/features/care/pickupNotice";
import { useEffect, useState } from "react";
import { RELATION_LABEL, type Relation } from "@/api/account";
import { ApiError } from "@/api/client";
import { MISSING_LABEL, SAID_LABEL, careByDay, careDay, careSaid, careSaidShort, careWas, useCareDecision, useCareRequests, type CareItem, type CareType } from "@/api/care";
import { careOrder } from "@/v2/live/careClock";
import { isCancelled } from "@/domain/status";
import { dateLabel, todayKST } from "@/domain/notes";
import { careWasLine } from "@/v2/live/CareV2";
import { needsBusCheck, busCheckWarning, busCheckLabel, busCheckShort, isBusPickup, pickupCheck, pickupCheckShort } from "@/domain/wording";
import { PICKUP_CHECK_OPTIONS, pickupCheckLine, pickupCheckPrompt, type PickupCheckMethod } from "@/features/care/pickupCheck";
import { useRequest } from "@/api/requests";
import { Button } from "@/components/Button";
import { Icon } from "@/components/Icon";
import { QueryState } from "@/components/QueryState";
import { Sheet } from "@/components/Sheet";
import { useToast } from "@/components/Toast";

const TYPE = { pickup: { label: "귀가", icon: "handover" }, medication: { label: "투약", icon: "medication" } } as const;

/**
 * 아이들이 보낸 귀가·투약 요청. 확인 → 완료 두 단계이고, 할 수 없는 요청은 사유를 적어 거절한다(보호자에게 전달).
 * 완료 때 적은 결과 한 줄(선택)은 그날 알림장 입력에 들어간다. 비우면 서버가 시각 없는 기본 문장을 만든다.
 * 12/02 시안: 종류 탭 안에서 확인할 요청 → 오늘 할 일 → 끝남(1B), 주의는 짧은 칩(2A), 확인은 보호자 원문 시트(3A),
 * 투약 완료는 원문을 다시 보는 시트(투약 5R), 귀가 완료는 카드 안에서(4B). 주의 요청이 있는 탭에는 분홍 점.
 * 보호자가 새 글을 쓰거나 입력을 고치면 판이 바뀌어 409가 난다 (문서 3.27). 학부모가 취소한 요청은 status_label이 '취소함'으로 온다.
 */
export function CareSection({ classroomId, all, initialType = "pickup", request }: { classroomId?: string; all?: boolean; initialType?: CareType; request?: string | null }) {
  const q = useCareRequests(classroomId, all);
  const decide = useCareDecision();
  const toast = useToast();
  const [confirming, setConfirming] = useState<CareItem | null>(null);
  const [giving, setGiving] = useState<CareItem | null>(null);
  const [handing, setHanding] = useState<CareItem | null>(null);
  const [pastOpen, setPastOpen] = useState(false);
  const [lineOpen, setLineOpen] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [rejecting, setRejecting] = useState<CareItem | null>(null);
  const [reason, setReason] = useState("");
  const [results, setResults] = useState<Record<string, string>>({});
  const [actualTimes, setActualTimes] = useState<Record<string, string>>({});
  const [handoverChecks, setHandoverChecks] = useState<Record<string, PickupCheckMethod>>({});
  const [busAcks, setBusAcks] = useState<Record<string, boolean>>({});

  const [tab, setTab] = useState<CareType>(initialType);
  const [target, setTarget] = useState(request);
  useEffect(() => {
    if (target && q.data) {
      document.getElementById(`care-request-${target}`)?.scrollIntoView({ block: "nearest" });
    }
  }, [target, q.data]);
  const everything = q.data ?? [];
  const list = everything.filter((c) => c.type === tab);
  const today = todayKST();
  /* 오늘 할 것만 '오늘 할 일'에 둔다(담임 오늘 케어와 같은 기준). 지난 날·다음 날 것은 날짜를 붙여 아래에 따로 둔다 */
  const { now: open, past, next } = careByDay(list, today);
  const closed = list.filter((c) => c.status === "completed" || c.status === "rejected");
  const toConfirm = open.filter((c) => c.next_action === "confirm");
  const toDo = open.filter((c) => c.next_action === "complete").sort((a, b) => careOrder(a) - careOrder(b));
  const warn = (c: CareItem) => (needsBusCheck(c) ? busCheckShort(c) : c.type === "pickup" && !isBusPickup(c) && (c.unregistered_pickup || c.pickup_recheck) ? pickupCheckShort(c) : c.care_checks?.includes("medications") ? "글에 약이 둘 이상이에요. 글을 보고 모두 확인해 주세요" : c.type === "medication" && c.missing_fields.length ? `빠진 정보: ${c.missing_fields.map((f) => MISSING_LABEL[f] ?? f).join(", ")}` : null);
  const count = (t: "pickup" | "medication") => careByDay(everything, today).now.filter((c) => c.type === t).length;
  const flagged = (t: "pickup" | "medication") => careByDay(everything, today).now.some((c) => c.type === t && !!warn(c));
  const TABS = [
    { k: "pickup", label: "귀가", n: count("pickup"), dot: flagged("pickup") },
    { k: "medication", label: "투약", n: count("medication"), dot: flagged("medication") },
  ] as const;

  const fail = (e: unknown, c: CareItem, what: string, retry: () => void) => {
    const conflict = e instanceof ApiError && e.status === 409;
    toast({
      kind: "error",
      title: conflict ? "보호자가 방금 내용을 바꿨어요" : e instanceof ApiError && e.status === 422 ? e.message : `${what} 기록을 남기지 못했어요`,
      sub: conflict ? "최신 내용으로 다시 불러왔어요.\n확인하고 다시 눌러 주세요" : e instanceof ApiError && e.status === 422 ? "입력과 직접 확인한 내용을 확인해 주세요" : "연결을 확인하고 다시 눌러 주세요",
      ...(conflict ? {} : { action: { label: "다시 시도", run: retry } }),
    });
    void c;
  };

  const run = (c: CareItem, after?: () => void, pickupCheckMethod?: PickupCheckMethod, busCheck = false) => {
    if (!c.next_action) return;
    const what = c.next_action === "confirm" ? "확인" : "완료";
    setBusyId(c.id);
    decide.mutate(
      { id: c.id, decision: c.next_action, version: c.version, type: c.type, result_line: results[c.id], ...(c.type === "medication" && c.next_action === "complete" && actualTimes[c.id] ? { actual_time: actualTimes[c.id], actual_date: careDay(c) } : {}), ...(pickupCheckMethod ? { pickup_check: pickupCheckMethod } : {}), ...(busCheck || busAcks[`${c.id}:${c.version}`] ? { bus_check: true } : {}) },
      {
        onSuccess: () => {
          after?.();
          if (c.next_action === "complete") {
            setResults((r) => { const next = { ...r }; delete next[c.id]; return next; });
            setActualTimes((r) => { const next = { ...r }; delete next[c.id]; return next; });
            setHandoverChecks((m) => { const next = { ...m }; delete next[`${c.id}:${c.version}`]; return next; });
            setBusAcks((m) => { const next = { ...m }; delete next[`${c.id}:${c.version}`]; return next; });
          }
          toast({ kind: "ok", title: c.next_action === "confirm" ? "요청을 확인했어요" : c.type === "medication" ? "투약을 기록했어요" : "인계를 기록했어요", sub: c.next_action === "confirm" ? "보호자에게 확인했다는 알림이 가요" : "보호자에게 완료 알림이 가고, 결과 한 줄은 오늘 알림장을 만들 때 들어가요" });
        },
        onError: (e) => fail(e, c, what, () => run(c, after, pickupCheckMethod, busCheck)),
        onSettled: () => setBusyId(null),
      },
    );
  };

  /* 확인한 뒤(오늘 할 일)에 못 하게 되면 '거절' 대신 상황에 맞는 말로 묻는다. 서버는 모두 사유를 남기는 반려(FR-16) */
  const mode = !rejecting ? "reject" : rejecting.next_action !== "complete" ? "reject" : rejecting.type === "medication" ? "missed" : "differ";
  const COPY = {
    reject: { title: "이 요청을 거절할까요?", hint: "예: 투약 의뢰서가 없어서 약을 먹일 수 없어요", chips: [] as string[], button: "거절하기", done: "요청을 거절했어요" },
    missed: { title: "투약을 못 했나요?", hint: "예: 아이가 약을 뱉어서 먹이지 못했어요", chips: ["약을 받지 못했어요", "아이가 먹지 않았어요"], button: "못했다고 알리기", done: "보호자에게 알렸어요" },
    differ: { title: "요청 내용과 다른가요?", hint: "예: 할머니 대신 아버지가 오셨어요", chips: ["다른 분이 데리러 왔어요", "시간이 달라요"], button: "다르다고 알리기", done: "보호자에게 알렸어요" },
  }[mode];
  const reject = () => {
    if (!rejecting) return;
    const c = rejecting;
    decide.mutate(
      { id: c.id, decision: "reject", version: c.version, reason_text: reason.trim() },
      {
        onSuccess: () => { setRejecting(null); setReason(""); toast({ kind: "ok", title: COPY.done, sub: "적은 사유가 보호자에게 전달돼요" }); },
        onError: (e) => { setRejecting(null); fail(e, c, "거절", () => setRejecting(c)); },
      },
    );
  };

  const row = (c: CareItem, action?: React.ReactNode) => {
    const w = warn(c);
    return (
      <li key={c.id} id={`care-request-${c.id}`} className={`grid gap-2 px-3 py-3 [&+&]:border-t [&+&]:border-sep ${target === c.id ? "bg-tint" : ""}`}>
        <div className="flex items-start gap-3">
          <span className={`grid size-8 shrink-0 place-items-center rounded-lg text-caption font-bold ${c.type === "medication" ? "bg-lav-tint text-lav" : "bg-tint text-accent-ink"}`}>{TYPE[c.type].label}</span>
          <span className="min-w-0 flex-1">
            <span className="flex items-baseline gap-2">
              {c.child_name && <b className="text-callout">{c.child_name}</b>}
              {careDay(c) !== today && <span className="text-footnote font-semibold tabular-nums text-ink2">{dateLabel(careDay(c))}</span>}
              {!careSaid(c) && c.medication_time && <span className="text-footnote font-semibold tabular-nums text-ink2">{c.medication_time}</span>}
              {!careSaid(c) && c.type === "pickup" && c.pickup_time && <span className="text-footnote font-semibold tabular-nums text-ink2">{c.pickup_time} 희망</span>}
            </span>
            {careSaid(c) && <span className="mt-0.5 block text-callout font-semibold text-ink"><span className="block text-caption text-ink2">{SAID_LABEL}</span>{careSaidShort(careSaid(c)!.body)}</span>}
            <span className="mt-0.5 block text-footnote text-ink">{careSaid(c) ? careWasLine(c) : c.title}</span>
            {w && <span className="mt-1.5 inline-flex h-6 items-center rounded-full bg-[color-mix(in_oklab,var(--danger)_14%,transparent)] px-2 text-caption font-bold text-danger">{w}</span>}
            {c.type === "pickup" && !!c.pickup_checks?.length && (
              <span className="mt-1.5 grid gap-0.5 rounded-lg bg-g px-2.5 py-1.5 text-caption" aria-label="직접 확인 기록">
                <span className="font-bold text-ink2">직접 확인 기록</span>
                {c.pickup_checks.map((chk, idx) => (
                  <span key={`${chk.step}-${idx}`} className="tabular-nums text-ink">{pickupCheckLine(chk, today)}</span>
                ))}
              </span>
            )}
            {pickupNotice(c) && <span role="note" className={`mt-1 block text-footnote font-semibold ${c.pickup_notice?.state === "pending" ? "text-ink2" : "text-danger"}`}>{pickupNotice(c)}</span>}
            {c.result_line && <span className="mt-1 block text-footnote font-semibold text-ok">{c.result_line}</span>}
            {c.status === "rejected" && <span className="mt-1 block text-footnote font-semibold text-ink2">{isCancelled(c) ? "보호자가 취소했어요" : "거절했어요"}</span>}
          </span>
        </div>
        {action}
      </li>
    );
  };
  const confirmRow = (c: CareItem) => row(c, (
    <div className="grid grid-cols-[1fr_2fr] gap-2">
      <button type="button" disabled={busyId === c.id} onClick={() => { setReason(""); setRejecting(c); }} className="h-10 rounded-lg bg-fill text-footnote font-semibold text-ink active:scale-[.97] disabled:opacity-50">거절</button>
      <button type="button" disabled={busyId === c.id} onClick={() => setConfirming(c)} className="h-10 rounded-lg bg-tint text-footnote font-semibold text-accent-ink active:scale-[.97] disabled:opacity-50">확인했어요</button>
    </div>
  ));
  const doRow = (c: CareItem) => {
    const checkKey = `${c.id}:${c.version}`;
    const selectedCheck = handoverChecks[checkKey];
    const needHandoverCheck = c.type === "pickup" && !isBusPickup(c) && (c.unregistered_pickup || c.pickup_recheck);
    const needBusAck = needsBusCheck(c);
    const busAck = !!busAcks[checkKey];
    return row(c, c.type === "medication" ? (
      <button type="button" disabled={busyId === c.id} onClick={() => setGiving(c)} className="h-10 rounded-lg bg-tint text-footnote font-semibold text-accent-ink active:scale-[.97] disabled:opacity-50">투약했어요</button>
    ) : (
      <div className="grid gap-2">
        {needBusAck && (
          <button type="button" role="checkbox" aria-checked={busAck} onClick={() => setBusAcks((m) => ({ ...m, [checkKey]: !busAck }))} className={`flex min-h-10 items-center gap-2 rounded-xl px-3 text-left text-footnote font-semibold ${busAck ? "bg-tint text-accent-ink ring-1 ring-[var(--accent)]" : "bg-fill text-ink"}`}>
            <span className={`size-4 shrink-0 rounded-full border-2 ${busAck ? "border-accent bg-accent" : "border-ink2"}`} />
            {busCheckLabel(c)}
          </button>
        )}
        {needHandoverCheck && (
          <div className="grid gap-1.5">
            <span className="text-caption font-semibold text-ink2">{pickupCheckPrompt("complete")}</span>
            <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label={pickupCheckPrompt("complete")}>
              {PICKUP_CHECK_OPTIONS.complete.map((opt) => (
                <button key={opt.value} type="button" role="radio" aria-checked={selectedCheck === opt.value} onClick={() => setHandoverChecks((m) => ({ ...m, [checkKey]: opt.value }))} className={`min-h-9 rounded-full px-3 text-footnote font-semibold ${selectedCheck === opt.value ? "bg-tint text-accent-ink ring-1 ring-[var(--accent)]" : "bg-fill text-ink"}`}>
                  {opt.short}
                </button>
              ))}
            </div>
          </div>
        )}
        {lineOpen === c.id ? (
          <input autoFocus value={results[c.id] ?? ""} onChange={(e) => setResults((r) => ({ ...r, [c.id]: e.target.value }))} maxLength={200} aria-label="알림장에 남길 한 줄" placeholder="비우면 “귀가 요청을 완료 처리했어요”" className="h-10 rounded-lg border-[1.5px] border-line bg-card px-3 text-body outline-none focus:border-accent" />
        ) : (
          <button type="button" onClick={() => setLineOpen(c.id)} className="h-8 w-fit text-footnote font-semibold text-accent-ink">+ 알림장에 한 줄 남기기</button>
        )}
        <div className="grid grid-cols-[1fr_2fr] gap-2">
          <button type="button" disabled={busyId === c.id} onClick={() => { setReason(""); setRejecting(c); }} className="h-10 rounded-lg bg-fill text-footnote font-semibold text-ink active:scale-[.97] disabled:opacity-50">내용과 달라요</button>
          <button type="button" disabled={busyId === c.id || (needHandoverCheck && !selectedCheck) || (needBusAck && !busAck)} onClick={() => (careDay(c) === today ? run(c, () => setLineOpen(null), selectedCheck) : setHanding(c))} className="h-10 rounded-lg bg-tint text-footnote font-semibold text-accent-ink active:scale-[.97] disabled:opacity-50">인계했어요</button>
        </div>
      </div>
    ));
  };
  const anyRow = (c: CareItem) => (c.next_action === "confirm" ? confirmRow(c) : doRow(c));

  const showPast = pastOpen || past.some((c) => c.id === target);
  const group = (title: string, items: CareItem[], sub: string, render: (c: CareItem) => React.ReactNode) =>
    items.length > 0 && (
      <div className="mt-4">
        <div className="mb-2 flex items-baseline justify-between px-1">
          <h3 className="text-headline font-bold">{title}</h3>
          <span className="text-caption font-semibold text-ink2">{sub}</span>
        </div>
        <ul className="overflow-hidden rounded-2xl bg-card shadow-card">{items.map(render)}</ul>
      </div>
    );

  return (
    <section className="mt-5" aria-label="귀가·투약 요청">
      <div className="mb-1 flex gap-2" role="tablist" aria-label="요청 종류">
        {TABS.map((t) => (
          <button key={t.k} type="button" role="tab" aria-selected={tab === t.k} onClick={() => { setTab(t.k); setTarget(null); }} className={`inline-flex h-9 items-center gap-1.5 rounded-full px-3.5 text-footnote font-semibold ${tab === t.k ? "bg-ink text-card" : "bg-card text-ink shadow-card"}`}>
            {t.label} <span className="tabular-nums">{t.n}</span>
            {t.dot && <span className="size-1.5 rounded-full bg-[var(--home-pink,#ff7589)]" aria-label="확인이 필요한 요청 있음" />}
          </button>
        ))}
      </div>
      <QueryState queries={[q]} skeleton={2} errorTitle="귀가·투약 요청을 불러오지 못했어요">
        {open.length === 0 && (
          <p className="mt-4 rounded-2xl bg-card p-4 text-center text-callout text-ink2 shadow-card">{closed.some((c) => careDay(c) === today && !isCancelled(c)) ? `오늘 ${TYPE[tab].label} 요청을 모두 처리했어요` : `오늘 할 ${TYPE[tab].label} 요청이 없어요`}</p>
        )}
        {group("확인할 요청", toConfirm, `${toConfirm.length}건`, confirmRow)}
        {group("오늘 할 일", toDo, tab === "medication" ? "시각 순" : "희망 시각 순", doRow)}
        {group("다음 날 할 일", next, `${next.length}건`, anyRow)}

        {past.length > 0 && (
          <div className="mt-5">
            <button type="button" aria-expanded={showPast} onClick={() => setPastOpen((v) => !v)} className="flex w-full items-center justify-between px-1 text-headline font-bold">
              <span>지난 날 못 마친 요청 <span className="text-footnote font-semibold text-danger">{past.length}건</span></span>
              <Icon name="chevR" className={`size-4 text-ink2 transition-transform ${showPast ? "rotate-90" : ""}`} />
            </button>
            {showPast && <ul className="mt-2 overflow-hidden rounded-2xl bg-card shadow-card">{past.map(anyRow)}</ul>}
          </div>
        )}

        {closed.length > 0 && (
          <div className="mt-5">
            <button type="button" aria-expanded={done} onClick={() => setDone((v) => !v)} className="flex w-full items-center justify-between px-1 text-headline font-bold">
              <span>끝남 <span className="text-footnote font-semibold text-ink2">{closed.length}건</span></span>
              <Icon name="chevR" className={`size-4 text-ink2 transition-transform ${done ? "rotate-90" : ""}`} />
            </button>
            {done && <ul className="mt-2 overflow-hidden rounded-2xl bg-card shadow-card">{closed.map((c) => row(c))}</ul>}
          </div>
        )}
      </QueryState>

      {confirming && <ConfirmSheet c={confirming} busy={busyId === confirming.id} onClose={() => setConfirming(null)} onReject={() => { const c = confirming; setConfirming(null); setReason(""); setRejecting(c); }} onConfirm={(method, checked) => run(confirming, () => setConfirming(null), method, checked)} />}
      {giving && <GiveSheet onMissed={() => { const c = giving; setGiving(null); setReason(""); setRejecting(c); }} c={giving} busy={busyId === giving.id} line={results[giving.id] ?? ""} setLine={(v) => setResults((r) => ({ ...r, [giving.id]: v }))} actualTime={actualTimes[giving.id] ?? ""} setActualTime={(v) => setActualTimes((r) => ({ ...r, [giving.id]: v }))} onClose={() => setGiving(null)} onDone={() => run(giving, () => setGiving(null))} />}

      {handing && (() => {
        const key = `${handing.id}:${handing.version}`;
        const picked = handoverChecks[key];
        const needCheck = !isBusPickup(handing) && (handing.unregistered_pickup || handing.pickup_recheck);
        const needBusAck = needsBusCheck(handing);
        const busAck = !!busAcks[key];
        return (
          <Sheet open onClose={() => setHanding(null)} title={`${handing.child_name ?? ""} 귀가`.trim()}>
            <OtherDay c={handing} />
            <Said c={handing} />
            <Original id={handing.id} type="pickup" />
            {!!handing.pickup_checks?.length && (
              <div className="grid gap-0.5 rounded-xl bg-g px-3 py-2 text-caption" aria-label="직접 확인 기록">
                <span className="font-bold text-ink2">직접 확인 기록</span>
                {handing.pickup_checks.map((chk, idx) => (
                  <span key={`${chk.step}-${idx}`} className="tabular-nums text-ink">{pickupCheckLine(chk, today)}</span>
                ))}
              </div>
            )}
            {needBusAck && (
              <div className="grid gap-2">
                <p className="text-footnote font-bold text-danger">{busCheckWarning(handing!)}</p>
                <button type="button" role="checkbox" aria-checked={busAck} onClick={() => setBusAcks((m) => ({ ...m, [key]: !busAck }))} className={`flex min-h-11 items-center gap-2.5 rounded-xl px-3.5 text-left text-callout font-semibold ${busAck ? "bg-tint text-accent-ink ring-1 ring-[var(--accent)]" : "bg-fill text-ink"}`}>
                  <span className={`size-4 shrink-0 rounded-full border-2 ${busAck ? "border-accent bg-accent" : "border-ink2"}`} />
                  {busCheckLabel(handing!)}
                </button>
              </div>
            )}
            {needCheck && (
              <div className="grid gap-2">
                <p className="text-footnote font-bold text-danger">{pickupCheck(handing)}</p>
                <p className="text-caption font-semibold text-ink2">{pickupCheckPrompt("complete")}</p>
                <div className="grid gap-1.5" role="radiogroup" aria-label={pickupCheckPrompt("complete")}>
                  {PICKUP_CHECK_OPTIONS.complete.map((opt) => (
                    <button key={opt.value} type="button" role="radio" aria-checked={picked === opt.value} onClick={() => setHandoverChecks((m) => ({ ...m, [key]: opt.value }))} className={`flex min-h-11 items-center gap-2.5 rounded-xl px-3.5 text-left text-callout font-semibold ${picked === opt.value ? "bg-tint text-accent-ink ring-1 ring-[var(--accent)]" : "bg-fill text-ink"}`}>
                      <span className={`size-4 shrink-0 rounded-full border-2 ${picked === opt.value ? "border-accent bg-accent" : "border-ink2"}`} />
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>
            )}
            <div className="grid grid-cols-[1fr_2fr] items-end gap-2">
              <Button variant="plain" onClick={() => setHanding(null)}>닫기</Button>
              <Button loading={busyId === handing.id} lockedReason={needBusAck && !busAck ? "탑승·정류장을 확인해 주세요" : needCheck && !picked ? "직접 확인한 내용을 골라 주세요" : undefined} onClick={() => run(handing, () => { setHanding(null); setLineOpen(null); }, picked)}>인계했어요</Button>
            </div>
          </Sheet>
        );
      })()}

      <Sheet open={!!rejecting} onClose={() => setRejecting(null)} title={COPY.title}>
        <p className="text-footnote text-ink2">{rejecting?.child_name ? `${rejecting.child_name}의 ` : ""}{rejecting ? TYPE[rejecting.type].label : ""} 요청이에요. 적은 사유가 보호자에게 전달돼요.</p>
        <label className="grid gap-1.5">
          <span className="text-footnote font-semibold">사유</span>
          {COPY.chips.length > 0 && (
            <span className="flex flex-wrap gap-1.5">
              {COPY.chips.map((t) => (
                <button key={t} type="button" onClick={() => setReason(t)} className={`h-8 rounded-full px-3 text-footnote font-semibold ${reason === t ? "bg-tint text-accent-ink" : "bg-fill text-ink"}`}>{t}</button>
              ))}
            </span>
          )}
          <textarea value={reason} onChange={(e) => setReason(e.target.value)} maxLength={1000} rows={4} placeholder={COPY.hint} className="rounded-md border-[1.5px] border-line bg-card px-3 py-2.5 text-body outline-none focus:border-accent focus:shadow-[0_0_0_3px_var(--tint)]" />
        </label>
        <Button variant="danger" loading={decide.isPending} lockedReason={reason.trim() ? undefined : "사유를 적어 주세요"} onClick={reject}>{COPY.button}</Button>
        <Button variant="plain" size="sm" onClick={() => setRejecting(null)}>취소</Button>
      </Sheet>
    </section>
  );
}

/** 칸과 어긋나거나 아직 못 읽은 마지막 글. 칸보다 먼저 보인다 */
function Said({ c }: { c: CareItem }) {
  const last = careSaid(c);
  return last && (
    <div className="rounded-xl bg-lav-tint px-3 py-2.5">
      <span className="text-caption font-semibold text-ink2">{SAID_LABEL}</span>
      <p className="mt-1 whitespace-pre-line text-callout font-semibold [overflow-wrap:anywhere]">{last.body}</p>
      <p className="mt-1 text-caption text-ink2">아래는 {careWas(c)}이에요.</p>
    </div>
  );
}

/** 오늘이 아닌 날의 요청을 처리할 때만 보인다. 누르면 보호자께 알림이 지금 가니 날짜부터 알린다 */
function OtherDay({ c }: { c: CareItem }) {
  const day = careDay(c);
  if (day === todayKST()) return null;
  return <p role="note" className="text-callout font-semibold">{dateLabel(day)} 요청이에요. {c.next_action === "complete" && `실제로 ${c.type === "medication" ? "먹였을" : "인계했을"} 때만 눌러 주세요. `}보호자께는 지금 알림이 가요.</p>;
}

/** 보호자가 적은 원문(상세 API). AI가 고치지 않은 값 그대로 보여 준다(NFR-03) */
function Original({ id, type }: { id: string; type: CareItem["type"] }) {
  const detail = useRequest(id).data;
  const d = detail?.care;
  const original = detail?.messages.find((m) => m.sender_role === "parent" || m.sender_type === "user" && !m.sender_role);
  const rows = type === "medication"
    ? [["약", d?.medication_name], ["양", d?.medication_dose], ["시각", d?.medication_time]]
    : d?.pickup_method === "bus"
      ? [["하원 방법", "통학버스"], ["배정 정류장", d.bus_stop_name || "배정 없음"]]
      : [["데리러 오는 분", d?.pickup_name], ["관계", RELATION_LABEL[d?.pickup_relation as Relation] ?? d?.pickup_relation]];
  return (
    <div className="rounded-xl bg-g px-3 py-2.5 text-footnote">
      <span className="text-caption font-semibold text-ink2">보호자가 보낸 글</span>
      <p className="mt-1 whitespace-pre-wrap text-callout font-semibold [overflow-wrap:anywhere]">{original?.body ?? (detail ? "보호자 글을 확인할 수 없어요" : "보호자 글을 불러오는 중이에요")}</p>
      <p className="mt-2 text-caption font-semibold text-ink2">보호자가 적은 내용 그대로예요</p>
      <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-ink2">{k}</dt>
            <dd className="font-semibold">{d ? v || "적지 않았어요" : "불러오는 중"}</dd>
          </div>
        ))}
      </dl>
      {type === "pickup" && pickupNotice(d) && <p role="note" className={`mt-2 text-callout font-semibold ${d?.pickup_notice?.state === "pending" ? "text-ink2" : "text-danger"}`}>{pickupNotice(d)}</p>}
    </div>
  );
}

function ConfirmSheet({ c, busy, onClose, onConfirm, onReject }: { c: CareItem; busy: boolean; onClose: () => void; onConfirm: (method?: PickupCheckMethod, busCheck?: boolean) => void; onReject: () => void }) {
  const [method, setMethod] = useState<PickupCheckMethod | null>(null);
  const [busAck, setBusAck] = useState(false);
  const unassignedBus = needsBusCheck(c);
  const unregistered = c.type === "pickup" && !isBusPickup(c) && (c.unregistered_pickup || c.pickup_recheck);
  useEffect(() => { setMethod(null); setBusAck(false); }, [c.id, c.version]);
  return (
    <Sheet open onClose={onClose} title={`${c.child_name ?? ""} ${TYPE[c.type].label} 요청 확인`.trim()}>
      <OtherDay c={c} />
      <Said c={c} />
      <Original id={c.id} type={c.type} />
      {unassignedBus && (
        <div className="grid gap-2">
          <p className="text-footnote font-bold text-danger">{busCheckWarning(c)}</p>
          <button type="button" role="checkbox" aria-checked={busAck} onClick={() => setBusAck((v) => !v)} className={`flex min-h-11 items-center gap-2.5 rounded-xl px-3.5 text-left text-callout font-semibold ${busAck ? "bg-tint text-accent-ink ring-1 ring-[var(--accent)]" : "bg-fill text-ink"}`}>
            <span className={`size-4 shrink-0 rounded-full border-2 ${busAck ? "border-accent bg-accent" : "border-ink2"}`} />
            {busCheckLabel(c)}
          </button>
        </div>
      )}
      {unregistered && (
        <div className="grid gap-2">
          <p className="text-footnote font-bold text-danger">{pickupCheck(c)}</p>
          <p className="text-caption font-semibold text-ink2">{pickupCheckPrompt("confirm")}</p>
          <div className="grid gap-1.5" role="radiogroup" aria-label={pickupCheckPrompt("confirm")}>
            {PICKUP_CHECK_OPTIONS.confirm.map((opt) => (
              <button key={opt.value} type="button" role="radio" aria-checked={method === opt.value} onClick={() => setMethod(opt.value)} className={`flex min-h-11 items-center gap-2.5 rounded-xl px-3.5 text-left text-callout font-semibold ${method === opt.value ? "bg-tint text-accent-ink ring-1 ring-[var(--accent)]" : "bg-fill text-ink"}`}>
                <span className={`size-4 shrink-0 rounded-full border-2 ${method === opt.value ? "border-accent bg-accent" : "border-ink2"}`} />
                {opt.label}
              </button>
            ))}
          </div>
          <p className="text-caption text-ink2">확인 기록은 원장님과 선생님 화면에 함께 남아요.</p>
        </div>
      )}
      <div className="grid grid-cols-[1fr_2fr] items-end gap-2">
        <Button variant="plain" onClick={onReject}>거절</Button>
        <Button loading={busy} lockedReason={unassignedBus && !busAck ? "탑승·정류장을 확인해 주세요" : unregistered && !method ? "직접 확인한 내용을 골라 주세요" : undefined} onClick={() => onConfirm(method ?? undefined, busAck)}>확인했어요</Button>
      </div>
    </Sheet>
  );
}

function GiveSheet({ c, busy, line, setLine, actualTime, setActualTime, onClose, onDone, onMissed }: { onMissed: () => void; c: CareItem; busy: boolean; line: string; setLine: (v: string) => void; actualTime: string; setActualTime: (v: string) => void; onClose: () => void; onDone: () => void }) {
  return (
    <Sheet open onClose={onClose} title={`${c.child_name ?? ""} 투약`.trim()}>
      <p className="-mt-1 text-footnote text-ink2">투약 전에 보호자 원문을 한 번 더 봐 주세요</p>
      <OtherDay c={c} />
      <Said c={c} />
      <Original id={c.id} type="medication" />
      <label className="grid gap-1.5">
        <span className="text-footnote font-semibold">실제 먹인 시각 (선택)</span>
        <span className="text-caption text-ink2">비우면 시각 없이 완료로 남겨요.</span>
        <input type="time" aria-label="실제 먹인 시각" value={actualTime} onChange={(e) => setActualTime(e.target.value)} className="h-11 rounded-lg border-[1.5px] border-line bg-card px-3 text-body outline-none focus:border-accent" />
      </label>
      <label className="grid gap-1.5">
        <span className="text-footnote font-semibold">알림장에 남길 한 줄 (선택)</span>
        <input value={line} onChange={(e) => setLine(e.target.value)} maxLength={200} placeholder="비우면 “투약 완료 처리했어요”" className="h-11 rounded-lg border-[1.5px] border-line bg-card px-3 text-body outline-none focus:border-accent" />
      </label>
      <div className="grid grid-cols-[1fr_2fr] gap-2">
        <Button variant="plain" onClick={onMissed}>못했어요</Button>
        <Button loading={busy} onClick={onDone}>투약했어요</Button>
      </div>
    </Sheet>
  );
}
