import type { ReactNode } from "react";
import { SymbolMark } from "./Brand";

/**
 * AI 협업 표시 (디자인 시스템 기초규칙 7.18, 12/04 확정). 선생님 화면 전용 — 마크는 '온' 심볼.
 * 서버가 실제로 준 값만 말한다. 가짜 단계·타이머·차례로 켜지는 연출은 쓰지 않는다.
 */

/** ① AI가 한 일 (1A): '온' + AI 이름 → 넘긴 대상 + 한 문장. AI마다 색을 나누지 않는다 */
type Motion = "curious" | "scan" | "scan2" | "blink" | "blink2";
/**
 * '온'(네모 마크)이 말해 주는 한 줄(12/04 성주: 말풍선 없이, 기초규칙 7.18 1A). 눈을 움직이며 AI가 일한 자리를 알려 준다.
 * AI 이름 뒤에 '→ 선생님'은 붙이지 않는다(12/04 성주)
 */
export function OnSays({ children, label, motion = "curious", className = "", action }: { children: ReactNode; label?: ReactNode; motion?: Motion; tone?: "card" | "page"; className?: string; /** 문장 바로 뒤에 붙는 할 일(예: 확인할 얼굴 1 ›) */ action?: ReactNode }) {
  return (
    <div className={`flex items-start gap-2 ${className}`}>
      {/* 7.18 ①: '온' 22 + 이름 + 한 문장. 선생님 화면의 AI 줄은 모두 이 크기 하나(12/07 통일) */}
      <SymbolMark motion={motion} className="mt-px size-[22px] shrink-0" />
      <div className="min-w-0">
        {label && <p className="text-footnote font-bold leading-[22px] text-ink">{label}</p>}
        <p className="text-callout text-ink text-pretty">{children}{action && <> {action}</>}</p>
      </div>
    </div>
  );
}

/** ① AI가 한 일: '온' + AI 이름 + 한 문장. 다른 AI에게 넘길 때만 '→ 대상'을 쓴다 */
export function AiLine({ who, to, children, className = "", motion = "curious", action }: { who: string; to?: string; children: ReactNode; className?: string; motion?: Motion; tone?: "card" | "page"; action?: ReactNode }) {
  return (
    <OnSays motion={motion} className={className} action={action} label={<>{who}{to && to !== "선생님" && <span className="font-semibold text-ink2"> → {to}</span>}</>}>
      {children}
    </OnSays>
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
  return <span className="inline-flex h-5 shrink-0 items-center whitespace-nowrap rounded-[6px] bg-sun-tint px-1.5 text-caption font-semibold text-ink">{children}</span>;
}

/** 작은 '온' + AI 이름(글자). 버터 칩은 근거에만 쓴다(12/07 성주: AI 이름은 칩에서 뺌) */
export function AiName({ children, motion = "curious" }: { children: ReactNode; motion?: Motion }) {
  return (
    <span className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap text-caption font-bold text-ink2">
      <SymbolMark motion={motion} className="size-4 shrink-0" />
      {children}
    </span>
  );
}

/**
 * 12/18 성주: 에이전트 내용을 나열하지 않는다.
 * ④ 맨 위 '확인할 것' 한 문장: '온' + 선생님이 정확히 확인할 곳 하나. AI 이름은 쓰지 않는다
 */
export function CheckLine({ who, children, more, motion = "curious", className = "" }: { who?: string; children: ReactNode; more?: ReactNode; motion?: Motion; className?: string }) {
  /* 캔버스 v2 AI 칸: 연보라 바탕 + '온' + (맡은 AI 이름) + 한 문장. 문장은 '선생님이 확인할 것' 하나 */
  return (
    <div className={`flex items-start gap-2.5 rounded-[14px] bg-lav-tint px-3.5 py-3 ${className}`}>
      <SymbolMark motion={motion} className="mt-0.5 size-6 shrink-0" />
      <div className="min-w-0">
        {who && <p className="text-footnote font-bold text-lav">{who}</p>}
        <p className="text-callout text-ink text-pretty">{children}</p>
        {more}
      </div>
    </div>
  );
}

/** ⑤ 맨 아래 접힌 'AI가 한 일': 펼치면 어떤 AI가 무엇을 했는지 순서대로(서버가 준 사실만) */
export function AiLog({ steps, className = "", defaultOpen = false }: { steps: { who: string; did: ReactNode }[]; className?: string; defaultOpen?: boolean }) {
  if (!steps.length) return null;
  return (
    <details open={defaultOpen} className={`group rounded-[14px] bg-card/70 px-3.5 ${className}`}>
      <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between text-footnote font-semibold text-ink2 [&::-webkit-details-marker]:hidden">
        AI가 한 일 · {steps.length}단계
        <span className="font-medium text-ink3 group-open:hidden">펼치기 ›</span>
        <span className="hidden font-medium text-ink3 group-open:inline">접기</span>
      </summary>
      <ol className="grid gap-2 pb-3">
        {steps.map((s, i) => (
          <li key={i} className="grid grid-cols-[76px_1fr] gap-2 text-footnote leading-[19px] text-ink2">
            <b className="flex items-center gap-1 text-lav"><SymbolMark motion="blink2" className="size-3.5 shrink-0" />{s.who}</b>
            <span>{s.did}</span>
          </li>
        ))}
      </ol>
    </details>
  );
}
