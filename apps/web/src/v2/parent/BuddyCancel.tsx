/* 학부모 v2 · 말로 취소를 요청했을 때 띄우는 확인 카드.
   - AI가 cancel 의도를 읽어도 자동으로 취소하거나 덧붙이지 않는다.
   - 보호자가 단추를 직접 눌러야 기존 서버 길(POST /api/v1/requests/{id}/cancel)을 호출한다.
   - 이미 끝난(투약·하원 완료) 부탁은 되돌릴 수 없다고 알리고 선생님께 전할 카드로 이어 준다. */
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { TYPE_LABEL, useMyRequests, type RequestSummary } from "@/api/requests";
import { dayFull, type CancelKind } from "./BuddyFound";
import { md } from "./data";

export type CancelGroups = {
  cancelable: RequestSummary[];
  irreversible: RequestSummary[];
  openOther: RequestSummary[];
  alreadyCancelled: RequestSummary[];
};

const isCancelled = (r: RequestSummary) => r.status === "rejected" && r.resolution === "cancelled";
const isCare = (r: RequestSummary) => r.type === "medication" || r.type === "pickup";
const shortTitle = (t?: string | null) => (t && t.length >= 40 ? `${t.trimEnd()}…` : t ?? null);

export function classifyCancelTargets(
  items: RequestSummary[],
  opts: { childId?: string; multiChild: boolean; kind: CancelKind; justSentId?: string; now?: number },
): CancelGroups {
  const now = opts.now ?? Date.now();
  const mine = items.filter((r) =>
    opts.childId ? (opts.multiChild ? r.child_id === opts.childId : !r.child_id || r.child_id === opts.childId) : true,
  );
  const matching = opts.kind === "any" ? mine : mine.filter((r) => r.type === opts.kind);
  const order = (a: RequestSummary, b: RequestSummary) =>
    (a.id === opts.justSentId ? 0 : 1) - (b.id === opts.justSentId ? 0 : 1) ||
    b.updated_at.localeCompare(a.updated_at);

  const cancelable: RequestSummary[] = [];
  const irreversible: RequestSummary[] = [];
  const openOther: RequestSummary[] = [];
  const alreadyCancelled: RequestSummary[] = [];

  for (const r of matching) {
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

  return {
    cancelable: cancelable.sort(order).slice(0, 5),
    irreversible: irreversible.sort(order),
    openOther: openOther.sort(order),
    alreadyCancelled: alreadyCancelled.sort(order),
  };
}

export function irreversibleLine(r: RequestSummary) {
  if (r.type === "medication") return "이미 투약을 마쳐서 취소할 수 없어요. 선생님께 바로 전해 드릴까요?";
  if (r.type === "pickup") return "이미 하원 인계를 마쳐서 취소할 수 없어요. 선생님께 바로 전해 드릴까요?";
  return "이미 시작했거나 끝난 상담이라 취소할 수 없어요. 선생님께 바로 전해 드릴까요?";
}

type ItemState = "done" | "conflict" | "error";

export function CancelCard({
  ids,
  text,
  notice,
  onTellTeacher,
}: {
  ids: string[];
  text: string;
  notice?: string;
  onTellTeacher: (prevId: string, body: string) => void;
}) {
  const qc = useQueryClient();
  const reqs = useMyRequests();
  const [kept, setKept] = useState(false);
  const [state, setState] = useState<Record<string, ItemState>>({});
  const cancelMut = useMutation({
    mutationFn: (id: string) => api(`/api/v1/requests/${id}/cancel`, { method: "POST" }),
    onSuccess: (_, id) => {
      setState((prev) => ({ ...prev, [id]: "done" }));
      void qc.invalidateQueries({ queryKey: ["request", id] });
      void qc.invalidateQueries({ queryKey: ["my-requests"] });
    },
    onError: (e, id) => {
      const conflict = e instanceof ApiError && e.status === 409;
      setState((prev) => ({ ...prev, [id]: conflict ? "conflict" : "error" }));
    },
  });

  if (kept) {
    return (
      <section className="card appear" style={{ gap: 8, marginLeft: 50 }} aria-label="취소할 부탁 확인">
        <p style={{ margin: 0 }}>그대로 둘게요.</p>
      </section>
    );
  }

  const all = reqs.data?.items ?? [];
  const rows = ids.map((id) => all.find((r) => r.id === id)).filter((r): r is RequestSummary => !!r);
  const pendingRows = rows.filter((r) => !state[r.id] && !isCancelled(r) && r.status !== "completed");

  return (
    <section className="card appear" style={{ gap: 10, marginLeft: 50 }} aria-label="취소할 부탁 확인">
      <h3>{rows.length > 1 ? "어느 부탁을 취소할까요?" : "이 부탁을 취소할까요?"}</h3>
      {notice && <p className="small" style={{ margin: 0 }}>{notice}</p>}
      <p className="small" style={{ margin: 0 }}>아래 단추를 눌러야 취소돼요. 선생님께 취소했다고 알려요.</p>
      {rows.length === 0 && (
        <p className="small" style={{ margin: 0 }}>
          {reqs.isPending ? "요청을 불러오고 있어요." : "요청 정보를 찾지 못했어요. 요청 탭에서 확인해 주세요."}
        </p>
      )}
      {rows.map((r) => {
        const s = state[r.id];
        const when = r.care_date ? dayFull(r.care_date) : r.consult_start ? md(r.consult_start.slice(0, 10)) : null;
        const title = shortTitle(r.title) ?? `${TYPE_LABEL[r.type] ?? r.type} 요청`;
        const done = s === "done" || isCancelled(r);
        const blocked = s === "conflict" || (!done && r.status === "completed");
        const busy = cancelMut.isPending && cancelMut.variables === r.id;
        return (
          <div key={r.id} className="src" style={{ gap: 8 }}>
            <b>{TYPE_LABEL[r.type] ?? r.type}{when ? ` · ${when}` : ""}</b>
            <span>{title}</span>
            {done ? (
              <p className="small" role="status" style={{ margin: 0 }}>취소했다고 선생님께 알렸어요.</p>
            ) : blocked ? (
              <>
                <p className="small" role="alert" style={{ margin: 0 }}>선생님이 이미 처리해서 취소할 수 없어요.</p>
                <button type="button" className="btn ghost" onClick={() => onTellTeacher(r.id, text)}>선생님께 전하기</button>
              </>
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
      {pendingRows.length > 0 && (
        <button type="button" className="btn ghost" disabled={cancelMut.isPending} onClick={() => setKept(true)}>
          그대로 둘게요
        </button>
      )}
    </section>
  );
}
