import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { KIND_LABEL, openOrg, searchOrgs, type DirectoryOrg } from "@/api/account";
import { useSession } from "@/app/session";
import { PrimaryButton } from "@/components/Dock";
import { Icon } from "@/components/Icon";
import { AccountShell, FIELD, Field, FormError, RequireAccount, errMsg } from "./ui";

/** 원장 가입: 원 찾기 → 사업자 확인(사업자번호·개업일·대표자 이름) → 원이 열리고 원장으로 들어가요 */
export function DirectorSignup() {
  return <RequireAccount>{(a) => <Open token={a.token} />}</RequireAccount>;
}

function Open({ token }: { token: string }) {
  const nav = useNavigate();
  const { acceptLogin } = useSession();
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const [org, setOrg] = useState<DirectoryOrg | null>(null);
  const [biz, setBiz] = useState("");
  const [opened, setOpened] = useState("");
  const [rep, setRep] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const t = setTimeout(() => setTerm(q.trim()), 250);
    return () => clearTimeout(t);
  }, [q]);
  const list = useQuery({ queryKey: ["directory", term], queryFn: () => searchOrgs(term, token), enabled: !org });

  const bizOk = /^(\d{10}|\d{3}-\d{2}-\d{5})$/.test(biz.trim());
  const open = async () => {
    if (!org || busy) return;
    setBusy(true);
    setErr("");
    try {
      const r = await openOrg({ directory_id: org.id, business_no: biz.trim(), opened_on: opened, representative_name: rep.trim() }, token);
      acceptLogin(r);
      nav("/director/setup", { replace: true });
    } catch (e) {
      setErr(errMsg(e));
    } finally {
      setBusy(false);
    }
  };

  if (!org)
    return (
      <AccountShell step="1 / 2" title="우리 원을 찾아요" sub="공공 원 명단에서 이름으로 찾아요." back={{ to: "/signup/start", label: "이전" }}>
        <Field label="원 이름">
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="예: 햇살유치원" className={FIELD} autoFocus />
        </Field>
        <section aria-label="찾은 원" aria-busy={list.isFetching} className="grid gap-2">
          {list.isError && <FormError>{errMsg(list.error)}</FormError>}
          {list.data?.length === 0 && <p className="py-6 text-center text-footnote text-ink2">찾은 원이 없어요. 이름을 다시 확인해 주세요.</p>}
          {list.data?.map((o) => (
            <button key={o.id} type="button" disabled={o.claimed} onClick={() => setOrg(o)} className="flex items-center justify-between gap-3 rounded-lg bg-card p-3 pl-4 text-left shadow-card transition-transform active:scale-[.985] disabled:opacity-60 disabled:active:scale-100">
              <span className="min-w-0">
                <b className="block truncate text-headline">{o.name}</b>
                <span className="block truncate text-footnote text-ink2">
                  {KIND_LABEL[o.kind]}
                  {o.address ? ` · ${o.address}` : ""}
                </span>
              </span>
              {o.claimed ? <span className="shrink-0 rounded-full bg-fill px-2.5 py-1 text-caption font-bold text-ink2">이미 열렸어요</span> : <Icon name="chevR" className="size-5 shrink-0 text-ink2" />}
            </button>
          ))}
        </section>
        <p className="text-footnote text-ink2">이미 열린 원은 원 운영자에게 초대를 받아 들어와요.</p>
      </AccountShell>
    );

  return (
    <AccountShell step="2 / 2" title="원장님 확인" sub={`${org.name}을 여는 분인지 사업자 정보로 확인해요.`} back={{ onClick: () => { setOrg(null); setErr(""); }, label: "원 다시 찾기" }}>
      <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); if (bizOk && opened && rep.trim()) open(); }}>
        <Field label="사업자등록번호" hint="숫자 10자리예요.">
          <input value={biz} onChange={(e) => setBiz(e.target.value)} inputMode="numeric" maxLength={12} placeholder="000-00-00000" className={`${FIELD} tabular-nums`} autoFocus />
        </Field>
        <Field label="개업일">
          <input type="date" value={opened} onChange={(e) => setOpened(e.target.value)} className={FIELD} />
        </Field>
        <Field label="대표자 이름">
          <input value={rep} onChange={(e) => setRep(e.target.value)} maxLength={100} className={FIELD} />
        </Field>
        <FormError>{err}</FormError>
        <PrimaryButton type="submit" loading={busy} disabled={!bizOk || !opened || !rep.trim()}>
          원 열기
        </PrimaryButton>
      </form>
    </AccountShell>
  );
}
