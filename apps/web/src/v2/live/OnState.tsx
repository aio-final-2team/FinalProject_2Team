import type { ReactNode } from "react";
import { SymbolMark } from "@/components/Brand";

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
