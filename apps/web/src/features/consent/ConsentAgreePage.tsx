import { useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { ApiError, api } from "@/api/client";
import { useAgreeConsents, useConsents } from "@/api/consents";
import { HOME, useSession } from "@/app/session";
import { PrimaryButton } from "@/components/Dock";
import { QueryState } from "@/components/QueryState";
import { useToast } from "@/components/Toast";
import { CONSENTS, type Consent } from "@/domain/consent";
import { ConsentChecklist, allAgreed } from "./ConsentChecklist";

/**
 * 로그인 뒤 필수 동의 (API 53~55 [제안]). 서버가 이 사람의 전 항목 동의를 확인하지 못하면(`consents_complete`가 false,
 * 또는 쓰기가 403 CONSENT_REQUIRED로 막힘) 이 화면으로 온다. 전 항목에 동의해야 저장되고, 저장 뒤 첫 화면으로 간다.
 */
export function ConsentAgreePage() {
  const { role, signOut, setConsentsComplete } = useSession();
  const nav = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from;
  const toast = useToast();
  const busy = useRef(false); /* 같은 순간 두 번 눌려도 저장 요청은 한 번만 보낸다 */
  const q = useConsents();
  const agree = useAgreeConsents();
  const [on, setOn] = useState<string[]>([]);
  if (!role) return null;
  /* 서버가 이 사람에게 요구하는 항목 그대로 보여 주고 저장한다. 서버가 항목을 빼거나 더해도 화면이 맞는다 */
  const required = q.data?.items ?? [];
  const list: Consent[] = required.map((it) => CONSENTS.find((c) => c.id === it.item) ?? { id: it.item, title: it.label, who: [role], summary: "" });

  const submit = () => {
    const version = q.data?.terms_version;
    if (!version || busy.current) return;
    busy.current = true;
    agree.mutate(
      { items: list.map((c) => c.id), terms_version: version },
      {
        onSettled: () => { busy.current = false; },
        onSuccess: async () => {
          setConsentsComplete(true);
          toast({ kind: "ok", title: "동의를 저장했습니다" });
          /* 12/24 얼굴 찾기에 동의한 보호자는 아직 얼굴을 등록하지 않은 아이 등록으로 이어 간다(형제면 그 아이).
             약관이 바뀌어 다시 동의할 때 모두 등록했으면 원래 가던 곳으로(성주 #767) */
          const kid = role === "parent" && list.some((c) => c.id === "child_face") ? await unenrolledChild() : undefined;
          nav(kid ? `/parent/children/${kid}/face-enrollment` : from && from !== "/consents/agree" ? from : HOME[role], { replace: true });
        },
        onError: (e) => {
          if (e instanceof ApiError && e.code === "CONSENT_VERSION_MISMATCH") {
            q.refetch();
            setOn([]);
            toast({ kind: "error", title: "약관이 바뀌었습니다", sub: "다시 읽고 동의해 주십시오" });
          } else if (e instanceof ApiError && e.code === "CONSENT_INCOMPLETE") {
            toast({ kind: "error", title: "동의하지 않은 항목이 있습니다", sub: "모든 항목에 동의해 주십시오" });
          } else {
            toast({ kind: "error", title: "동의를 저장하지 못했습니다", sub: "연결을 확인하고 다시 눌러 주십시오" });
          }
        },
      },
    );
  };

  return (
    <div className="mx-auto min-h-dvh max-w-[480px] bg-g px-4 pb-40">
      <div className="flex min-h-11 items-center justify-end pt-2">
        <button type="button" onClick={() => { signOut(); nav("/login", { replace: true }); }} className="h-11 px-2 text-body font-medium text-accent">로그아웃</button>
      </div>
      <h1 className="text-large-title font-bold tracking-[-0.01em]">필수 동의</h1>
      <p className="mt-0.5 text-footnote font-medium text-ink2">서비스를 이용하려면 아래 항목에 모두 동의해야 합니다</p>
      <QueryState queries={[q]} skeleton={3} errorTitle="동의 항목을 불러오지 못했습니다">
        <ConsentChecklist role={role} on={on} setOn={setOn} items={list} />
        <div data-bottom-bar className="glass fixed inset-x-0 bottom-0 z-20 mx-auto max-w-[480px] border-t border-sep bg-bar px-4 pb-[max(12px,env(safe-area-inset-bottom))] pt-2.5 backdrop-blur-xl">
          <PrimaryButton disabled={!allAgreed(list, on)} loading={agree.isPending} onClick={submit}>동의하고 시작하기</PrimaryButton>
        </div>
      </QueryState>
    </div>
  );
}

/** 얼굴 등록을 아직 하지 않았거나 실패한 첫 아이. 모두 등록했거나 못 읽으면 없음 */
async function unenrolledChild() {
  try {
    const { children } = await api<{ children: { id: string }[] }>("/api/v1/me");
    for (const c of children) {
      const { status } = await api<{ status: string }>(`/api/v1/children/${c.id}/face-enrollment`);
      if (status === "none" || status === "failed") return c.id;
    }
  } catch { /* 못 읽으면 원래 가던 곳으로 */ }
  return undefined;
}
