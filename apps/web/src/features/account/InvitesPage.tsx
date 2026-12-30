import { useState } from "react";
import { RELATION_LABEL, digits, showPhone, useCreateInvite, useInvites, useRevokeInvite, type Invite, type Relation } from "@/api/account";
import { useSession } from "@/app/session";
import { PrimaryButton, SubButton } from "@/components/Dock";
import { QueryState } from "@/components/QueryState";
import { ScreenTop } from "@/components/ScreenTop";
import { useToast } from "@/components/Toast";
import { fmtDate } from "@/domain/datetime";
import { useAllChildren, useKnownClassrooms } from "./classrooms";
import { DevNote, FIELD, Field, FormError, errMsg } from "./ui";

const status = (i: Invite) => (i.used_at ? "사용했어요" : i.revoked_at ? "취소했어요" : new Date(i.expires_at) < new Date() ? "기한이 지났어요" : "기다리는 중");

/** 초대 보내기. 선생님 초대는 원장만, 보호자 초대는 담임·원장이 보내요. 받는 사람은 이 번호로 가입한 뒤 코드를 넣어요 */
export function InvitesPage() {
  const { role } = useSession();
  const q = useInvites();
  const create = useCreateInvite();
  const revoke = useRevokeInvite();
  const toast = useToast();
  const { classes } = useKnownClassrooms();
  const { children } = useAllChildren(classes);
  const [kind, setKind] = useState<"teacher" | "guardian">(role === "director" ? "teacher" : "guardian");
  const [phone, setPhone] = useState("");
  const [childId, setChildId] = useState("");
  const [relation, setRelation] = useState<Relation>("mother");
  const [err, setErr] = useState("");
  /* 누구에게 줄 코드인지 같이 들고 있다. 다음 초대를 쓰기 시작하면 지워서 다른 분께 잘못 알려 주지 않는다(12/30 QA) */
  const [code, setCode] = useState<{ code: string; to: string } | null>(null);

  const phoneOk = digits(phone).length === 11 && digits(phone).startsWith("010");
  const ok = phoneOk && (kind === "teacher" || !!childId);
  const send = () => {
    if (!ok || create.isPending) return;
    setErr("");
    create.mutate(kind === "teacher" ? { kind, phone } : { kind, phone, child_id: childId, relation }, {
      onSuccess: (r) => {
        setCode(r.dev_code ? { code: r.dev_code, to: `${showPhone(r.invite.phone)} ${kind === "teacher" ? "선생님" : "보호자"}` } : null);
        setPhone("");
        toast({ kind: "ok", title: "초대를 보냈어요", sub: `${showPhone(r.invite.phone)} · 7일 안에 가입해 주세요` });
      },
      onError: (e) => setErr(errMsg(e)),
    });
  };

  const seg = "h-10 rounded-md text-footnote font-semibold transition-colors";
  return (
    <div className="mx-auto max-w-[680px] px-4 pb-10">
      <ScreenTop back={{ to: role === "director" ? "/director/overview" : "/teacher/home", label: "홈" }} title="초대 보내기" sub="받는 사람이 이 번호로 가입한 뒤 코드를 넣어요." />
      <form className="mt-4 grid gap-4 rounded-lg bg-card p-4 shadow-card" onSubmit={(e) => { e.preventDefault(); send(); }}>
        {role === "director" && (
          <div role="group" aria-label="초대 종류" className="grid grid-cols-2 gap-1 rounded-md bg-fill p-1">
            {(["teacher", "guardian"] as const).map((k) => (
              <button key={k} type="button" aria-pressed={kind === k} onClick={() => { setKind(k); setErr(""); setCode(null); }} className={`${seg} ${kind === k ? "bg-card text-ink shadow-card" : "text-ink2"}`}>
                {k === "teacher" ? "선생님" : "보호자"}
              </button>
            ))}
          </div>
        )}
        <Field label="받는 사람 휴대폰 번호">
          <input value={phone} onChange={(e) => { setPhone(e.target.value); setCode(null); }} onBlur={() => phoneOk && setPhone(showPhone(phone))} inputMode="tel" placeholder="010-0000-0000" maxLength={13} className={FIELD} />
        </Field>
        {kind === "guardian" && (
          <>
            <Field label="아이" hint={children.length === 0 ? "등록된 아이가 없어요. 원 준비에서 아이를 먼저 넣어 주세요." : undefined}>
              <select value={childId} onChange={(e) => setChildId(e.target.value)} className={FIELD}>
                <option value="">아이를 골라 주세요</option>
                {children.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.display_name} · {c.classroomName}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="관계">
              <select value={relation} onChange={(e) => setRelation(e.target.value as Relation)} className={FIELD}>
                {(Object.keys(RELATION_LABEL) as Relation[]).map((r) => (
                  <option key={r} value={r}>
                    {RELATION_LABEL[r]}
                  </option>
                ))}
              </select>
            </Field>
          </>
        )}
        <FormError>{err}</FormError>
        {code && <DevNote>시연 서버라 문자가 가지 않아요. {code.to} 초대 코드는 <b className="tracking-[0.15em]">{code.code}</b>예요.</DevNote>}
        <PrimaryButton type="submit" loading={create.isPending} disabled={!ok}>
          초대 보내기
        </PrimaryButton>
      </form>

      <h2 className="mb-2 mt-6 px-1 text-footnote font-semibold text-ink2">보낸 초대</h2>
      <QueryState queries={[q]} skeleton={2} errorTitle="초대 목록을 불러오지 못했어요">
        {(q.data ?? []).length === 0 ? (
          <p className="rounded-lg bg-card px-4 py-8 text-center text-footnote text-ink2 shadow-card">보낸 초대가 없어요.</p>
        ) : (
          <ul className="overflow-hidden rounded-lg bg-card shadow-card">
            {q.data!.map((i) => {
              const live = !i.used_at && !i.revoked_at && new Date(i.expires_at) > new Date();
              return (
                <li key={i.id} className="flex items-center justify-between gap-3 border-b border-sep px-4 py-3 last:border-0">
                  <span className="min-w-0">
                    <b className="block text-callout">{showPhone(i.phone)}</b>
                    <span className="text-footnote text-ink2">
                      {i.kind === "teacher" ? "선생님" : `보호자 · ${i.relation ? RELATION_LABEL[i.relation] : ""}`} · {status(i)} · {fmtDate(i.created_at)}
                    </span>
                  </span>
                  {live && (
                    <SubButton tone="gray" small onClick={() => revoke.mutate(i.id, { onError: (e) => toast({ kind: "error", title: "취소하지 못했어요", sub: errMsg(e) }) })} disabled={revoke.isPending}>
                      취소
                    </SubButton>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </QueryState>
    </div>
  );
}
