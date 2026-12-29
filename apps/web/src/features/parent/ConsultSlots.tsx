import { useState } from "react";
import { ApiError } from "@/api/client";
import { useChooseSlots, type RequestDetail } from "@/api/requests";
import { Decide } from "./chat";

/** 칩에 쓰는 짧은 시간: "12월 7일(월) 14:00" */
export const slotShort = (p: { start: string }) => {
  const a = new Date(p.start);
  const day = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", month: "long", day: "numeric" }).format(a);
  const wd = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", weekday: "short" }).format(a);
  const t = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false }).format(a);
  return `${day}(${wd}) ${t}`;
};

const pill = "inline-flex h-10 items-center rounded-full px-4 text-footnote font-bold active:scale-[.97] disabled:opacity-40";

/**
 * 상담 시간 고르기 (API 8)를 대화로(12/03 성주): 버디가 후보가 왔다고 말하고, 시간은 칩으로 1~3개 고른다.
 * 고르면 내 말풍선에 고른 시간이 남는다(서버 상태 chosen_by_parent에서 그린다). 맞는 시간이 없으면 원하는 때를 적어 새 후보를 받는다.
 * 확정되면 이 부품은 숨고, 확정 안내는 버디가 한다.
 */
export function ConsultSlots({ requestId, status, consultation, onSay }: { requestId: string; status: string; consultation: NonNullable<RequestDetail["consultation"]>; onSay: (text: string, error?: boolean) => void }) {
  const choose = useChooseSlots(requestId);
  const [picked, setPicked] = useState<number[]>([]);
  const [wantOther, setNoFit] = useState(false);
  const [wish, setWish] = useState("");
  /* 이미 시작한 후보는 서버가 받지 않는다(SLOT_PAST). 고른 시간은 지나도 그대로 보여 준다 */
  const live = consultation.slots.filter((s) => s.status === "chosen_by_parent" || (s.status !== "discarded" && Date.parse(s.period.start) > Date.now()));
  const chosen = live.filter((s) => s.status === "chosen_by_parent");
  const canPick = !consultation.booking && status === "needs_info"; /* 서버는 이 상태에서만 고른 시간을 받는다 */
  /* 후보가 모두 지났으면 고를 것이 없으니 바로 원하는 때를 묻는다 */
  const allPast = canPick && !live.length && consultation.slots.some((s) => s.status === "proposed");
  const noFit = wantOther || allPast;

  /* 대화 화면이라 아래 토스트 대신 버디가 대화 안에서 알려 준다(12/03) */
  const fail = (e: unknown) => {
    const code = e instanceof ApiError ? e.code : undefined;
    onSay(code === "SLOT_TAKEN" ? "그 시간은 방금 다른 분이 골랐어요. 다른 시간을 골라 주세요." : code === "SLOT_PAST" ? "이미 시작한 시간이에요. 다른 시간을 골라 주세요." : code === "INVALID_TRANSITION" ? "지금은 시간을 고를 수 없어요. 상담 상태가 바뀌었는지 확인해 주세요." : "시간을 보내지 못했어요. 다시 눌러 주세요.", true);
    setPicked([]);
  };
  const submit = () =>
    choose.mutate(noFit ? { none_fit: true, preferred_times: wish.trim() } : { slot_ids: picked }, {
      onSuccess: () => { if (noFit) onSay(`‘${wish.trim()}’로 원하는 때를 알렸어요. 새 후보가 오면 다시 골라 주세요.`); setPicked([]); setNoFit(false); setWish(""); },
      onError: fail,
    });

  if (consultation.booking || (!live.length && !allPast)) return null;
  if (!canPick) {
    return chosen.length ? (
      <p className="ml-auto max-w-[80%] rounded-2xl rounded-br-sm bg-brand-fill px-3.5 py-2.5 text-callout leading-relaxed text-on-brand">{chosen.map((x) => slotShort(x.period)).join(", ")}{chosen.length > 1 ? " 중에 상담하고 싶어요" : "에 상담하고 싶어요"}</p>
    ) : null;
  }
  return (
    <>
      {/* 12/24 성주: 위 상태(시간을 골라 주세요)·버디 줄·카드 제목이 같은 말을 되풀이해 카드 하나로 */}
      <Decide q={noFit ? "원하는 때를 적어 주세요" : "고를 수 있는 시간이에요. 1~3개 골라 주세요"} sub={allPast ? "알려 드린 시간이 모두 지났어요. 적어 주신 때를 보고 다시 알려 드려요." : noFit ? "적어 주신 때를 보고 고를 수 있는 시간을 다시 알려 드려요." : consultation.off_wish ? "부탁하신 때에는 빈 시간이 없어 가까운 시간을 알려 드려요. 고르시면 선생님이 하나로 확정해요." : "선생님이 그중 하나로 확정해요."} label="상담 시간 고르기"><div data-quick className="grid gap-2">
        {!noFit && (
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="후보 시간">
            {live.map((s) => {
              const on = picked.includes(s.id);
              return (
                <button key={s.id} type="button" data-tone="pick" aria-pressed={on} onClick={() => setPicked((p) => (on ? p.filter((x) => x !== s.id) : p.length < 3 ? [...p, s.id] : p))}
                  className={`h-10 rounded-full border-[1.5px] px-3.5 text-footnote font-bold active:scale-[.97] ${on ? "border-ink bg-ink text-card" : "border-sep bg-card text-ink"}`}>
                  {slotShort(s.period)}
                </button>
              );
            })}
          </div>
        )}
        {noFit && (
          <input autoFocus value={wish} maxLength={200} onChange={(e) => setWish(e.target.value)} placeholder="예: 다음 주 화요일 오후" aria-label="원하는 때"
            className="h-11 rounded-full border-[1.5px] border-line bg-card px-4 text-body outline-none focus:border-accent" />
        )}
        <div className="flex flex-wrap gap-1.5">
          <button type="button" disabled={choose.isPending || (noFit ? !wish.trim() : picked.length === 0)} onClick={submit} data-tone="main" className={`${pill} bg-brand-fill text-on-brand`}>
            {choose.isPending ? "보내는 중" : noFit ? "이때로 알리기" : `이 시간으로 보내기${picked.length ? ` (${picked.length})` : ""}`}
          </button>
          {live.length > 0 && (
            <button type="button" onClick={() => { setNoFit((v) => !v); setPicked([]); }} data-tone="quiet" className={`${pill} bg-fill text-ink`}>{noFit ? "후보에서 고를게요" : "맞는 시간이 없어요"}</button>
          )}
        </div>
      </div></Decide>
    </>
  );
}
