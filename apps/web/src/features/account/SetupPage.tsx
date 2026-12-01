import { useState } from "react";
import { Link } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { addChild, assignStaff, createClassroom } from "@/api/account";
import { useTeachers } from "@/api/staff";
import { useChildren } from "@/api/notes";
import { PrimaryButton, SubButton } from "@/components/Dock";
import { ScreenTop } from "@/components/ScreenTop";
import { useToast } from "@/components/Toast";
import { useKnownClassrooms, type KnownClass } from "./classrooms";
import { FIELD, Field, FormError, errMsg } from "./ui";

const YEAR = new Date().getFullYear();

/**
 * 원 준비(원장). 원을 연 뒤 반을 만들고, 담임 선생님을 정하고, 아이 명단을 넣어요.
 * 서버에 반 목록을 주는 API가 아직 없어서, 이 기기에서 만든 반과 선생님 목록에 나온 반을 보여 줘요.
 */
export function SetupPage() {
  const { classes, add } = useKnownClassrooms();
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div className="mx-auto max-w-[680px] px-4 pb-10">
      <ScreenTop back={{ to: "/director/overview", label: "현황" }} title="원 준비" sub="반을 만들고 담임 선생님과 아이를 넣어요." />
      <NewClass onMade={(c) => { add(c); setOpen(c.id); }} />
      <h2 className="mb-2 mt-6 px-1 text-footnote font-semibold text-ink2">우리 원의 반</h2>
      {classes.length === 0 ? (
        <p className="rounded-lg bg-card px-4 py-8 text-center text-footnote text-ink2 shadow-card">아직 반이 없어요. 위에서 첫 반을 만들어 주세요.</p>
      ) : (
        <div className="grid gap-2">
          {classes.map((c) => (
            <ClassCard key={c.id} c={c} open={open === c.id} onToggle={() => setOpen(open === c.id ? null : c.id)} />
          ))}
        </div>
      )}
      <div className="mt-6 grid gap-2">
        <Link to="/director/invites" className="flex h-[52px] items-center justify-center rounded-md bg-tint text-body font-semibold text-accent-ink">
          선생님·보호자 초대하기
        </Link>
      </div>
    </div>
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

function ClassCard({ c, open, onToggle }: { c: KnownClass; open: boolean; onToggle: () => void }) {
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
          <Kids classroomId={c.id} names={(kids.data ?? []).map((k) => k.display_name)} />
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
  return (
    <div className="grid gap-2">
      <h3 className="text-footnote font-semibold text-ink2">담임 선생님</h3>
      {mine.length > 0 && <p className="text-callout">{mine.map((t) => t.display_name).join(", ")}</p>}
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

function Kids({ classroomId, names }: { classroomId: string; names: string[] }) {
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
      {names.length > 0 && <p className="text-callout leading-relaxed">{names.join(", ")}</p>}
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
