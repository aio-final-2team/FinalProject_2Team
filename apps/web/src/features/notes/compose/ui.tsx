import type { ReactNode } from "react";

/** 알림장 만들기 안의 한 단계 카드 (시안 1-A: 한 화면에서 위로 내려가며) */
export function StepCard({ id, title, tag, tone = "plain", sub, children }: { id: string; title: string; tag?: string; tone?: "plain" | "req" | "ok"; sub?: ReactNode; children: ReactNode }) {
  const tagCls = tone === "req" ? "bg-tint text-accent-ink" : tone === "ok" ? "bg-ok-tint text-ok" : "bg-fill text-ink2";
  return (
    <section id={id} aria-label={title} className="mt-3 scroll-mt-16 rounded-[22px] bg-card p-3.5 shadow-card">
      <h2 className="flex items-center justify-between gap-2 text-headline font-bold">
        {title}
        {tag && <span className={`shrink-0 rounded-full px-2 py-0.5 text-caption font-bold ${tagCls}`}>{tag}</span>}
      </h2>
      {sub && <p className="mb-2.5 mt-0.5 text-footnote text-ink2">{sub}</p>}
      {children}
    </section>
  );
}

export function Pill({ children, tone = "gray", onClick }: { children: ReactNode; tone?: "gray" | "ok" | "warn"; onClick?: () => void }) {
  const cls = tone === "ok" ? "bg-ok-tint text-ok" : tone === "warn" ? "bg-lav-tint text-lav" : "bg-fill text-ink2";
  const base = `inline-flex h-7 items-center rounded-full px-2.5 text-caption font-semibold ${cls}`;
  return onClick ? (
    <button type="button" onClick={onClick} className={`${base} active:scale-[.97]`}>
      {children}
    </button>
  ) : (
    <span className={base}>{children}</span>
  );
}

/** 위쪽에 붙는 단계 칩. 누르면 그 단계로 내려간다 */
export function StepChips({ steps }: { steps: { id: string; label: string; state: "done" | "on" | "todo" }[] }) {
  return (
    <nav aria-label="알림장 만들기 단계" className="sticky top-0 z-10 -mx-4 flex gap-1.5 overflow-x-auto bg-page/95 px-4 py-1.5 backdrop-blur [scrollbar-width:none]">
      {steps.map((s, i) => (
        <button
          key={s.id}
          type="button"
          onClick={() => document.getElementById(s.id)?.scrollIntoView({ behavior: "smooth", block: "start" })}
          aria-current={s.state === "on" ? "step" : undefined}
          className={`h-7 shrink-0 rounded-full border px-2.5 text-caption font-semibold ${s.state === "done" ? "border-transparent bg-ok-tint text-ok" : s.state === "on" ? "border-accent bg-accent text-on-accent" : "border-line bg-card text-ink2"}`}
        >
          {i + 1} {s.label}
        </button>
      ))}
    </nav>
  );
}
