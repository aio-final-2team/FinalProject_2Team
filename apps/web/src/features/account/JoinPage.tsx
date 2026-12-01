import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { joinWithCode } from "@/api/account";
import { HOME, useSession } from "@/app/session";
import { PrimaryButton } from "@/components/Dock";
import { AccountShell, FIELD, Field, FormError, RequireAccount, errMsg } from "./ui";
import { pendingRequest } from "./pending";

/**
 * 초대 코드로 들어오기. 선생님 코드면 바로 원에 들어가고, 보호자 코드면 아이 생년월일까지 확인한 뒤 담임이 승인하기를 기다려요.
 * 코드가 선생님용인지 보호자용인지는 서버가 코드로 알아서, 생년월일 칸은 누구나 볼 수 있게 '보호자만' 으로 둔다.
 */
export function JoinPage() {
  return <RequireAccount>{(a) => <Join token={a.token} />}</RequireAccount>;
}

function Join({ token }: { token: string }) {
  const nav = useNavigate();
  const { acceptLogin } = useSession();
  const [code, setCode] = useState("");
  const [birth, setBirth] = useState("");
  /* 학부모·선생님을 먼저 골랐으면(as=parent|teacher) 코드 종류를 다시 묻지 않는다 */
  const as = useSearchParams()[0].get("as");
  const [guardianBox, setGuardian] = useState(false);
  const guardian = as ? as === "parent" : guardianBox;
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState<string | null>(null);

  const clean = code.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 8);
  const ok = clean.length === 8 && (!guardian || !!birth);

  const submit = async () => {
    if (!ok || busy) return;
    setBusy(true);
    setErr("");
    try {
      const r = await joinWithCode(clean, guardian ? birth : null, token);
      if (r.kind === "joined") {
        const u = acceptLogin(r.login);
        nav(u ? HOME[u.role] : "/signup/start", { replace: true });
      } else {
        pendingRequest.write({ child_name: r.request.child_name, at: r.request.created_at });
        setSent(r.request.child_name);
      }
    } catch (e) {
      setErr(errMsg(e));
    } finally {
      setBusy(false);
    }
  };

  if (sent)
    return (
      <AccountShell title="요청을 보냈어요" sub={`${sent} 보호자 연결을 담임 선생님께 보냈어요.`} back={{ to: "/signup/start", label: "처음으로" }}>
        <p className="rounded-lg bg-card p-4 text-callout leading-relaxed shadow-card">선생님이 확인하면 다시 로그인해서 들어올 수 있어요. 승인되기 전에는 아이 정보를 볼 수 없어요.</p>
        <PrimaryButton onClick={() => nav("/signup/start", { replace: true })}>확인</PrimaryButton>
      </AccountShell>
    );

  return (
    <AccountShell title="초대 코드를 넣어 주세요" sub={as === "parent" ? "원에서 받은 8자리 코드와 아이 생년월일이 필요해요." : "원에서 받은 8자리 코드예요."} back={{ to: "/signup/start", label: "이전" }}>
      <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <Field label="초대 코드">
          <input value={code} onChange={(e) => setCode(e.target.value)} autoCapitalize="characters" autoComplete="off" spellCheck={false} maxLength={9} placeholder="8자리" className={`${FIELD} font-semibold tracking-[0.25em]`} autoFocus />
        </Field>
        {!as && (
          <label className="flex min-h-11 items-center gap-2.5 text-callout">
            <input type="checkbox" checked={guardianBox} onChange={(e) => setGuardian(e.target.checked)} className="size-5 accent-[var(--accent)]" />
            보호자 코드예요
          </label>
        )}
        {guardian && (
          <Field label="아이 생년월일" hint="초대받은 아이가 맞는지 확인해요.">
            <input type="date" value={birth} onChange={(e) => setBirth(e.target.value)} className={FIELD} />
          </Field>
        )}
        <FormError>{err}</FormError>
        <PrimaryButton type="submit" loading={busy} disabled={!ok}>
          들어가기
        </PrimaryButton>
      </form>
    </AccountShell>
  );
}
