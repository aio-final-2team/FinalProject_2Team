import { Capacitor } from "@capacitor/core";
import { useState } from "react";
import { useNavigate } from "react-router";
import { kakaoUnlink, showPhone, withdraw } from "@/api/account";
import { HOME, useSession } from "@/app/session";
import { PrimaryButton, SubButton } from "@/components/Dock";
import { ScreenTop } from "@/components/ScreenTop";
import { Sheet } from "@/components/Sheet";
import { useToast } from "@/components/Toast";
import { FIELD, Field, FormError, errMsg } from "./ui";
import { startKakao } from "./kakao";

const ROLE_LABEL = { teacher: "선생님", director: "원장", parent: "보호자" } as const;

/** 계정 관리: 소속 바꾸기, 카카오 연결, 탈퇴. 시연 계정은 계정이 없어서 쓸 수 없어요 */
export function AccountPage() {
  const { user, role, account, switchTo, signOut } = useSession();
  const nav = useNavigate();
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const [out, setOut] = useState(false);
  const [pw, setPw] = useState("");
  const [err, setErr] = useState("");

  const back = role === "parent" ? { to: "/parent/all/me", label: "내 정보" } : role === "teacher" ? { to: "/teacher/me", label: "내 정보" } : { to: role ? HOME[role] : "/login", label: "홈" };
  if (!account)
    return (
      <div className="mx-auto max-w-[680px] px-4 pb-10">
        <ScreenTop back={back} title="계정 관리" />
        <p className="mt-4 rounded-lg bg-card px-4 py-8 text-center text-footnote leading-relaxed text-ink2 shadow-card">시연 계정은 휴대폰 번호 계정이 아니라서 소속 바꾸기와 탈퇴를 쓸 수 없어요.</p>
      </div>
    );

  const change = async (id: string) => {
    if (busy) return;
    setBusy(id);
    try {
      const u = await switchTo(id);
      if (u) nav(HOME[u.role], { replace: true });
    } catch (e) {
      toast({ kind: "error", title: "소속을 바꾸지 못했어요", sub: errMsg(e) });
    } finally {
      setBusy(null);
    }
  };
  const connect = async () => {
    setBusy("kakao");
    try {
      await startKakao("link");
      if (Capacitor.isNativePlatform()) setBusy(null); /* 앱은 이 화면이 그대로 남아 있다 */
    } catch (e) {
      toast({ kind: "error", title: "카카오를 열지 못했어요", sub: errMsg(e) });
      setBusy(null);
    }
  };
  const unlink = async () => {
    setBusy("unkakao");
    try {
      await kakaoUnlink();
      toast({ kind: "ok", title: "카카오 연결을 해제했어요" });
    } catch (e) {
      toast({ kind: "error", title: "해제하지 못했어요", sub: errMsg(e) });
    } finally {
      setBusy(null);
    }
  };
  const leave = async () => {
    if (busy) return;
    setBusy("withdraw");
    setErr("");
    try {
      await withdraw(pw || null);
      signOut();
      nav("/login", { replace: true });
    } catch (e) {
      setErr(errMsg(e));
      setBusy(null);
    }
  };

  const card = "rounded-lg bg-card p-4 shadow-card";
  return (
    <div className="mx-auto max-w-[680px] px-4 pb-10">
      <ScreenTop back={back} title="계정 관리" sub={`${account.info.display_name} · ${showPhone(account.info.phone)}`} />

      <section aria-label="내 소속" className="mt-4 grid gap-2">
        <h2 className="px-1 text-footnote font-semibold text-ink2">내 소속</h2>
        {account.memberships.map((m) => {
          const now = m.user_id === user?.id;
          return (
            <div key={m.user_id} className={`${card} flex items-center justify-between gap-3`}>
              <span className="min-w-0">
                <b className="block truncate text-headline">{m.org_name}</b>
                <span className="text-footnote text-ink2">{ROLE_LABEL[m.role]}</span>
              </span>
              {now ? <span className="shrink-0 text-footnote font-semibold text-ok">지금 여기예요</span> : <SubButton tone="tint" onClick={() => change(m.user_id)} disabled={!!busy}>바꾸기</SubButton>}
            </div>
          );
        })}
        <SubButton tone="gray" className="h-[52px]" onClick={() => nav("/signup/start")}>
          다른 원에 들어가기
        </SubButton>
      </section>

      <section aria-label="카카오" className={`${card} mt-6 grid gap-3`}>
        <h2 className="text-headline font-bold">카카오 연결</h2>
        <p className="text-footnote text-ink2">카카오로도 로그인할 수 있게 연결해요. 해제하려면 비밀번호가 있어야 해요.</p>
        <div className="grid grid-cols-2 gap-2">
          <SubButton tone="tint" onClick={connect} disabled={!!busy}>연결하기</SubButton>
          <SubButton tone="gray" onClick={unlink} disabled={!!busy}>해제하기</SubButton>
        </div>
      </section>

      <button type="button" onClick={() => { setOut(true); setErr(""); setPw(""); }} className="mx-auto mt-8 block h-11 px-4 text-footnote font-semibold text-danger">
        탈퇴하기
      </button>

      <Sheet open={out} onClose={() => setOut(false)} title="탈퇴할까요?">
        <p className="text-callout leading-relaxed">모든 원에서 나가고 계정을 닫아요. 보호자 연결과 동의 내역이 지워지고, 되돌릴 수 없어요. 원의 알림장과 문의 기록은 원에 남아요.</p>
        <Field label="비밀번호" hint="카카오로만 가입해 비밀번호가 없으면 비워 두세요.">
          <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="current-password" className={FIELD} />
        </Field>
        <FormError>{err}</FormError>
        <div className="grid grid-cols-[1fr_2fr] gap-2">
          <SubButton tone="gray" className="h-[52px]" onClick={() => setOut(false)}>
            닫기
          </SubButton>
          <PrimaryButton onClick={leave} loading={busy === "withdraw"} className="!bg-danger !text-white">
            탈퇴하기
          </PrimaryButton>
        </div>
      </Sheet>
    </div>
  );
}
