import type { HTMLAttributes, ReactNode } from "react";
import { Link } from "react-router";
import { Icon, type IconName } from "./Icon";

/**
 * 카드(디자인 시스템 기초 규칙 그대로: 흰 면 + 약한 그림자). 모서리는 앱의 기존 큰 카드와 같은 20.
 * flush는 목록(ListRow)만 담을 때: 위아래 여백 없이 줄이 카드 끝까지 간다.
 */
export function Card({ flush, className = "", children, ...rest }: HTMLAttributes<HTMLElement> & { flush?: boolean; children: ReactNode }) {
  return (
    <section {...rest} className={`min-w-0 rounded-[20px] bg-card shadow-card ${flush ? "px-4 py-0.5" : "p-4"} ${className}`}>
      {children}
    </section>
  );
}

/** 카드 머리: 제목(둥근미소) + 오른쪽 링크 하나 */
export function CardHead({ title, id, more }: { title: ReactNode; id?: string; more?: { to: string; label: string } }) {
  return (
    <div className="flex min-h-11 items-center justify-between gap-2">
      <h2 id={id} className="text-headline font-bold">{title}</h2>
      {more && (
        <Link to={more.to} className="inline-flex min-h-11 items-center gap-0.5 text-footnote font-bold text-accent-ink active:opacity-60">
          {more.label}<Icon name="chevR" className="size-3.5" />
        </Link>
      )}
    </div>
  );
}

/**
 * 목록 줄(디자인 시스템 .ln). 32px 아이콘 칸(모서리 6) + 제목·보조 한 줄 + 화살표, 높이 48 이상. 줄 사이 선은 Rows가 아이콘 뒤부터 긋는다.
 * to가 있으면 누르는 줄(화살표), 없으면 보여 주기만 하는 줄. right는 화살표 앞 작은 내용(사진 몇 장 등).
 */
export function ListRow({ icon, title, meta, to, right, tone = "gray", ...rest }: { icon?: IconName; title: ReactNode; meta?: ReactNode; to?: string; right?: ReactNode; tone?: "gray" | "blue" } & Omit<HTMLAttributes<HTMLElement>, "title">) {
  const body = (
    <>
      {icon && (
        <span className={`grid size-8 shrink-0 place-items-center rounded-sm ${tone === "blue" ? "bg-tint text-accent-ink" : "bg-fill text-ink"}`}>
          <Icon name={icon} className="size-[18px]" />
        </span>
      )}
      <span className="grid min-w-0 flex-1">
        <span className="truncate text-body font-medium">{title}</span>
        {meta && <span className="truncate text-footnote text-ink2">{meta}</span>}
      </span>
      {right}
      {to && <Icon name="chevR" className="size-5 shrink-0 text-ink3" />}
    </>
  );
  const cls = "flex min-h-12 items-center gap-2 py-2";
  return to ? (
    <Link {...(rest as object)} to={to} className={`${cls} transition-opacity duration-100 active:opacity-60`}>{body}</Link>
  ) : <div {...rest} className={cls}>{body}</div>;
}

/** ListRow 묶음. 줄 사이에만 얇은 선을 긋는다(ul로 쓰려면 as="ul") */
/* 선은 아이콘 칸(32) + 간격(8) 뒤부터: 디자인 시스템 .ln + .ln */
export const rowsClass = "grid [&>*+*]:relative [&>*+*]:before:absolute [&>*+*]:before:inset-x-0 [&>*+*]:before:left-10 [&>*+*]:before:top-0 [&>*+*]:before:h-px [&>*+*]:before:scale-y-50 [&>*+*]:before:bg-sep [&>*+*]:before:content-['']";
export function Rows({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`${rowsClass} ${className}`}>{children}</div>;
}
