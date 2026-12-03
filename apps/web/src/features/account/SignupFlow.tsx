import { useEffect, useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router";
import { digits, phoneStart, phoneVerify, showPhone, signup } from "@/api/account";
import { useSession } from "@/app/session";
import { PrimaryButton } from "@/components/Dock";
import { AccountShell, DevNote, FIELD, Field, FormError, errMsg } from "./ui";

type Step = "phone" | "code" | "profile";

/**
 * 가입 (서버 3.56~3.58): 휴대폰 번호 → 인증번호 → 이름·비밀번호. 계정이 만들어지면 '어떻게 들어올까요' 화면으로 간다.
 * 시연·QA 서버는 문자를 보내지 않고 인증번호를 응답으로 줘서 화면에 알려 준다.
 */
export function SignupFlow() {
  const nav = useNavigate();
  const kakao = (useLocation().state as { kakao?: { token: string; nickname: string } } | null)?.kakao;
  const { account, startAccount } = useSession();
  const [step, setStep] = useState<Step>("phone");
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [dev, setDev] = useState<string | null>(null);
  const [phoneToken, setPhoneToken] = useState("");
  const [name, setName] = useState(kakao?.nickname ?? "");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [wait, setWait] = useState(0);

  useEffect(() => {
    if (wait <= 0) return;
    const t = setTimeout(() => setWait((w) => w - 1), 1000);
    return () => clearTimeout(t);
  }, [wait]);

  if (account) return <Navigate to="/signup/start" replace />;

  const run = async (fn: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    setErr("");
    try {
      await fn();
    } catch (e) {
      setErr(errMsg(e));
    } finally {
      setBusy(false);
    }
  };
  const sendCode = () =>
    run(async () => {
      const r = await phoneStart(phone);
      setDev(r.dev_code ?? null);
      setCode("");
      setWait(30);
      setStep("code");
    });
  const check = () =>
    run(async () => {
      const r = await phoneVerify(phone, code);
      setPhoneToken(r.phone_token);
      setStep("profile");
    });
  const create = () =>
    run(async () => {
      const r = await signup({ phone_token: phoneToken, display_name: name.trim(), ...(pw ? { password: pw } : {}), ...(kakao ? { kakao_link_token: kakao.token } : {}) });
      startAccount({ token: r.account_token, info: r.account, memberships: r.memberships });
      nav("/signup/start", { replace: true, state: { pending: r.pending_invites } });
    });

  const phoneOk = digits(phone).length === 11 && digits(phone).startsWith("010");
  const needPw = !kakao || !!pw;
  const pwErr = pw && pw.length < 8 ? "8자 이상으로 정해 주세요." : pw2 && pw !== pw2 ? "비밀번호가 서로 달라요." : "";

  if (step === "phone")
    return (
      <AccountShell step="1 / 3" title="휴대폰 번호로 가입해요" sub="번호로 인증번호를 보내 드려요." back={{ to: "/login", label: "로그인" }}>
        <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); if (phoneOk) sendCode(); }}>
          {kakao && (
            <p className="rounded-xl bg-tint px-3.5 py-3 text-footnote leading-relaxed text-ink">
              <b className="font-semibold">카카오 계정({kakao.nickname})</b>으로 가입해요. 처음에는 휴대폰 번호 확인이 필요해요. 한 번 하면 다음부터는 카카오로 바로 들어와요.
            </p>
          )}
          <Field label="휴대폰 번호">
            <input value={phone} onChange={(e) => setPhone(e.target.value)} onBlur={() => phoneOk && setPhone(showPhone(phone))} inputMode="tel" autoComplete="tel" placeholder="010-0000-0000" maxLength={13} className={FIELD} />
          </Field>
          <FormError>{err}</FormError>
          <PrimaryButton type="submit" loading={busy} disabled={!phoneOk}>
            인증번호 받기
          </PrimaryButton>
          <p className="text-center text-footnote text-ink2">
            이미 계정이 있어요 · <Link to="/login" className="font-semibold text-accent-ink">로그인</Link>
          </p>
        </form>
      </AccountShell>
    );

  if (step === "code")
    return (
      <AccountShell step="2 / 3" title="인증번호를 입력해 주세요" sub={`${showPhone(phone)}로 보낸 6자리예요.`} back={{ onClick: () => { setStep("phone"); setErr(""); }, label: "번호 바꾸기" }}>
        <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); if (code.length === 6) check(); }}>
          {dev && <DevNote>시연 서버라 문자가 가지 않아요. 인증번호는 <b className="tabular-nums">{dev}</b>예요.</DevNote>}
          <Field label="인증번호">
            <input value={code} onChange={(e) => setCode(digits(e.target.value).slice(0, 6))} inputMode="numeric" autoComplete="one-time-code" maxLength={6} placeholder="6자리" className={`${FIELD} tracking-[0.3em] tabular-nums`} autoFocus />
          </Field>
          <FormError>{err}</FormError>
          <PrimaryButton type="submit" loading={busy} disabled={code.length !== 6}>
            확인
          </PrimaryButton>
          <button type="button" onClick={sendCode} disabled={busy || wait > 0} className="text-footnote font-semibold text-accent-ink disabled:text-ink2">
            {wait > 0 ? `인증번호 다시 받기 (${wait}초)` : "인증번호 다시 받기"}
          </button>
        </form>
      </AccountShell>
    );

  return (
    <AccountShell step="3 / 3" title="이름과 비밀번호를 정해요" sub="다음에 로그인할 때 번호와 함께 써요." back={{ onClick: () => { setStep("code"); setErr(""); }, label: "이전" }}>
      <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); if (name.trim() && (!needPw || (pw.length >= 8 && pw === pw2))) create(); }}>
        <Field label="이름">
          <input value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" maxLength={100} className={FIELD} autoFocus />
        </Field>
        <Field label="비밀번호" hint={kakao ? "카카오로 들어올 거면 비워 둬도 돼요." : "8자 이상"}>
          <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="new-password" maxLength={128} className={FIELD} />
        </Field>
        <Field label="비밀번호 확인" error={pwErr}>
          <input type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} autoComplete="new-password" maxLength={128} className={FIELD} />
        </Field>
        <FormError>{err}</FormError>
        <PrimaryButton type="submit" loading={busy} disabled={!name.trim() || (needPw && (pw.length < 8 || pw !== pw2))}>
          가입하기
        </PrimaryButton>
      </form>
    </AccountShell>
  );
}
