import type { ReactNode } from "react";
import { SymbolMark } from "./Brand";

/**
 * AI 협업 표시 (디자인 시스템 기초규칙 7.18, 12/04 확정). 선생님 화면 전용 — 마크는 '온' 심볼.
 * 서버가 실제로 준 값만 말한다. 가짜 단계·타이머·차례로 켜지는 연출은 쓰지 않는다.
 */

/** ① AI가 한 일 (1A): '온' + AI 이름 → 넘긴 대상 + 한 문장. AI마다 색을 나누지 않는다 */
type Motion = "curious" | "scan" | "scan2" | "blink" | "blink2";
/** '온'은 눈을 움직이며 AI가 일한 자리를 알려 준다(12/04 성주: 눈 돌아가는 '온' 활용). 기본은 둘러보기(curious) */
export function AiLine({ who, to, children, className = "", motion = "curious" }: { who: string; to?: string; children: ReactNode; className?: string; motion?: Motion }) {
  return (
    <div className={`flex items-start gap-2 ${className}`}>
      <SymbolMark motion={motion} className="mt-0.5 size-[26px] shrink-0" />
      <div className="min-w-0">
        <p className="text-footnote font-bold text-ink">
          {who}
          {to && <span className="font-semibold text-ink2"> → {to}</span>}
        </p>
        <p className="text-callout text-ink text-pretty">{children}</p>
      </div>
    </div>
  );
}

export type AiState = "queued" | "running" | "succeeded" | "failed";
/** 서버 상태마다 '온' 눈 동작 하나: 대기 = 눈 감고 숨쉬기, 작성 중 = 둘러보기, 완료 = 깜빡임, 실패 = 멈춤 */
const MOTION = { queued: undefined, running: "scan2", succeeded: "blink", failed: undefined } as const;

/** ② AI가 일하는 중 (2A): '온' 하나 + 한 문장, 한 번에 한 줄. 대기 때는 눈을 숨긴다(12/04 성주) */
export function AiStatus({ state, children, action }: { state: AiState; children: ReactNode; action?: ReactNode }) {
  return (
    <div role="status" aria-live="polite" className="flex items-center gap-2.5">
      <SymbolMark motion={MOTION[state]} className={`size-7 shrink-0 ${state === "queued" ? "[&_.eye]:hidden" : ""}`} />
      <p className="min-w-0 flex-1 text-callout text-ink text-pretty">
        {children}
        {action && <> {action}</>}
      </p>
    </div>
  );
}

/** ③ 줄 끝: 근거 칩(버터 sun-tint, 12/04 성주) + 그 줄을 쓴 AI는 칩 대신 작은 '온' + 이름. AI가 쓰지 않은 줄은 근거 칩만 */
export function SourceChips({ source, ai }: { source?: string; ai?: string }) {
  if (!source && !ai) return null;
  return (
    <span className="flex shrink-0 flex-wrap items-center justify-end gap-1.5">
      {source && <EvidenceChip>{source}</EvidenceChip>}
      {ai && <AiName>{ai}</AiName>}
    </span>
  );
}

/** 근거 칩: 무엇을 바탕으로 했는지(사진 2장·선생님 메모·관찰 기록·식단표…) */
export function EvidenceChip({ children }: { children: ReactNode }) {
  return <span className="rounded-sm bg-sun-tint px-1.5 py-0.5 text-caption font-semibold text-ink">{children}</span>;
}

/** 작은 '온' + AI 이름(칩 대신) */
export function AiName({ children, motion = "curious" }: { children: ReactNode; motion?: Motion }) {
  return (
    <span className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap text-caption font-bold text-ink2">
      <SymbolMark motion={motion} className="size-4 shrink-0" />
      {children}
    </span>
  );
}
