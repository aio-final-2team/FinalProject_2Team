import { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { HOME, useSession } from "@/app/session";
import { SubButton } from "@/components/Dock";
import { useToast } from "@/components/Toast";
import { ChoiceCard, FormError, RequireAccount, AccountShell, errMsg } from "./ui";
import { pendingRequest } from "./pending";

const ROLE_LABEL = { teacher: "선생님", director: "원장", parent: "보호자" } as const;

/** 가입을 마친 뒤(또는 소속이 없는 계정으로 로그인한 뒤) 어떻게 들어올지 고르는 화면 */
export function StartPage() {
  /* 로그아웃하면 계정이 먼저 지워지니, 그때는 가입 화면이 아니라 로그인으로 보낸다 */
  const [out, setOut] = useState(false);
  return <RequireAccount to={out ? "/login" : "/signup"}>{(account) => <Start account={account} onLogout={() => setOut(true)} />}</RequireAccount>;
}

function Start({ account, onLogout }: { account: NonNullable<ReturnType<typeof useSession>["account"]>; onLogout: () => void }) {
  const nav = useNavigate();
  const toast = useToast();
  const { switchTo, signOut } = useSession();
  const invites = (useLocation().state as { pending?: number } | null)?.pending ?? 0;
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState("");
  const waiting = pendingRequest.read();

  const enter = async (userId: string) => {
    if (busy) return;
    setBusy(userId);
    setErr("");
    try {
      const u = await switchTo(userId);
      if (u) nav(HOME[u.role], { replace: true });
    } catch (e) {
      setErr(errMsg(e));
      toast({ kind: "error", title: "들어가지 못했어요", sub: errMsg(e) });
    } finally {
      setBusy(null);
    }
  };

  return (
    <AccountShell title={`${account.info.display_name}님, 어떻게 들어올까요?`} sub="가입을 마쳤어요. 다니는 원으로 들어가요.">
      {account.memberships.length > 0 && (
        <section aria-label="내 소속" className="grid gap-2">
          <h2 className="text-footnote font-semibold text-ink2">내 소속</h2>
          {account.memberships.map((m) => (
            <div key={m.user_id} className="flex items-center justify-between gap-3 rounded-lg bg-card p-3 pl-4 shadow-card">
              <span className="min-w-0">
                <b className="block truncate text-headline">{m.org_name}</b>
                <span className="text-footnote text-ink2">{ROLE_LABEL[m.role]}</span>
              </span>
              <SubButton tone="tint" onClick={() => enter(m.user_id)} disabled={!!busy}>
                {busy === m.user_id ? "들어가는 중" : "들어가기"}
              </SubButton>
            </div>
          ))}
        </section>
      )}
      {waiting && (
        <p className="rounded-md bg-tint px-3 py-2.5 text-footnote font-medium text-accent-ink">
          {waiting.child_name} 보호자 연결을 요청했어요. 담임 선생님이 확인하면 들어올 수 있어요.
        </p>
      )}
      {invites > 0 && <p className="rounded-md bg-tint px-3 py-2.5 text-footnote font-medium text-accent-ink">내 번호로 온 초대가 {invites}건 있어요. 받은 코드를 넣어 주세요.</p>}
      <FormError>{err}</FormError>
      <section aria-label="들어오는 방법" className="grid gap-2">
        <ChoiceCard to="/signup/join?as=parent" title="학부모예요" sub="아이 초대 코드로 들어와요." />
        <ChoiceCard to="/signup/join?as=teacher" title="선생님이에요" sub="원장님께 받은 초대 코드로 들어와요." />
      </section>
      <Link to="/signup/director" className="mx-auto mt-1 flex h-11 items-center text-footnote font-semibold text-accent-ink">
        원장이에요 · 원 열기
      </Link>
      <button type="button" onClick={() => { onLogout(); signOut(); nav("/login", { replace: true }); }} className="mx-auto mt-2 text-footnote font-semibold text-ink2">
        로그아웃
      </button>
    </AccountShell>
  );
}
