import { LoadFail, Fail } from "./OnState";
import { useToast } from "@/components/Toast";
import { dayWord } from "./when";
import { useState } from "react";
import { RELATION_LABEL, useDecideJoinRequest, useJoinRequests } from "@/api/account";
import { kstHm } from "@/api/staff";
import { Head } from "./MoreParts";

/* ── 초대 · 가입 승인 = 보호자 연결 요청 (기존 JoinRequestsPage). GET /join-requests, approve·reject ── */
export function JoinV2() {
  const q = useJoinRequests();
  const decide = useDecideJoinRequest();
  const toast = useToast();
  const [fail, setFail] = useState({ at: "", text: "" }); /* 어느 단추에서 안 됐는지 */
  const no = (at: string, text: string) => () => setFail({ at, text: `${text} 다시 눌러 주세요.` });
  const ok = (title: string) => () => { setFail({ at: "", text: "" }); toast({ kind: "ok", title }); };
  const list = (q.data ?? []).filter((r) => r.status === "pending");
  return (
    <>
      <Head title="보호자 연결 요청" sub="아이 보호자가 맞는지 확인하고 연결해요." />
      <main className="main">
        {q.isError && <LoadFail title="요청을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {q.isSuccess && !list.length && <p className="cap">확인할 요청이 없어요.</p>}
        {list.map((r) => (
          <section key={r.id} className="card">
            <div className="row" style={{ gap: 12 }}><span className="av">{r.child_name[0]}</span><div className="f1"><p className="hl">{r.child_name} {RELATION_LABEL[r.relation]} · {r.display_name}</p><p className="fn num">{r.child_name} 보호자로 요청했어요 · {dayWord(r.created_at)} {kstHm(r.created_at)}</p></div></div>
            <div className="row" style={{ gap: 8 }}>
              <button type="button" className="btn gray f1" disabled={decide.isPending} onClick={() => decide.mutate({ id: r.id, approve: false }, { onSuccess: ok("연결을 거절했어요"), onError: no(r.id, "처리하지 못했어요.") })}>거절</button>
              <button type="button" className="btn pri f1" disabled={decide.isPending} onClick={() => decide.mutate({ id: r.id, approve: true }, { onSuccess: ok("보호자로 연결했어요"), onError: no(r.id, "처리하지 못했어요.") })}>연결하기</button>
            </div>
            {fail.at === r.id && <Fail>{fail.text}</Fail>}
          </section>
        ))}
      </main>
    </>
  );
}
