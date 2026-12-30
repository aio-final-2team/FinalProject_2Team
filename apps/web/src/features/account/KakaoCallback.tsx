import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { kakaoLink, kakaoLogin } from "@/api/account";
import { HOME, useSession } from "@/app/session";
import { LinkButton } from "@/components/Dock";
import { useToast } from "@/components/Toast";
import type { Role } from "@/domain/types";
import { AccountShell, FormError, errMsg } from "./ui";
import { appReturnUrl, kakaoIntent } from "./kakao";

/** 역할에 맞는 현재 계정 관리 화면 주소. 보호자는 새 틀(/parent/all/account), 교직원은 /account */
export const accountPath = (role: Role | null) =>
  role === "parent" ? "/parent/all/account" : role ? "/account" : "/login";

/** 카카오에서 돌아오는 곳. 로그인이면 로그인하고, 연결이면 내 계정에 붙이고, 처음 쓰는 카카오면 번호 확인으로 보낸다 */
export function KakaoCallback() {
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const toast = useToast();
  const { role, account, acceptLogin } = useSession();
  const [linking] = useState(() => kakaoIntent.read()?.intent === "link");
  const [err, setErr] = useState("");
  const ran = useRef(false);
  const toApp = appReturnUrl(sp);
  const backTo = linking ? accountPath(role) : "/login";
  const backToAccount = linking && !!role;

  useEffect(() => {
    if (ran.current) return;
    ran.current = true;
    if (toApp) {
      window.location.href = toApp;
      return;
    }
    const saved = kakaoIntent.read();
    const isLink = saved?.intent === "link";
    const code = sp.get("code");
    const state = sp.get("state") ?? saved?.state;
    if (!saved || !code || !state) {
      if (saved) kakaoIntent.write(null);
      if (sp.get("error") === "access_denied") {
        setErr(isLink ? "카카오 연결을 취소했어요." : "카카오 로그인을 취소했어요.");
      } else {
        setErr(sp.get("error_description") ?? (isLink ? "카카오 연결을 마치지 못했어요. 계정 관리에서 다시 시도해 주세요." : "카카오 로그인을 마치지 못했어요. 처음부터 다시 해 주세요."));
      }
      return;
    }
    kakaoIntent.write(null);
    (async () => {
      try {
        const r = await kakaoLogin({ code, redirect_uri: saved.redirect, state });
        if ("kakao_link_token" in r) {
          if (saved.intent === "link") {
            await kakaoLink(r.kakao_link_token);
            toast({ kind: "ok", title: "카카오를 연결했어요" });
            nav(accountPath(role), { replace: true });
          } else {
            nav("/signup", { replace: true, state: { kakao: { token: r.kakao_link_token, nickname: r.nickname } } });
          }
          return;
        }
        if (saved.intent === "link") {
          if (r.account?.id && account?.info.id && r.account.id === account.info.id) {
            toast({ kind: "ok", title: "이미 연결된 카카오예요" });
            nav(accountPath(role), { replace: true });
          } else {
            setErr("이미 다른 계정에 연결된 카카오예요.");
          }
          return;
        }
        const u = acceptLogin(r);
        nav(u ? HOME[u.role] : "/signup/start", { replace: true });
      } catch (e) {
        setErr(errMsg(e));
      }
    })();
  }, [sp, nav, toast, role, account, acceptLogin, toApp]);

  if (toApp)
    return (
      <AccountShell title="유치온 앱으로 돌아가요" sub="앱이 열리지 않으면 아래 버튼을 눌러 주세요.">
        <a href={toApp} className="flex h-[52px] w-full items-center justify-center rounded-md bg-brand-fill text-body font-semibold text-on-brand active:brightness-95">유치온 앱 열기</a>
      </AccountShell>
    );

  const title = linking
    ? err ? "카카오를 연결하지 못했어요" : "카카오를 연결하는 중"
    : err ? "카카오로 들어가지 못했어요" : "카카오로 들어가는 중";
  const back = backToAccount ? { to: backTo, label: "계정 관리" } : { to: "/login", label: "로그인" };

  return (
    <AccountShell title={title} back={back}>
      {err ? (
        <>
          <FormError>{err}</FormError>
          <LinkButton to={backTo}>{backToAccount ? "계정 관리로 돌아가기" : "로그인으로 돌아가기"}</LinkButton>
          {!linking && (
            <p className="text-center text-footnote text-ink2">
              처음이라면 · <Link to="/signup" className="font-semibold text-accent-ink">휴대폰 번호로 가입하기</Link>
            </p>
          )}
        </>
      ) : (
        <p className="text-callout text-ink2" aria-live="polite">잠시만 기다려 주세요.</p>
      )}
    </AccountShell>
  );
}
