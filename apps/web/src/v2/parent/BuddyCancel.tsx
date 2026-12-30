/* 학부모 v2 · 말로 취소를 요청했을 때 띄우는 확인 카드.
   - AI가 cancel 의도를 읽어도 자동으로 취소하거나 덧붙이지 않는다.
   - 보호자가 단추를 직접 눌러야 기존 서버 길(POST /api/v1/requests/{id}/cancel)을 호출한다.
   - 무엇이 취소되고 무엇이 아직 남는지(형제 복사본·다른 날짜·5건 초과) 한눈에 보여 준다.
   - 이미 끝난(투약·하원 완료) 부탁은 되돌릴 수 없다고 알리고 선생님께 전할 카드로 이어 준다. */
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { TYPE_LABEL, useMyRequests, type RequestSummary } from "@/api/requests";
import { dayFull, type CancelKind } from "./BuddyFound";
import { md } from "./data";

export type CancelChild = { id: string; display_name: string };

export type CancelGroups = {
  cancelable: RequestSummary[];
  totalCancelable: number;
  moreCount: number;
  irreversible: RequestSummary[];
  completedToday: RequestSummary | null;
  openOther: RequestSummary[];
  alreadyCancelled: RequestSummary[];
  otherChildrenCancelable: RequestSummary[];
  namedChildren: CancelChild[];
};

const isCancelled = (r: RequestSummary) => r.status === "rejected" && r.resolution === "cancelled";
const isCare = (r: RequestSummary) => r.type === "medication" || r.type === "pickup";
const shortTitle = (t?: string | null) => (t && t.length >= 40 ? `${t.trimEnd()}…` : t ?? null);
const kstDayOf = (ms: number) => new Date(ms + 9 * 3_600_000).toISOString().slice(0, 10);

/** 서버는 이전 요청 연결(previous_request_id)을 끝난 요청(completed·rejected)에만 허용한다. */
export const canLinkPrev = (r?: { status?: string } | null) =>
  r?.status === "completed" || r?.status === "rejected";

const isCancelableNow = (r: RequestSummary, now: number) => {
  if (isCare(r)) return r.status === "received" || r.status === "assigned";
  if (r.type === "consultation" && r.status === "sent_or_booked") {
    return !(r.consult_start && Date.parse(r.consult_start) <= now);
  }
  return false;
};

export function classifyCancelTargets(
  items: RequestSummary[],
  opts: {
    childId?: string;
    multiChild: boolean;
    kind: CancelKind;
    justSentId?: string;
    text?: string;
    kids?: CancelChild[];
    today?: string;
    now?: number;
  },
): CancelGroups {
  const now = opts.now ?? Date.now();
  const today = opts.today ?? kstDayOf(now);
  const text = opts.text ?? "";
  const knownKids: CancelChild[] = opts.kids?.length
    ? opts.kids
    : Array.from(
        new Map(
          items
            .filter((r): r is RequestSummary & { child_id: string; child_name: string } => !!r.child_id && !!r.child_name)
            .map((r) => [r.child_id, { id: r.child_id, display_name: r.child_name }]),
        ).values(),
      );
  const namedChildren = opts.multiChild && text
    ? knownKids.filter((k) => k.display_name && text.includes(k.display_name))
    : [];

  const isPastCare = (r: RequestSummary) => isCare(r) && !!r.care_date && r.care_date < today;
  const matchingAll = items.filter((r) => (opts.kind === "any" || r.type === opts.kind) && !isPastCare(r));

  const targetIds = namedChildren.length > 0
    ? new Set(namedChildren.map((k) => k.id))
    : opts.childId
      ? new Set([opts.childId])
      : null;
  const inPrimaryChild = (r: RequestSummary) =>
    !targetIds
      ? true
      : opts.multiChild || namedChildren.length > 0
        ? !!r.child_id && targetIds.has(r.child_id)
        : !r.child_id || targetIds.has(r.child_id);

  const primaryBase = matchingAll.filter(inPrimaryChild);
  const roots = new Set<string>();
  if (opts.justSentId && namedChildren.length === 0) roots.add(opts.justSentId);
  for (const r of primaryBase) {
    roots.add(r.id);
    if (r.copied_from) roots.add(r.copied_from);
  }
  const baseIds = new Set(primaryBase.map((r) => r.id));
  const siblingCopies = opts.multiChild
    ? matchingAll.filter((r) => !baseIds.has(r.id) && (roots.has(r.id) || (!!r.copied_from && roots.has(r.copied_from))))
    : [];
  const primary = [...primaryBase, ...siblingCopies];
  const coveredIds = new Set(primary.map((r) => r.id));

  const order = (a: RequestSummary, b: RequestSummary) =>
    (a.id === opts.justSentId ? 0 : 1) - (b.id === opts.justSentId ? 0 : 1) ||
    (opts.justSentId && a.copied_from === opts.justSentId ? 0 : 1) - (opts.justSentId && b.copied_from === opts.justSentId ? 0 : 1) ||
    b.updated_at.localeCompare(a.updated_at);

  const cancelable: RequestSummary[] = [];
  const irreversible: RequestSummary[] = [];
  const openOther: RequestSummary[] = [];
  const alreadyCancelled: RequestSummary[] = [];

  for (const r of primary) {
    if (isCancelled(r)) {
      alreadyCancelled.push(r);
      continue;
    }
    if (isCare(r)) {
      if (r.status === "received" || r.status === "assigned") cancelable.push(r);
      else if (r.status === "completed") irreversible.push(r);
      continue;
    }
    if (r.type === "consultation") {
      if (r.status === "sent_or_booked") {
        const started = !!r.consult_start && Date.parse(r.consult_start) <= now;
        (started ? irreversible : cancelable).push(r);
      } else if (r.status === "completed") {
        irreversible.push(r);
      } else if (r.status !== "rejected") {
        openOther.push(r);
      }
      continue;
    }
    if (r.status !== "completed" && r.status !== "rejected") {
      openOther.push(r);
    }
  }

  cancelable.sort(order);
  irreversible.sort(order);
  openOther.sort(order);
  alreadyCancelled.sort(order);

  // 이름은 글자로만 찾으므로(하늘·"하늘색 약") 다른 아이에게 남은 부탁은 언제나 알려 준다.
  const otherChildrenCancelable = opts.multiChild
    ? matchingAll.filter((r) => !coveredIds.has(r.id) && isCancelableNow(r, now)).sort(order)
    : [];

  const shownCancelable = cancelable.slice(0, 5);
  const completedToday = irreversible.find((r) => isCare(r) && r.status === "completed" && r.care_date === today) ?? null;

  return {
    cancelable: shownCancelable,
    totalCancelable: cancelable.length,
    moreCount: Math.max(0, cancelable.length - shownCancelable.length),
    irreversible,
    completedToday,
    openOther,
    alreadyCancelled,
    otherChildrenCancelable,
    namedChildren,
  };
}

export function irreversibleLine(r: RequestSummary, withDraftBelow = false) {
  const tail = withDraftBelow ? " 아래 글로 선생님께 함께 전해 주세요." : " 선생님께 바로 전해 드릴까요?";
  if (r.type === "medication") return `이미 투약을 마쳐서 취소할 수 없어요.${tail}`;
  if (r.type === "pickup") return `이미 하원 인계를 마쳐서 취소할 수 없어요.${tail}`;
  return `이미 시작했거나 끝난 상담이라 취소할 수 없어요.${tail}`;
}

type ItemState = "done" | "conflict" | "error";

export function CancelCard({
  ids,
  text,
  notice,
  multiChild,
  moreCount = 0,
  moreKind,
  otherChildrenNotice,
  irreversibleTarget,
  onTellTeacher,
}: {
  ids: string[];
  text: string;
  notice?: string;
  multiChild?: boolean;
  moreCount?: number;
  moreKind?: CancelKind;
  otherChildrenNotice?: string;
  irreversibleTarget?: { id: string; status: string } | null;
  onTellTeacher: (prevId: string | undefined, body: string) => void;
}) {
  const qc = useQueryClient();
  const reqs = useMyRequests();
  const [kept, setKept] = useState(false);
  const [state, setState] = useState<Record<string, ItemState>>({});
  const cancelMut = useMutation({
    mutationFn: (id: string) => api(`/api/v1/requests/${id}/cancel`, { method: "POST" }),
    onSuccess: (_, id) => {
      setState((prev) => ({ ...prev, [id]: "done" }));
      void qc.invalidateQueries?.({ queryKey: ["request", id] });
      void qc.invalidateQueries?.({ queryKey: ["my-requests"] });
    },
    onError: (e, id) => {
      const conflict = e instanceof ApiError && e.status === 409;
      setState((prev) => ({ ...prev, [id]: conflict ? "conflict" : "error" }));
      if (conflict) {
        void qc.invalidateQueries?.({ queryKey: ["request", id] });
        void qc.invalidateQueries?.({ queryKey: ["my-requests"] });
      }
    },
  });

  const now = Date.now();
  const all = reqs.data?.items ?? [];
  const rows = ids.map((id) => all.find((r) => r.id === id)).filter((r): r is RequestSummary => !!r);

  const isRowDone = (r: RequestSummary) => state[r.id] === "done" || isCancelled(r);
  const isRowBlocked = (r: RequestSummary) => {
    if (isRowDone(r)) return false;
    if (state[r.id] === "conflict") return true;
    if (r.status === "completed") return true;
    if (r.status === "rejected" && !isCancelled(r)) return true;
    if (r.type === "consultation") {
      const started = !!r.consult_start && Date.parse(r.consult_start) <= now;
      if (r.status !== "sent_or_booked" || started) return true;
    }
    return false;
  };
  const blockedLine = (r: RequestSummary) => {
    if (r.type === "consultation") {
      const started = !!r.consult_start && Date.parse(r.consult_start) <= now;
      if (started || r.status === "completed") return "이미 시작했거나 끝난 상담이라 취소할 수 없어요.";
      if (r.status !== "sent_or_booked" && r.status !== "rejected") return "상담 상태가 바뀌어 바로 취소할 수 없어요.";
    }
    return "선생님이 이미 처리해서 취소할 수 없어요.";
  };

  const doneRows = rows.filter(isRowDone);
  const pendingRows = rows.filter((r) => !isRowDone(r) && !isRowBlocked(r));

  if (kept && doneRows.length === 0) {
    return (
      <section className="card appear" style={{ gap: 8, marginLeft: 50 }} aria-label="취소할 부탁 확인">
        <p style={{ margin: 0 }}>그대로 둘게요.</p>
      </section>
    );
  }

  const showChild = !!multiChild || new Set(rows.map((r) => r.child_id).filter(Boolean)).size > 1;
  const hasCare = moreKind === "medication" || moreKind === "pickup" || rows.some(isCare);
  const moreHref = hasCare ? "/parent/all/care-history" : "/parent/requests";
  const moreLabel = hasCare ? "하원·투약 기록" : "요청 탭";
  const remainingTotal = pendingRows.length + moreCount;

  return (
    <section className="card appear" style={{ gap: 10, marginLeft: 50 }} aria-label="취소할 부탁 확인">
      <h3>{rows.length > 1 ? "어느 부탁을 취소할까요?" : "이 부탁을 취소할까요?"}</h3>
      {notice && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <p className="small" style={{ margin: 0 }}>{notice}</p>
          {irreversibleTarget && (
            <button
              type="button"
              className="btn ghost"
              style={{ alignSelf: "flex-start" }}
              onClick={() => onTellTeacher(canLinkPrev(irreversibleTarget) ? irreversibleTarget.id : undefined, text)}
            >
              선생님께 전하기
            </button>
          )}
        </div>
      )}
      {!kept && <p className="small" style={{ margin: 0 }}>아래 단추를 눌러야 취소돼요. 선생님께 취소했다고 알려요.</p>}
      {rows.length === 0 && (
        <p className="small" style={{ margin: 0 }}>
          {reqs.isPending ? "요청을 불러오고 있어요." : "요청 정보를 찾지 못했어요. 요청 탭에서 확인해 주세요."}
        </p>
      )}
      {rows.map((r) => {
        const s = state[r.id];
        const when = r.care_date ? dayFull(r.care_date) : r.consult_start ? md(r.consult_start.slice(0, 10)) : null;
        const title = shortTitle(r.title) ?? `${TYPE_LABEL[r.type] ?? r.type} 요청`;
        const done = isRowDone(r);
        const blocked = isRowBlocked(r);
        const busy = cancelMut.isPending && cancelMut.variables === r.id;
        return (
          <div key={r.id} className="src" style={{ gap: 8 }}>
            <b>{showChild && r.child_name ? `${r.child_name} · ` : ""}{TYPE_LABEL[r.type] ?? r.type}{when ? ` · ${when}` : ""}</b>
            <span>{title}</span>
            {done ? (
              <p className="small" role="status" style={{ margin: 0 }}>취소했다고 선생님께 알렸어요.</p>
            ) : blocked ? (
              <>
                <p className="small" role="alert" style={{ margin: 0 }}>{blockedLine(r)}</p>
                <button
                  type="button"
                  className="btn ghost"
                  onClick={() => onTellTeacher(canLinkPrev(r) ? r.id : undefined, text)}
                >
                  선생님께 전하기
                </button>
              </>
            ) : kept ? (
              <p className="small" role="status" style={{ margin: 0 }}>이 부탁은 그대로 둘게요.</p>
            ) : (
              <>
                {s === "error" && <p className="err" role="alert" style={{ margin: 0 }}>취소하지 못했어요. 다시 눌러 주세요.</p>}
                {r.type === "consultation" ? (
                  <a className="btn ghost" href={`/parent/consultations/${r.id}/room`}>상담 취소하러 가기</a>
                ) : (
                  <button
                    type="button"
                    className="btn danger"
                    disabled={cancelMut.isPending}
                    onClick={() => cancelMut.mutate(r.id)}
                  >
                    {busy ? "취소하는 중" : "취소하기"}
                  </button>
                )}
              </>
            )}
          </div>
        );
      })}
      {doneRows.length > 0 && remainingTotal > 0 && (
        <p className="small" role="status" style={{ margin: 0 }}>
          {kept
            ? `나머지 부탁 ${remainingTotal}건은 그대로 진행돼요.`
            : `아직 남아 있는 부탁 ${remainingTotal}건은 그대로 진행돼요.`}
        </p>
      )}
      {moreCount > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <p className="small" style={{ margin: 0 }}>
            이 밖에도 취소할 수 있는 부탁이 {moreCount}건 더 있어요. 모두 확인하려면 {moreLabel}에서 확인해 주세요.
          </p>
          <a className="btn ghost" href={moreHref}>{moreLabel} 보기</a>
        </div>
      )}
      {otherChildrenNotice && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <p className="small" style={{ margin: 0 }}>{otherChildrenNotice}</p>
          {moreCount === 0 && <a className="btn ghost" href={moreHref}>{moreLabel} 보기</a>}
        </div>
      )}
      {!kept && pendingRows.length > 0 && (
        <button type="button" className="btn ghost" disabled={cancelMut.isPending} onClick={() => setKept(true)}>
          그대로 둘게요
        </button>
      )}
    </section>
  );
}
