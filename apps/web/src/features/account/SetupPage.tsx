import { dayKST } from "@/domain/datetime";
import { useRef, useState } from "react";
import { markDraftSaved } from "@/lib/draftGuard";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { addChild, assignStaff, createClassroom, patchChild, removeStaff } from "@/api/account";
import { useOrgPhone, useSaveOrgPhone } from "@/api/orgPhone";
import { useTeachers } from "@/api/staff";
import { useChildren, type ChildView } from "@/api/notes";
import { LinkButton, PrimaryButton, SubButton } from "@/components/Dock";
import { ScreenTop } from "@/components/ScreenTop";
import { useToast } from "@/components/Toast";
import { useKnownClassrooms, type KnownClass } from "./classrooms";
import { FIELD, Field, FormError, errMsg } from "./ui";

const YEAR = Number(dayKST().slice(0, 4));

/**
 * 원 준비(원장). 원을 연 뒤 반을 만들고, 담임 선생님을 정하고, 아이 명단을 넣어요.
 * 서버에 반 목록을 주는 API가 아직 없어서, 이 기기에서 만든 반과 선생님 목록에 나온 반을 보여 줘요.
 * 담임을 반에서 빼거나(API DELETE /classrooms/{id}/staff/{user_id}) 아이 이름·생년월일·반을 고칠 수 있어요(PATCH /children/{id}).
 */
export function SetupPage() {
  const { classes, add } = useKnownClassrooms();
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div className="mx-auto max-w-[680px] px-4 pb-10">
      <ScreenTop back={{ to: "/director/overview", label: "홈" }} title="원 준비" sub="반을 만들고 담임 선생님과 아이를 넣어요." />
      <OrgPhone />
      <NewClass onMade={(c) => { add(c); setOpen(c.id); }} />
      <h2 className="mb-2 mt-6 px-1 text-footnote font-semibold text-ink2">우리 원의 반</h2>
      {classes.length === 0 ? (
        <p className="rounded-lg bg-card px-4 py-8 text-center text-footnote text-ink2 shadow-card">아직 반이 없어요. 위에서 첫 반을 만들어 주세요.</p>
      ) : (
        <div className="grid gap-2">
          {classes.map((c) => (
            <ClassCard key={c.id} c={c} classes={classes} open={open === c.id} onToggle={() => setOpen(open === c.id ? null : c.id)} />
          ))}
        </div>
      )}
      <div className="mt-6 grid gap-2">
        <LinkButton to="/director/invites" tone="tint">선생님·보호자 초대하기</LinkButton>
      </div>
    </div>
  );
}

/** 원 대표 전화번호. 보호자 화면의 '원에 전화하기'가 이 번호로 걸린다 */
function OrgPhone() {
  const toast = useToast();
  const now = useOrgPhone();
  const save = useSaveOrgPhone();
  const [typed, setTyped] = useState<string | null>(null);
  const phoneRef = useRef<HTMLInputElement>(null);
  const value = typed ?? now.data ?? "";
  const next = value.trim() || null;
  if (now.data === undefined) return null;
  return (
    <form className="mt-4 grid gap-3 rounded-lg bg-card p-4 shadow-card" onSubmit={(e) => { e.preventDefault(); if (!save.isPending) save.mutate(next, { onSuccess: (r) => { setTyped(null); markDraftSaved(phoneRef.current, r.phone ?? ""); toast({ kind: "ok", title: next ? "원 전화번호를 저장했어요" : "원 전화번호를 지웠어요" }); } }); }}>
      <Field label="원 전화번호" hint="급할 때 보호자가 앱에서 바로 전화해요">
        <input ref={phoneRef} type="tel" value={value} onChange={(e) => setTyped(e.target.value)} maxLength={14} placeholder="예: 02-1234-5678" className={FIELD} />
      </Field>
      <FormError>{save.isError ? (save.error instanceof ApiError && save.error.status === 422 ? "전화번호를 다시 확인해 주세요. 예: 02-1234-5678" : errMsg(save.error)) : ""}</FormError>
      <PrimaryButton type="submit" loading={save.isPending} disabled={next === now.data}>저장</PrimaryButton>
    </form>
  );
}

function NewClass({ onMade }: { onMade: (c: KnownClass) => void }) {
  const toast = useToast();
  const [name, setName] = useState("");
  const [age, setAge] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!name.trim() || busy) return;
    setBusy(true);
    setErr("");
    try {
      const c = await createClassroom({ name: name.trim(), age_group: age ? Number(age) : null, school_year: YEAR });
      onMade({ id: c.id, name: c.name });
      toast({ kind: "ok", title: "반을 만들었어요", sub: c.name });
      setName("");
      setAge("");
    } catch (e) {
      setErr(errMsg(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <form className="mt-4 grid gap-3 rounded-lg bg-card p-4 shadow-card" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <h2 className="text-headline font-bold">반 만들기</h2>
      <div className="grid grid-cols-[1fr_96px] gap-2">
        <Field label="반 이름">
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} placeholder="예: 하늘반" className={FIELD} />
        </Field>
        <Field label="나이">
          <select value={age} onChange={(e) => setAge(e.target.value)} className={FIELD}>
            <option value="">선택</option>
            {[3, 4, 5].map((n) => (
              <option key={n} value={n}>
                만 {n}세
              </option>
            ))}
          </select>
        </Field>
      </div>
      <FormError>{err}</FormError>
      <PrimaryButton type="submit" loading={busy} disabled={!name.trim()}>
        반 만들기
      </PrimaryButton>
    </form>
  );
}

function ClassCard({ c, classes, open, onToggle }: { c: KnownClass; classes: KnownClass[]; open: boolean; onToggle: () => void }) {
  const kids = useChildren(c.id);
  return (
    <section className="rounded-lg bg-card shadow-card">
      <button type="button" onClick={onToggle} aria-expanded={open} className="flex min-h-[64px] w-full items-center justify-between gap-3 px-4 text-left">
        <b className="text-headline">{c.name}</b>
        <span className="text-footnote text-ink2">{kids.data ? `아이 ${kids.data.length}명` : ""}</span>
      </button>
      {open && (
        <div className="grid gap-4 border-t border-sep p-4">
          <Teacher classroomId={c.id} />
          <Kids classroomId={c.id} kids={kids.data ?? []} classes={classes} />
        </div>
      )}
    </section>
  );
}

function Teacher({ classroomId }: { classroomId: string }) {
  const toast = useToast();
  const qc = useQueryClient();
  const teachers = useTeachers();
  const [pick, setPick] = useState("");
  const [busy, setBusy] = useState(false);
  const mine = (teachers.data ?? []).filter((t) => t.classrooms.some((x) => x.id === classroomId));
  const go = async () => {
    if (!pick || busy) return;
    setBusy(true);
    try {
      await assignStaff(classroomId, pick, true);
      await qc.invalidateQueries({ queryKey: ["staff", "teachers"] });
      toast({ kind: "ok", title: "담임 선생님을 정했어요" });
      setPick("");
    } catch (e) {
      toast({ kind: "error", title: "정하지 못했어요", sub: errMsg(e) });
    } finally {
      setBusy(false);
    }
  };
  const free = (teachers.data ?? []).filter((t) => !mine.some((m) => m.id === t.id));
  const [asking, setAsking] = useState<string | null>(null);
  const drop = async (userId: string, name: string) => {
    if (busy) return;
    setBusy(true);
    try {
      await removeStaff(classroomId, userId);
      await qc.invalidateQueries({ queryKey: ["staff", "teachers"] });
      toast({ kind: "ok", title: "반에서 뺐어요", sub: name });
      setAsking(null);
    } catch (e) {
      toast({ kind: "error", title: "빼지 못했어요", sub: errMsg(e) });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="grid gap-2">
      <h3 className="text-footnote font-semibold text-ink2">담임 선생님</h3>
      {mine.map((t) => (
        <div key={t.id} className="flex min-h-11 items-center justify-between gap-2">
          <span className="text-callout">{t.display_name}</span>
          {asking === t.id ? (
            <span className="flex items-center gap-2">
              <span className="text-footnote text-ink2">이 반에서 뺄까요?</span>
              <SubButton small type="button" onClick={() => drop(t.id, t.display_name)} loading={busy}>빼기</SubButton>
              <SubButton small tone="gray" type="button" onClick={() => setAsking(null)} disabled={busy}>그대로 두기</SubButton>
            </span>
          ) : (
            <SubButton small tone="gray" type="button" onClick={() => setAsking(t.id)} disabled={busy}>반에서 빼기</SubButton>
          )}
        </div>
      ))}
      {free.length === 0 && mine.length === 0 ? (
        <p className="text-footnote text-ink2">초대를 받아 가입한 선생님이 있으면 여기서 정할 수 있어요.</p>
      ) : (
        <div className="grid grid-cols-[1fr_auto] gap-2">
          <select value={pick} onChange={(e) => setPick(e.target.value)} className={FIELD} aria-label="담임으로 정할 선생님">
            <option value="">선생님 고르기</option>
            {free.map((t) => (
              <option key={t.id} value={t.id}>
                {t.display_name}
              </option>
            ))}
          </select>
          <SubButton tone="tint" className="h-12" onClick={go} disabled={!pick || busy}>
            정하기
          </SubButton>
        </div>
      )}
    </div>
  );
}

function Kids({ classroomId, kids, classes }: { classroomId: string; kids: ChildView[]; classes: KnownClass[] }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [birth, setBirth] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    if (!name.trim() || !birth || busy) return;
    setBusy(true);
    setErr("");
    try {
      await addChild({ classroom_id: classroomId, display_name: name.trim(), birth_date: birth });
      await qc.invalidateQueries({ queryKey: ["children", classroomId] });
      toast({ kind: "ok", title: "아이를 넣었어요", sub: name.trim() });
      setName("");
      setBirth("");
    } catch (e) {
      setErr(errMsg(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="grid gap-2">
      <h3 className="text-footnote font-semibold text-ink2">아이 명단</h3>
      {kids.length > 0 && (
        <ul className="grid gap-1">
          {kids.map((k) => <KidRow key={k.id} kid={k} classroomId={classroomId} classes={classes} />)}
        </ul>
      )}
      <form className="grid grid-cols-2 gap-2" onSubmit={(e) => { e.preventDefault(); go(); }}>
        <input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} placeholder="아이 이름" aria-label="아이 이름" className={FIELD} />
        <input type="date" value={birth} onChange={(e) => setBirth(e.target.value)} aria-label="생년월일" className={FIELD} />
        <div className="col-span-2 grid gap-2">
          <FormError>{err}</FormError>
          <SubButton tone="tint" type="submit" className="h-11" disabled={!name.trim() || !birth || busy}>
            아이 넣기
          </SubButton>
        </div>
      </form>
    </div>
  );
}

/** 아이 한 명. [고치기]를 누르면 이름·생년월일·반을 고쳐요. 바꾼 칸만 보내요 */
function KidRow({ kid, classroomId, classes }: { kid: ChildView; classroomId: string; classes: KnownClass[] }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(kid.display_name);
  const [birth, setBirth] = useState(kid.birth_date ?? "");
  const [room, setRoom] = useState(classroomId);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const open = () => { setName(kid.display_name); setBirth(kid.birth_date ?? ""); setRoom(classroomId); setErr(""); setEditing(true); };
  const changes = {
    ...(name.trim() && name.trim() !== kid.display_name ? { display_name: name.trim() } : {}),
    ...(birth && birth !== (kid.birth_date ?? "") ? { birth_date: birth } : {}),
    ...(room !== classroomId ? { classroom_id: room } : {}),
  };
  const save = async () => {
    if (!Object.keys(changes).length || busy) return;
    setBusy(true);
    setErr("");
    try {
      await patchChild(kid.id, changes);
      await Promise.all([qc.invalidateQueries({ queryKey: ["children", classroomId] }), qc.invalidateQueries({ queryKey: ["children", room] })]);
      toast({ kind: "ok", title: room !== classroomId ? "반을 옮겼어요" : "아이 정보를 고쳤어요", sub: changes.display_name ?? kid.display_name });
      setEditing(false);
    } catch (e) {
      setErr(errMsg(e));
    } finally {
      setBusy(false);
    }
  };
  if (!editing) {
    return (
      <li className="flex min-h-11 items-center justify-between gap-2">
        <span className="text-callout">{kid.display_name}{kid.birth_date && <span className="ml-2 text-footnote text-ink2">{kid.birth_date}</span>}</span>
        <SubButton small tone="gray" type="button" onClick={open}>고치기</SubButton>
      </li>
    );
  }
  return (
    <li>
      <form className="grid grid-cols-2 gap-2 rounded-lg bg-fill p-3" onSubmit={(e) => { e.preventDefault(); save(); }}>
        <input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} aria-label="아이 이름" className={FIELD} />
        <input type="date" value={birth} onChange={(e) => setBirth(e.target.value)} aria-label="생년월일" className={FIELD} />
        <select value={room} onChange={(e) => setRoom(e.target.value)} aria-label="반" className={`${FIELD} col-span-2`}>
          {classes.map((c) => <option key={c.id} value={c.id}>{c.id === classroomId ? `${c.name} (지금 반)` : `${c.name}`}</option>)}
        </select>
        <div className="col-span-2 grid gap-2">
          <FormError>{err}</FormError>
          <div className="grid grid-cols-2 gap-2">
            <SubButton tone="gray" type="button" className="h-11" onClick={() => setEditing(false)} disabled={busy}>닫기</SubButton>
            <SubButton tone="tint" type="submit" className="h-11" loading={busy} disabled={!Object.keys(changes).length}>저장</SubButton>
          </div>
        </div>
      </form>
    </li>
  );
}
