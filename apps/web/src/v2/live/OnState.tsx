import { useEffect, useRef, type ReactNode } from "react";
import { Link } from "react-router";
import { SymbolMark } from "@/components/Brand";
import { Chev } from "./Icons";

/**
 * 선생님 화면 상태 표시(12/22 성주: 상태는 우리 캐릭터 '온'으로). 기초규칙 6.3 · 12/04 결정.
 * 빈 화면 = 깜빡임, AI 작업 중·불러오는 중 = 눈동자 훑기, 끝남 = 둘러보기, 불러오지 못함 = 눈 감기.
 * 그림만으로 판단하지 않게 같은 상황을 글로도 말한다. 업무 카드 안 짧은 줄에는 쓰지 않는다.
 */
export type OnMood = "empty" | "working" | "done" | "error";
const MOTION = { empty: "blink", working: "scan", done: "curious", error: "closed" } as const;

export function OnState({ mood = "empty", title, sub, children, status }: { mood?: OnMood; title: string; sub?: string; children?: ReactNode; status?: boolean }) {
  return (
    <section className="card" role={status ? "status" : undefined} style={{ alignItems: "center", textAlign: "center", padding: "28px 20px", gap: 8 }}>
      <SymbolMark motion={MOTION[mood]} className="size-[52px]" />
      <p className="hl" style={{ marginTop: 4 }}>{title}</p>
      {sub && <p className="fn">{sub}</p>}
      {children}
    </section>
  );
}

/** 불러오지 못한 화면은 어디서나 같은 모습: 눈 감은 온 + 한 문장 + 다시 불러오기(12/24 두 화면 통일) */
export function LoadFail({ title, onRetry }: { title: string; onRetry: () => void }) {
  return <OnState mood="error" title={title}><button type="button" className="btn line" style={{ marginTop: 4 }} onClick={onRetry}>다시 불러오기</button></OnState>;
}

/** 화면 일부만 못 불러왔을 때: 한 줄 + 다시 불러오기(12/25) */
export function LoadFailLine({ text, onRetry }: { text: string; onRetry: () => void }) {
  return <div className="failrow" role="alert"><p className="fn f1">{text}</p><button type="button" onClick={onRetry}>다시 불러오기</button></div>;
}

/** 저장·보내기가 안 됐을 때: 누른 단추 바로 아래 빨간 한 줄(12/25). 창이 길어 아래가 가려져 있으면 보이는 곳까지 올린다 */
export function Fail({ children }: { children: ReactNode }) {
  const at = useRef<HTMLParagraphElement>(null);
  useEffect(() => { at.current?.scrollIntoView?.({ block: "nearest" }); }, []);
  return <p ref={at} role="alert" className="fail">{children}</p>;
}

/** 대화 속 AI 말(12/22 성주 B안 · AI도 대화 참여자). 왼쪽 온 얼굴 + "OO AI · 선생님께" + 말풍선 안에 한 일·근거·확인할 것·할 일(고르기 포함) */
export function AiNote({ who, children }: { who: string; warn?: boolean; children: ReactNode }) {
  return (
    <div className="aimsg">
      <img className="aiav" src="/v2/on.svg" alt="" />
      <div className="bx">
        <p className="nm">{who} · 선생님께</p>
        <div className="tx">{children}</div>
      </div>
    </div>
  );
}

/** 대화에서 말한 사람이 바뀔 때 붙는 이름표(12/22). p = 보호자(왼쪽, 아이 첫 글자), t = 선생님(오른쪽 '나'), a = AI(오른쪽 온) */
export function Who({ side, child }: { side: "p" | "t" | "a"; child?: string }) {
  if (side === "p") return <p className="who"><span className="av">{(child || "보")[0]}</span>{child ? `${child} 보호자` : "보호자"}</p>;
  if (side === "a") return <p className="who r"><img src="/v2/on.svg" alt="" />AI가 보호자에게 보냄</p>;
  return <p className="who r" style={{ color: "var(--blue-ink)" }}>나 · 선생님</p>;
}

/** 온 한 줄: AI가 한 일·하는 일을 한 문장으로(12/18 온 줄 규칙). to가 있으면 그 화면으로 */
export function OnLine({ motion = "blink", to, children }: { motion?: "blink" | "scan" | "curious"; to?: string; children: ReactNode }) {
  const body = <><SymbolMark motion={motion} className="size-[26px]" /><span className="f1">{children}</span>{to && <Chev />}</>;
  return to
    ? <Link to={to} className="ai cs-press cs-in" style={{ alignItems: "center" }}>{body}</Link>
    : <div className="ai cs-in" role="status" style={{ alignItems: "center" }}>{body}</div>;
}

