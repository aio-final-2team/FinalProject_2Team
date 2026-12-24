import { AGENT } from "@/domain/agentNames";
import { Link, useParams } from "react-router";
import { TYPE_LABEL, useAiAnswered, useRequest } from "@/api/requests";
import { Back } from "./Icons";
import { EvidenceChips } from "./media";
import { AiNote, OnState, Who } from "./OnState";

/* 12/22: 왜 바로 안내했는지. 서버 고정 안내 문장(core/constants.py OUT_OF_SCOPE_MESSAGES)으로 종류를 알아본다 */
const WHY: [string, string][] = [
  ["원비 결제", "원비 결제 문의는 유치온에서 처리하지 않아서 "],
  ["개인정보", "다른 가정의 개인정보를 묻는 글이라 "],
  ["다른 가정의 요청", "다른 가정의 일을 묻는 글이라 "],
  ["담임 선생님과", "담임이 아닌 선생님께 상담을 신청한 글이라 "],
  ["위험하거나 해로운", "아이 돌봄과 관계없는 요청이라 "],
];
const why = (body: string) => WHY.find(([k]) => body.includes(k))?.[1] ?? "선생님이 처리할 수 없는 문의라 ";

/**
 * AI가 바로 안내한 문의(v2, 읽기만). 12/22 성주: 받은함에서 AI가 직접 답한 것도 보여야 한다.
 * 승인 없이 나가는 건 권한 밖 문의의 고정 안내뿐(서버 OUT_OF_SCOPE_MESSAGES). 원 자료 답은 모두 초안이다.
 * 받은함 상세(ThreadV2)와 같은 말풍선·온 줄. 카드가 없어 선생님이 할 일은 없다. API GET /requests/{id}
 */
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
          <p className="sub num">권한 밖 문의{d ? ` · ${hm(d.request.created_at)}` : ""}</p>
        </div>
      </header>
      <main className="main" style={{ gap: 10 }}>
        {q.isError && <OnState mood="error" title="글을 불러오지 못했어요" sub="잠시 뒤 다시 열어 주세요." />}
        {d && (
          <>
            {d.messages.map((m) => {
              const parent = m.sender_role === "parent";
              const agent = m.sender_type === "agent";
              return (
                <div key={m.id} style={{ display: "contents" }}>
                  {agent && <AiNote who={AGENT.reply}>
                    <p className="ask">담임 선생님이 답할 일은 없어요</p>
                    <span className="l2 hint">{why(m.body)}선생님 확인 없이 바로 안내했어요.</span>
                    <span className="l2 src">AI가 바로 보내는 건 이런 권한 밖 문의뿐이에요. 나머지 답장은 모두 선생님이 확인한 뒤에 가요.</span>
                  </AiNote>}
                  <Who side={parent ? "p" : agent ? "a" : "t"} child={child ?? undefined} />
                  <div className={`bub ${parent ? "in" : agent ? "auto" : "me"}`} style={{ whiteSpace: "pre-wrap" }}>{m.body}</div>
                  <p className="meta num" style={{ marginTop: -4, alignSelf: parent ? "flex-start" : "flex-end" }}>{hm(m.created_at)}</p>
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
