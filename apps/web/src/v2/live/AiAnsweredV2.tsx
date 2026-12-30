import { Link, useParams } from "react-router";
import { TYPE_LABEL, useAiAnswered, useRequest } from "@/api/requests";
import { Back } from "./Icons";
import { EvidenceChips } from "./media";
import { OnSay, Who, LoadFail } from "./OnState";

const WHY = new Map([
  ["payment", "원비 결제 문의는 유치온에서 처리하지 않아서"],
  ["others_privacy", "다른 가정의 개인정보를 묻는 글이라"],
  ["other_family", "다른 가정의 일을 묻는 글이라"],
  ["other_teacher", "담임이 아닌 선생님께 상담을 신청한 글이라"],
  ["harmful_request", "아이 돌봄과 관계없는 요청이라"],
]);

function notice(kind?: string) {
  if (kind === "fee") return "비용에 관한 문의라 원장님 확인을 안내했어요.";
  const why = kind && WHY.get(kind);
  return why ? `${why} 선생님 확인 없이 바로 안내했어요. 담임 선생님이 답할 일은 없어요.` : "AI가 바로 안내한 글이에요.";
}

const hm = (iso?: string) => {
  const t = iso ? Date.parse(iso) : NaN;
  return Number.isNaN(t) ? "" : new Date(t + 9 * 3600_000).toISOString().slice(11, 16);
};

export default function AiAnsweredV2() {
  const { requestId } = useParams();
  const item = useAiAnswered(true).data?.find((r) => r.id === requestId);
  const q = useRequest(requestId);
  const d = q.data;
  const child = item?.child_name ?? null;
  const kind = TYPE_LABEL[d?.request.type ?? item?.type ?? ""] ?? "문의";
  return (
    <>
      <header className="hd sm">
        <div className="f1">
          <Link to="/teacher/inbox" className="back"><Back />받은함</Link>
          <h1>{child && <>{child}<span className="dot">·</span></>}{kind}</h1>
          <p className="sub num">{item ? "권한 밖 문의" : "보호자가 보낸 글"}{d ? ` · ${hm(d.request.created_at)}` : ""}</p>
        </div>
      </header>
      <main className="main" style={{ gap: 10 }}>
        {q.isError && <LoadFail title="글을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {d && (
          <>
            {d.messages.map((m) => {
              const parent = m.sender_role === "parent";
              const agent = m.sender_type === "agent";
              return (
                <div key={m.id} style={{ display: "contents" }}>
                  <Who side={parent ? "p" : agent ? "a" : "t"} child={child ?? undefined} sender={m.sender_label} role={m.sender_role} />
                  <div className={`bub ${parent ? "in" : agent ? "auto" : "me"}`} style={{ whiteSpace: "pre-wrap" }}>{m.body}</div>
                  <p className="meta num" style={{ marginTop: -4, alignSelf: parent ? "flex-start" : "flex-end" }}>{hm(m.created_at)}</p>
                  {agent && (item || m.scope_notice_kind) && <OnSay say={notice(m.scope_notice_kind)} />}
                </div>
              );
            })}
            {!!d.sources?.length && <EvidenceChips items={d.sources} />}
          </>
        )}
      </main>
    </>
  );
}
