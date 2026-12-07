/** 알림장 다섯 단계(자료 → 활동 → 초안 → 확인 → 보냄). 홈 '오늘 마무리'와 알림장 화면 위가 같은 막대를 쓴다(12/07 통일) */
/* 첫 단계는 사진·관찰 기록·반 활동 한 줄을 함께 모으는 '오늘 모인 자료'(12/04 결정, 12/07 성주 1-가) */
export const NOTE_STEPS = ["자료", "활동", "초안", "확인", "보냄"] as const;

import { Icon } from "@/components/Icon";

/**
 * step = 지금 단계 번호(0~4), 5 = 모두 끝. 12/08 성주: 활동 사진 탭과 같은 밑줄 탭 모양.
 * 지난 단계는 ✓ + 회색 글자, 지금 단계는 블루 글자 + 아래 파란 막대(m-fill로 왼쪽부터 채워짐), 다음 단계는 흐린 글자. 초록은 쓰지 않는다(톤온톤).
 */
export function NoteSteps({ step, className = "" }: { step: number; className?: string }) {
  return (
    <ol className={`grid grid-cols-5 border-b border-sep ${className}`} aria-label={`알림장 단계: ${step >= 5 ? "모두 끝" : NOTE_STEPS[step]}`}>
      {NOTE_STEPS.map((s, i) => (
        <li key={s} aria-current={i === step ? "step" : undefined}
          className={`relative inline-flex min-h-9 items-center justify-center gap-0.5 text-footnote ${i === step ? "font-bold text-accent-ink" : i < step ? "font-semibold text-ink2" : "text-ink3"}`}>
          {i < step && <Icon name="check" className="size-3.5 text-ink2" />}
          {s}
          {i === step && <span key={step} aria-hidden className="m-fill absolute inset-x-[12%] -bottom-px h-[3px] rounded-full bg-accent" />}
        </li>
      ))}
    </ol>
  );
}
