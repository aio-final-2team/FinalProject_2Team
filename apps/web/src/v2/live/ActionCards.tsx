import { useRef } from "react";
import { ApiError } from "@/api/client";
import { useRunAction, type ActionCard, type ActionField } from "@/api/staff";

/**
 * 말로 시킨 일의 확인 카드. 서버는 아직 아무것도 바꾸지 않았고, [네]를 누르면 이 사람 권한으로 기존 API를 부른다.
 * 한 번 누른 카드는 다시 못 누른다. 결과는 대화 기록에 같이 남는다(서버도 같은 카드를 두 번 받으면 한 번만 바꾼다).
 * [고치기]는 현재 제안을 접고 기존 요청을 입력창에 다시 채운다. 실행하지 않는다.
 */
export type ActionResult = { state: "running" | "done" | "stopped" | "dropped"; text: string };

const DONE: Record<ActionCard["kind"], string> = { event_move: "바꿨어요", event_add: "넣었어요", event_closed: "바꿨어요", record_add: "남겼어요", busy_add: "넣었어요" };
type Current = { title: string; date: string; end_date: string | null; closed: boolean };
const md = (iso: string) => `${Number(iso.slice(5, 7))}월 ${Number(iso.slice(8, 10))}일`;
const currentLine = (now: Current | null) => now
  ? `지금은 ${now.title} ${md(now.date)}${now.end_date ? ` ~ ${md(now.end_date)}` : ""}${now.closed ? " · 쉬는 날" : ""}이에요.`
  : "지금은 원 일정에 없어요.";

const why = (error: unknown, card: ActionCard): string => {
  if (!(error instanceof ApiError)) return "연결이 끊겨 결과를 확인하지 못했어요. 화면에서 바뀌었는지 확인해 주세요.";
  if (error.code === "EVENT_CHANGED") return `그사이 바뀌었어요. ${currentLine((error.details as { current?: Current | null } | undefined)?.current ?? null)}`;
  if (error.status === 404 && card.steps[0]?.method === "DELETE") return "이미 빠졌어요.";
  return error.message;
};

function Line({ name, fields, other }: { name: string; fields: ActionField[]; other: ActionField[] | null }) {
  return (
    <div className="row" style={{ gap: 8, alignItems: "flex-start", fontSize: 14, lineHeight: 1.5 }}>
      <span style={{ flex: "none", width: 20, color: "var(--ink2)" }}>{name}</span>
      <div className="f1" style={{ minWidth: 0 }}>
        {fields.map((f) => {
          const changed = !!other && other.find((o) => o.key === f.key)?.value !== f.value;
          return <p key={f.key} style={{ whiteSpace: "pre-line", overflowWrap: "anywhere" }}><span style={{ color: "var(--ink2)" }}>{f.label} </span>{changed ? <b style={{ fontWeight: 700 }}>{f.text}</b> : f.text}</p>;
        })}
      </div>
    </div>
  );
}

function One({ card, result, onResult, onOther }: { card: ActionCard; result?: ActionResult; onResult: (r: ActionResult) => void; onOther: () => void }) {
  const run = useRunAction();
  const pressed = useRef(false); /* 화면이 다시 그려지기 전에 연달아 누르는 것도 막는다 */
  const go = async () => {
    if (pressed.current || result) return;
    pressed.current = true;
    onResult({ state: "running", text: "하고 있어요" });
    try {
      await run.mutateAsync(card);
      onResult({ state: "done", text: DONE[card.kind] });
    } catch (error) {
      onResult({ state: "stopped", text: why(error, card) });
    }
  };
  const drop = () => { if (!pressed.current) onResult({ state: "dropped", text: "그만뒀어요" }); };
  const edit = () => { if (pressed.current || result) return; onResult({ state: "dropped", text: "요청을 고치기로 했어요" }); onOther(); };
  return (
    <section className="card in" aria-label={card.title} style={{ width: "100%", gap: 8, padding: "14px 16px" }}>
      <h3 style={{ fontFamily: "var(--disp)", fontSize: 17, fontWeight: 700 }}>{card.title}</h3>
      {card.before && <Line name="전" fields={card.before} other={null} />}
      <Line name={card.before ? "후" : ""} fields={card.after} other={card.before} />
      {card.note && <p className="fn">{card.note}</p>}
      {result ? (
        <p role={result.state === "stopped" ? "alert" : "status"} style={{ fontSize: 14, fontWeight: 700, color: result.state === "stopped" ? "#B3261E" : result.state === "done" ? "var(--ok)" : "var(--ink2)" }}>{result.text}</p>
      ) : (
        <div className="row" style={{ gap: 6 }}>
          <button type="button" className="btn pri sm" style={{ flex: 1.6 }} onClick={go}>네</button>
          <button type="button" className="btn gray sm f1" onClick={drop}>아니요</button>
          <button type="button" className="btn sm" style={{ flex: 0.7, background: "transparent", color: "var(--ink2)", fontSize: 12, padding: "0 4px" }} onClick={edit}>고치기</button>
        </div>
      )}
    </section>
  );
}

export function ActionCards({ cards, results, onResult, onOther }: { cards: ActionCard[]; results?: Record<number, ActionResult>; onResult: (index: number, r: ActionResult) => void; onOther: () => void }) {
  return <>{cards.map((card, i) => <One key={i} card={card} result={results?.[i]} onResult={(r) => onResult(i, r)} onOther={onOther} />)}</>;
}
