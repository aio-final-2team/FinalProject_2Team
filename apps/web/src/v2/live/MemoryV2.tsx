import { inUse, isHoursRule, splitMemories, whyIdle } from "@/domain/memoryUse";
import { LoadFail, Fail } from "./OnState";
import { useToast } from "@/components/Toast";
import { mdText } from "./when";
import { useState } from "react";
import { Link } from "react-router";
import { isDeletable, KIND_LABEL, REASON_LABEL, statusOf, useDeleteMemory, useMemories, useSavedAnswerStatus, type Memory } from "@/api/memory";
import { RuleSwitch, Switch } from "./Switch";
import { AiLine } from "./media";
import { Head } from "./MoreParts";

/* ── 내 AI 기억. GET /memories, 지우기 DELETE /memories/{id}. 12/29 성주: AI가 알아서 배우고 쓰는 것이라 선생님이 할 일은 없다.
   그래서 '지금 쓰는 기억'만 먼저 어디에 쓰는지와 함께 보이고, 아직 쓰지 않는 것은 접어 둔다. 틀린 것을 지우거나 끄는 곳 ── */
/* 서버의 title은 승인한 답만 질문이고 나머지는 묶음 이름("말투"·"선호")이라, 기억한 말은 content예요.
   보호자 이유 글이 없는 거절은 content가 코드 글이라 위의 이유 이름만 보여요 */
const memoryText = (i: Memory) => (i.kind === "saved_answer" ? i.title ?? i.content : i.structured.reason_generated === true ? "" : i.content);
const MEMORY_FIRST = 5;
function MemoryRows({ items, idle }: { items: Memory[]; idle?: boolean }) {
  const del = useDeleteMemory();
  const savedAnswer = useSavedAnswerStatus();
  const toast = useToast();
  const [all, setAll] = useState(false);
  const [fail, setFail] = useState({ at: "", text: "" }); /* 어느 단추에서 안 됐는지 */
  const no = (at: string, text: string) => () => setFail({ at, text: `${text} 다시 눌러 주세요.` });
  const ok = (title: string) => () => { setFail({ at: "", text: "" }); toast({ kind: "ok", title }); };
  return (
    <section className="card flush"><div className="list">
      {(all ? items : items.slice(0, MEMORY_FIRST)).map((i) => (
        <div key={String(i.id)} className="li" style={{ flexWrap: "wrap" }}>
          <div className="f1">
            {(idle || i.reason_code) && <p className="cap" style={{ fontWeight: 700 }}>{[idle && (KIND_LABEL[i.kind] ?? "기억"), i.reason_code && REASON_LABEL[i.reason_code]].filter(Boolean).join(": ")}</p>}
            {memoryText(i) && <p className="t" style={{ fontWeight: 500, fontSize: 15 }}>{memoryText(i)}</p>}
            {i.kind === "saved_answer" && i.title && <p className="cap" style={{ marginTop: 2, whiteSpace: "pre-line" }}>{i.content}</p>}
            <p className="m num">{mdText(i.created_at)}{idle && whyIdle(i) ? `, ${whyIdle(i)}` : ""}</p>
          </div>
          {i.kind === "saved_answer" && statusOf(i) !== "invalidated" && (
            <Switch on={inUse(i)} label={`${memoryText(i)} 답 쓰기`} disabled={savedAnswer.isPending} onChange={() => { const next = inUse(i) ? "off" : "active"; savedAnswer.mutate({ id: String(i.id), status: next }, { onSuccess: ok(next === "off" ? "껐어요" : "켰어요"), onError: no(String(i.id), "바꾸지 못했어요.") }); }} />
          )}
          {i.kind === "rule" && (inUse(i) || statusOf(i) === "off") && (
            isHoursRule(i) ? <Link to="/teacher/busy" className="btn gray sm">설정</Link> : <RuleSwitch m={i} label={`${memoryText(i)} 규칙 쓰기`} />
          )}
          {isDeletable(i) && <button type="button" className="btn gray sm" disabled={del.isPending} onClick={() => del.mutate(i.id as number, { onSuccess: ok("기억을 지웠어요"), onError: no(String(i.id), "지우지 못했어요.") })}>지우기</button>}
          {fail.at === String(i.id) && <Fail>{fail.text}</Fail>}
        </div>
      ))}
      {!all && items.length > MEMORY_FIRST && <button type="button" className="li" style={{ width: "100%", justifyContent: "center", color: "var(--blue-ink)", fontWeight: 700, fontSize: 14 }} onClick={() => setAll(true)}>{items.length - MEMORY_FIRST}개 더 보기</button>}
    </div></section>
  );
}
export function MemoryV2() {
  const q = useMemories();
  const [open, setOpen] = useState(false);
  const { used, idle } = splitMemories(q.data ?? []);
  return (
    <>
      <Head title="내 AI 기억" sub="아이 이름은 가려서 저장돼요" />
      <main className="main">
        {q.isError && <LoadFail title="기억을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {q.isSuccess && <AiLine>답장을 고치거나 거절하면 AI가 알아서 배워요. 따로 하실 일은 없고, 맞지 않는 기억만 끄거나 지워 주세요.</AiLine>}
        {q.isSuccess && !used.length && <p className="cap">지금 초안에 쓰는 기억이 아직 없어요</p>}
        {used.map((u) => (
          <section key={u.kind} aria-label={KIND_LABEL[u.kind]}>
            <div style={{ margin: "4px 2px 8px" }}>
              <h2 style={{ fontSize: 17, lineHeight: "22px" }}>{KIND_LABEL[u.kind]} <span className="num">{u.items.length}</span></h2>
              <p className="cap" style={{ marginTop: 2, fontSize: 13 }}>{u.line}</p>
            </div>
            <MemoryRows items={u.items} />
          </section>
        ))}
        {idle.length > 0 && (
          <section aria-label="아직 쓰지 않는 기억">
            <button type="button" className="btn gray" style={{ width: "100%" }} aria-expanded={open} onClick={() => setOpen((v) => !v)}>아직 쓰지 않는 기억 {idle.length}개 {open ? "접기" : "보기"}</button>
            {open && <>
              <p className="cap" style={{ margin: "10px 2px 8px", fontSize: 13 }}>초안에 바로 반영하지 않아요. 같은 이유의 거절이 쌓이면 규칙으로 만들지 받은함에서 여쭤봐요.</p>
              <MemoryRows items={idle} idle />
            </>}
          </section>
        )}
      </main>
    </>
  );
}
