import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { kakaoLink, kakaoLogin } from "@/api/account";
import { HOME, useSession } from "@/app/session";
import { useToast } from "@/components/Toast";
import { AccountShell, FormError, errMsg } from "./ui";
import { kakaoIntent } from "./kakao";

/** 카카오에서 돌아오는 곳. 로그인이면 로그인하고, 연결이면 내 계정에 붙이고, 처음 쓰는 카카오면 번호 확인으로 보낸다 */
export function KakaoCallback() {
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const toast = useToast();
  const { acceptLogin } = useSession();
  const [err, setErr] = useState("");
  const ran = useRef(false);

  useEffect(() => {
    if (ran.current) return;
    ran.current = true;
    const saved = kakaoIntent.read();
    const code = sp.get("code");
    const state = sp.get("state") ?? saved?.state;
    if (!saved || !code || !state) {
      setErr(sp.get("error_description") ?? "카카오 로그인을 마치지 못했어요. 처음부터 다시 해 주세요.");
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
            nav("/account", { replace: true });
          } else {
            nav("/signup", { replace: true, state: { kakao: { token: r.kakao_link_token, nickname: r.nickname } } });
          }
          return;
        }
        const u = acceptLogin(r);
        nav(u ? HOME[u.role] : "/signup/start", { replace: true });
      } catch (e) {
        setErr(errMsg(e));
      }
    })();
  }, [sp, nav, toast, acceptLogin]);

  return (
    <AccountShell title={err ? "카카오로 들어가지 못했어요" : "카카오로 들어가는 중"} back={{ to: "/login", label: "로그인" }}>
      {err ? (
        <>
          <FormError>{err}</FormError>
          <Link to="/login" className="grid h-[52px] place-items-center rounded-md bg-brand-fill text-callout font-semibold text-on-brand">
            로그인으로 돌아가기
          </Link>
          <p className="text-center text-footnote text-ink2">
            처음이라면 · <Link to="/signup" className="font-semibold text-accent-ink">휴대폰 번호로 가입하기</Link>
          </p>
        </>
      ) : (
        <p className="text-callout text-ink2" aria-live="polite">잠시만 기다려 주세요.</p>
      )}
    </AccountShell>
  );
}
