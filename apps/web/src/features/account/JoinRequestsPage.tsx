import { ApiError } from "@/api/client";
import { useState } from "react";
import { useDecideJoinRequest, useJoinRequests, RELATION_LABEL, type JoinRequest } from "@/api/account";
import { useSession } from "@/app/session";
import { SubButton, PrimaryButton } from "@/components/Dock";
import { QueryState } from "@/components/QueryState";
import { ScreenTop } from "@/components/ScreenTop";
import { Sheet } from "@/components/Sheet";
import { useToast } from "@/components/Toast";
import { fmtDateTime } from "@/domain/datetime";
import { errMsg } from "./ui";

/** 보호자 연결 요청. 담임(없으면 원장)이 아이 보호자가 맞는지 보고 연결해요 */
export function JoinRequestsPage() {
  const { role } = useSession();
  const q = useJoinRequests();
  const decide = useDecideJoinRequest();
  const toast = useToast();
  const [pick, setPick] = useState<{ r: JoinRequest; approve: boolean } | null>(null);
  const items = q.data ?? [];
  /* 서버는 아직 확인하지 않은 요청만 준다. 처리하면 목록에서 사라진다 */
  const waiting = items.filter((r) => r.status === "pending");

  const confirm = () => {
    if (!pick || decide.isPending) return;
    const { r, approve } = pick;
    decide.mutate(
      { id: r.id, approve },
      {
        onSuccess: () => {
          toast({ kind: "ok", title: approve ? "보호자로 연결했어요" : "연결을 거절했어요", sub: `${r.child_name} · ${r.display_name}` });
          setPick(null);
        },
        onError: (e) => {
          if (e instanceof ApiError && e.status === 409) setPick(null);
          toast({ kind: "error", title: "처리하지 못했어요", sub: errMsg(e) });
        },
      },
    );
  };

  return (
    <div className="mx-auto max-w-[680px] px-4 pb-10">
      <ScreenTop back={{ to: role === "director" ? "/director/overview" : "/teacher/home", label: "홈" }} title="보호자 연결 요청" sub="아이 보호자가 맞는지 확인하고 연결해요." />
      <QueryState queries={[q]} skeleton={2} errorTitle="연결 요청을 불러오지 못했어요">
        <section aria-label="확인할 요청" className="mt-4 grid gap-2">
          {waiting.length === 0 && <p className="rounded-lg bg-card px-4 py-8 text-center text-footnote text-ink2 shadow-card">확인할 요청이 없어요.</p>}
          {waiting.map((r) => (
            <article key={r.id} className="rounded-lg bg-card p-4 shadow-card">
              <p className="text-headline">
                <b>{r.display_name}</b>
                <span className="font-normal text-ink2"> · {RELATION_LABEL[r.relation]}</span>
              </p>
              <p className="mt-0.5 text-footnote text-ink2">{r.child_name} 보호자로 요청했어요 · {fmtDateTime(r.created_at)}</p>
              <div className="mt-3 grid grid-cols-2 gap-2">
                <SubButton tone="gray" onClick={() => setPick({ r, approve: false })}>
                  거절
                </SubButton>
                <SubButton tone="tint" onClick={() => setPick({ r, approve: true })}>
                  연결
                </SubButton>
              </div>
            </article>
          ))}
        </section>
      </QueryState>
      <Sheet open={!!pick} onClose={() => setPick(null)} title={pick?.approve ? "보호자로 연결할까요?" : "연결을 거절할까요?"}>
        {pick && (
          <>
            <p className="text-callout leading-relaxed">
              {pick.approve
                ? `${pick.r.display_name}님을 ${pick.r.child_name} ${RELATION_LABEL[pick.r.relation]}로 연결해요. 연결하면 알림장과 사진을 볼 수 있어요.`
                : `${pick.r.display_name}님의 요청을 거절해요. 보호자는 다시 초대를 받아야 해요.`}
            </p>
            <div className="grid grid-cols-[1fr_2fr] gap-2">
              <SubButton tone="gray" className="h-[52px]" onClick={() => setPick(null)}>
                닫기
              </SubButton>
              <PrimaryButton onClick={confirm} loading={decide.isPending}>
                {pick.approve ? "연결하기" : "거절하기"}
              </PrimaryButton>
            </div>
          </>
        )}
      </Sheet>
    </div>
  );
}
