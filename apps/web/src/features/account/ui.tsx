import type { ReactNode } from "react";
import { Link, Navigate, useNavigate } from "react-router";
import { ApiError } from "@/api/client";
import { useSession } from "@/app/session";
import { MainLogo } from "@/components/Brand";
import { Icon } from "@/components/Icon";

const BLUE = "bg-[linear-gradient(160deg,#3D63F2,#2440C8)]";

/** 입력칸 공통 모양 (로그인 화면과 같다) */
export const FIELD = "h-12 w-full rounded-md border-[1.5px] border-line bg-card px-3 text-body outline-none focus:border-accent focus:shadow-[0_0_0_3px_var(--tint)] disabled:bg-fill disabled:text-ink2";

/** 서버가 주는 한국어 문장을 그대로 쓰고, 서버에 닿지 못했을 때만 우리 문장을 쓴다 */
export function errMsg(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  return "서버에 연결하지 못했어요. 잠시 뒤 다시 시도해 주세요.";
}

/**
 * 가입·원 열기·초대 코드 화면의 바깥 틀. 로그인 화면처럼 파란 머리 아래에 흰 시트가 올라온다.
 * 휴대폰은 화면 전체, PC는 가운데 폭 440px 한 칸.
 */
export function AccountShell({ title, sub, step, back, children }: { title: ReactNode; sub?: ReactNode; step?: string; back?: { to: string; label: string } | { onClick: () => void; label: string }; children: ReactNode }) {
  const nav = useNavigate();
  return (
    <div className={`min-h-dvh ${BLUE}`}>
      <div className="mx-auto flex h-14 max-w-[440px] items-center justify-between px-3 lg:max-w-[480px]">
        {back ? (
          <button type="button" onClick={() => ("to" in back ? nav(back.to) : back.onClick())} className="relative -ml-1 flex h-10 items-center gap-0.5 rounded-md pr-3 text-callout font-semibold text-white/90 active:scale-[.97]">
            <Icon name="chevL" className="size-5" />
            {back.label}
          </button>
        ) : (
          <span />
        )}
        <Link to="/" aria-label="유치온 처음 화면" className="rounded-md active:scale-[.97]">
          <MainLogo className="h-7" onBlue />
        </Link>
      </div>
      <main className="mx-auto min-h-[calc(100dvh-56px)] max-w-[440px] rounded-t-xl bg-page px-5 pb-[max(32px,env(safe-area-inset-bottom))] pt-6 lg:mb-10 lg:min-h-0 lg:max-w-[480px] lg:rounded-xl lg:px-8 lg:pb-8 lg:pt-8 lg:shadow-float">
        {step && <p className="text-caption font-semibold text-accent-ink">{step}</p>}
        <h1 className="text-large-title font-bold tracking-[-0.01em]">{title}</h1>
        {sub && <p className="mt-1 text-footnote font-medium text-ink2">{sub}</p>}
        <div className="mt-5 grid gap-4">{children}</div>
      </main>
    </div>
  );
}

export function Field({ label, hint, error, children }: { label: string; hint?: string; error?: string; children: ReactNode }) {
  return (
    <label className="grid gap-1.5">
      <span className="text-footnote font-semibold">{label}</span>
      {children}
      {error ? (
        <span role="alert" className="text-footnote font-medium text-danger">
          {error}
        </span>
      ) : (
        hint && <span className="text-caption text-ink2">{hint}</span>
      )}
    </label>
  );
}

export function FormError({ children }: { children?: string }) {
  if (!children) return null;
  return (
    <p role="alert" className="rounded-md bg-[#FFF1F0] px-3 py-2.5 text-footnote font-medium text-danger">
      {children}
    </p>
  );
}

/** 큰 선택 카드. 제목 한 줄과 설명 한 줄 */
export function ChoiceCard({ title, sub, onClick, to, icon = "chevR" }: { title: string; sub: string; onClick?: () => void; to?: string; icon?: string }) {
  const body = (
    <>
      <span className="grid min-w-0 gap-0.5 text-left">
        <b className="text-headline">{title}</b>
        <span className="text-footnote text-ink2">{sub}</span>
      </span>
      <Icon name={icon} className="size-5 shrink-0 text-ink2" />
    </>
  );
  const cls = "flex min-h-[72px] w-full items-center justify-between gap-3 rounded-lg bg-card p-4 text-left shadow-card transition-transform duration-100 active:scale-[.985]";
  return to ? (
    <Link to={to} className={cls}>
      {body}
    </Link>
  ) : (
    <button type="button" onClick={onClick} className={cls}>
      {body}
    </button>
  );
}

/** 시연 서버 알림 (문자가 가지 않고 인증번호를 화면에 보여 주는 서버일 때) */
export function DevNote({ children }: { children: ReactNode }) {
  return <p className="rounded-md bg-tint px-3 py-2.5 text-footnote font-medium text-accent-ink">{children}</p>;
}

/** 계정이 없으면 가입 첫 화면으로 보낸다 */
export function RequireAccount({ children, to = "/signup" }: { children: (account: NonNullable<ReturnType<typeof useSession>["account"]>) => ReactNode; to?: string }) {
  const { account } = useSession();
  if (!account) return <Navigate to={to} replace />;
  return <>{children(account)}</>;
}

/** 가입 중간 단계에서도 이미 계정이 있는 사람이 로그인으로 갈 수 있게 보여 준다 */
export function HaveAccount() {
  return (
    <p className="text-center text-footnote text-ink2">
      이미 계정이 있어요 · <Link to="/login" className="font-semibold text-accent-ink">로그인</Link>
    </p>
  );
}
