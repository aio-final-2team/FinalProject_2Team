/** 알림장 다섯 단계(사진 → 활동 → 초안 → 확인 → 보냄). 홈 '오늘 마무리'와 알림장 화면 위가 같은 막대를 쓴다(12/07 통일) */
export const NOTE_STEPS = ["사진", "활동", "초안", "확인", "보냄"] as const;

/**
 * step = 지금 단계 번호(0~4), 5 = 모두 끝. 지난 단계는 민트, 지금 단계는 블루.
 * 단계가 바뀌는 순간 지금 칸이 왼쪽부터 채워진다(m-fill, 움직임 줄이기에서는 바로 채워짐).
 */
export function NoteSteps({ step, className = "" }: { step: number; className?: string }) {
  return (
    <ol className={`grid grid-cols-5 gap-1 ${className}`} aria-label={`알림장 단계: ${step >= 5 ? "모두 끝" : NOTE_STEPS[step]}`}>
      {NOTE_STEPS.map((s, i) => (
        <li key={s} className="grid gap-1 text-center" aria-current={i === step ? "step" : undefined}>
          <span className="relative h-[7px] overflow-hidden rounded-full bg-g">
            {i < step && <span className="absolute inset-0 rounded-full bg-[var(--home-mint,#6fcfb0)]" />}
            {i === step && <span key={step} className="m-fill absolute inset-0 rounded-full bg-accent" />}
          </span>
          <span className={`text-caption ${i === step ? "font-bold text-accent-ink" : i < step ? "font-semibold text-ink2" : "text-ink3"}`}>{s}</span>
        </li>
      ))}
    </ol>
  );
}
