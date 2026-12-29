import { useState } from "react";
import { hoursRule, hoursText, inUse } from "@/domain/memoryUse";
import { busyAlarms, busyChanges, isOff, offDates, readOff, setOffDates, withOff, writeOff, type BusyAlarm, type BusyOff } from "@/domain/busyGroups";
import { useMemories } from "@/api/memory";
import { BUSY_LABEL, kstDate, useBusyBlocks, useClosedDays, useSaveBusy, type BusyKind } from "@/api/staff";
import { useSession } from "@/app/session";
import { useToast } from "@/components/Toast";
import { dayLong } from "./media";
import { Group, Head } from "./MoreV2";
import { Fail, LoadFail, LoadFailLine, OnState } from "./OnState";
import { RuleSwitch, Switch } from "./Switch";
import { Sheet } from "./ThreadActions";

/* ── 바쁜 시간. 12/29 성주: 등록 칸이 먼저인 화면 대신 알람·집중 모드처럼. 설정해 둔 시간이 먼저 보이고, 줄을 누르면 고치고, 추가는 시트에서.
   GET·POST·DELETE /staff/busy-blocks. 서버에 켜고 끄기와 매주 반복 칸이 없어 고른 날짜마다 한 건씩 저장한다 ── */
const KINDS = Object.keys(BUSY_LABEL) as BusyKind[];
const AHEAD = 90; /* 두 주 뒤 날짜도 넣을 수 있어 석 달까지 읽는다 */
const TIME = { fontSize: 18, lineHeight: "24px", fontWeight: 700, color: "var(--ink)" } as const;
const WEEK = ["월", "화", "수", "목", "금", "토", "일"];
const dow = (d: string) => (new Date(`${d}T00:00:00Z`).getUTCDay() + 6) % 7;
const plus = (d: string, n: number) => new Date(Date.parse(`${d}T00:00:00Z`) + n * 86400e3).toISOString().slice(0, 10);
const md = (d: string) => `${Number(d.slice(5, 7))}월 ${Number(d.slice(8))}일`;
const when = (a: BusyAlarm) => {
  const ds = a.days.map((d) => d.date);
  if (ds.length === 1) return dayLong(ds[0]);
  return `${md(ds[0])} ~ ${md(ds[ds.length - 1])} 중 ${ds.length}일`;
};

type Saved = { taken: string[]; failed: string[]; left: number[] };
const problem = (r: Saved) => [
  r.taken.length > 0 && `${r.taken.map(md).join(", ")}은 확정된 상담이 있어 넣지 못했어요.`,
  r.failed.length > 0 && `${r.failed.map(md).join(", ")}은 저장하지 못했어요. 다시 해 주세요.`,
  r.left.length > 0 && "전에 넣은 시간 일부를 지우지 못했어요. 목록에서 확인해 주세요.",
].filter(Boolean).join(" ");

/** 바쁜 시간 켜고 끄기. 끄면 서버에서 빼고(상담 후보로 다시 나온다), 켜면 다시 등록한다 */
function BusySwitch({ alarm, off, setOff }: { alarm: BusyAlarm; off: BusyOff[]; setOff: (v: BusyOff[]) => boolean }) {
  const save = useSaveBusy();
  const toast = useToast();
  const on = !isOff(alarm);
  const dates = alarm.days.map((d) => d.date);
  const flip = () => {
    /* 끌 때는 다시 켤 수 있게 먼저 적어 두고 서버에서 뺀다 */
    const kept = setOffDates(off, alarm, [...offDates(off, alarm), ...dates]);
    if (on && !setOff(kept)) return toast({ kind: "error", title: "끄지 못했어요. 시간을 눌러 지울 수 있어요." });
    save.mutate({ start: alarm.start, end: alarm.end, kind: alarm.kind, ...busyChanges(on ? alarm : null, { start: alarm.start, end: alarm.end, kind: alarm.kind, dates: on ? [] : dates }) }, {
      onSuccess: (r) => {
        const still = on ? alarm.days.filter((d) => d.ids.some((id) => r.left.includes(id))).map((d) => d.date) : [];
        const bad = [...r.taken, ...r.failed];
        setOff(setOffDates(kept, alarm, on ? offDates(kept, alarm).filter((d) => !still.includes(d)) : offDates(kept, alarm).filter((d) => !dates.includes(d) || bad.includes(d))));
        if (still.length) toast({ kind: "error", title: `${still.map(md).join(", ")}은 끄지 못했어요. 다시 눌러 주세요.` });
        else if (problem(r)) toast({ kind: "error", title: problem(r) });
      },
    });
  };
  return <Switch on={on} label={`${alarm.start} ~ ${alarm.end} ${BUSY_LABEL[alarm.kind]} 켜기`} disabled={save.isPending} onChange={flip} />;
}

function BusySheet({ alarm, off, setOff, onClose }: { alarm: BusyAlarm | null; off: BusyOff[]; setOff: (v: BusyOff[]) => boolean; onClose: () => void }) {
  const today = kstDate();
  const first = plus(today, -dow(today));
  const cells = Array.from({ length: 21 }, (_, i) => plus(first, i));
  const closed = useClosedDays(cells[0], cells[20]).data;
  const save = useSaveBusy();
  const toast = useToast();
  const [start, setStart] = useState(alarm?.start ?? "15:00");
  const [end, setEnd] = useState(alarm?.end ?? "16:00");
  const [kind, setKind] = useState<BusyKind>(alarm?.kind ?? "meeting");
  const [dates, setDates] = useState<string[]>(alarm?.days.map((d) => d.date) ?? []);
  const [fail, setFail] = useState("");
  const flip = (d: string) => setDates((v) => (v.includes(d) ? v.filter((x) => x !== d) : [...v, d].sort()));
  const later = dates.filter((d) => !cells.includes(d));
  const late = end <= start;
  const run = (next: string[], done: string) => {
    setFail("");
    /* 꺼 둔 줄은 서버에 없다. 지우기는 기기에서만, 저장하면 켜진다 */
    const live = alarm && !isOff(alarm) ? alarm : null;
    save.mutate({ start, end, kind, ...busyChanges(live, { start, end, kind, dates: next }) }, {
      onSuccess: (r) => {
        const bad = [...r.taken, ...r.failed];
        let kept = alarm && !live ? setOffDates(off, alarm, []) : off;
        if (!live && alarm && bad.length) kept = setOffDates(kept, { start, end, kind }, [...offDates(kept, { start, end, kind }), ...bad]);
        kept = setOffDates(kept, { start, end, kind }, offDates(kept, { start, end, kind }).filter((d) => !next.includes(d) || bad.includes(d)));
        setOff(kept);
        toast(problem(r) ? { kind: "error", title: problem(r) } : { kind: "ok", title: done });
        onClose();
      },
      onError: () => setFail("저장하지 못했어요. 다시 눌러 주세요."),
    });
  };
  const stop = late || !dates.length || save.isPending;
  return (
    <Sheet label={alarm ? "바쁜 시간 고치기" : "바쁜 시간 추가"} onClose={onClose}>
      <div style={{ display: "grid", gap: 16 }}>
        <div className="sh"><h2>{alarm ? "바쁜 시간 고치기" : "바쁜 시간 추가"}</h2></div>
        <div className="row" style={{ gap: 8 }}>
          <label className="f1"><span className="cap">시작</span><input type="time" className="field num" style={{ width: "100%", marginTop: 4, fontSize: 20, fontWeight: 700 }} value={start} onChange={(x) => setStart(x.target.value)} /></label>
          <label className="f1"><span className="cap">끝</span><input type="time" className="field num" style={{ width: "100%", marginTop: 4, fontSize: 20, fontWeight: 700 }} value={end} onChange={(x) => setEnd(x.target.value)} /></label>
        </div>
        {late && <p className="cap" style={{ color: "var(--danger)" }}>끝나는 시간이 시작 시간보다 늦어야 해요</p>}
        <div className="chips" role="group" aria-label="종류">{KINDS.map((x) => <button key={x} type="button" aria-pressed={x === kind} className={`pill${x === kind ? " on" : ""}`} onClick={() => setKind(x)}>{BUSY_LABEL[x]}</button>)}</div>
        <div role="group" aria-label="날짜">
          <p className="cap">날짜 {dates.length ? `${dates.length}일 골랐어요` : "여러 날을 고를 수 있어요"}</p>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(7, 1fr)", gap: 4, marginTop: 8, textAlign: "center" }}>
            {WEEK.map((w) => <span key={w} className="cap">{w}</span>)}
            {cells.map((d) => {
              const on = dates.includes(d);
              const no = d < today || (!on && !!closed?.has(d));
              return <button key={d} type="button" aria-label={dayLong(d)} aria-pressed={on} disabled={no} onClick={() => flip(d)} className="num"
                style={{ minHeight: 44, borderRadius: 12, border: 0, fontSize: 15, fontWeight: on ? 700 : 500, background: on ? "var(--blue)" : "none", color: on ? "#fff" : no ? "var(--ink3)" : "var(--ink)", opacity: no ? 0.5 : 1 }}>{d === cells[0] || d.endsWith("-01") ? `${Number(d.slice(5, 7))}/${Number(d.slice(8))}` : Number(d.slice(8))}</button>;
            })}
          </div>
          {later.length > 0 && <div className="chips" style={{ marginTop: 8 }}>{later.map((d) => <button key={d} type="button" className="pill on num" aria-label={`${md(d)} 빼기`} onClick={() => flip(d)}>{md(d)} ✕</button>)}</div>}
          <label style={{ display: "block", marginTop: 8 }}><span className="cap">더 뒤 날짜 넣기</span><input type="date" className="field" style={{ width: "100%", marginTop: 4 }} min={plus(cells[20], 1)} max={kstDate(AHEAD)} value="" onChange={(x) => { const d = x.target.value; if (d > cells[20] && d <= kstDate(AHEAD) && !dates.includes(d)) flip(d); }} /></label>
        </div>
        {fail && <Fail>{fail}</Fail>}
        <button type="button" className={`b1${stop ? " off" : ""}`} disabled={stop} onClick={() => run(dates, alarm ? "바쁜 시간을 고쳤어요" : "바쁜 시간을 추가했어요")}>저장</button>
        {alarm && <button type="button" className="btn gray" disabled={save.isPending} onClick={() => run([], "바쁜 시간을 지웠어요")}>{alarm.days.length > 1 ? `${alarm.days.length}일 모두 지우기` : "지우기"}</button>}
      </div>
    </Sheet>
  );
}

export default function BusyV2() {
  const q = useBusyBlocks(kstDate(), kstDate(AHEAD));
  const mem = useMemories();
  const hours = hoursRule(mem.data ?? []);
  const user = String(useSession().user?.id ?? "");
  const [off, setOffState] = useState(() => readOff(user));
  const setOff = (v: BusyOff[]) => { const ok = writeOff(user, v); if (ok) setOffState(v); return ok; };
  const alarms = q.isSuccess ? withOff(busyAlarms(q.data), off, kstDate()) : [];
  const spans = [...new Set([...alarms].sort((a, b) => a.days[0].date.localeCompare(b.days[0].date)).map(when))];
  const [open, setOpen] = useState<BusyAlarm | "new" | null>(null);
  return (
    <>
      <Head title="바쁜 시간" sub="AI가 이 시간을 빼고 상담 후보를 골라요" right={<button type="button" className="btn pri sm" style={{ marginRight: 4 }} onClick={() => setOpen("new")}>+ 추가</button>} />
      <main className="main">
        {q.isError && <LoadFail title="바쁜 시간을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {q.isSuccess && !alarms.length && <OnState title="설정해 둔 바쁜 시간이 없어요" />}
        {/* 같은 날짜는 제목으로 한 번만 쓰고, 줄에는 시간과 종류만 */}
        {spans.map((span) => (
          <Group key={span} title={span}>
            <section className="card flush"><div className="list">
              {alarms.filter((a) => when(a) === span).map((a) => (
                <div key={a.key} className="li">
                  <button type="button" className="f1" aria-label={`${a.start} ~ ${a.end} ${BUSY_LABEL[a.kind]} 고치기`} style={{ display: "flex", alignItems: "baseline", gap: 8, minHeight: 44, padding: "10px 0", border: 0, background: "none", textAlign: "left" }} onClick={() => setOpen(a)}>
                    <span className="num" style={isOff(a) ? { ...TIME, color: "var(--ink2)", fontWeight: 500 } : TIME}>{a.start} ~ {a.end}</span>
                    <span className="m">{BUSY_LABEL[a.kind]}</span>
                  </button>
                  <BusySwitch alarm={a} off={off} setOff={setOff} />
                </div>
              ))}
            </div></section>
          </Group>
        ))}
        {alarms.some(isOff) && <p className="cap" style={{ margin: "0 2px" }}>꺼 둔 시간은 이 기기에서만 보여요</p>}
        {mem.isError && <LoadFailLine text="상담 받는 시간을 불러오지 못했어요" onRetry={() => void mem.refetch()} />}
        {hours && (
          <Group title="상담 받는 시간">
            <section className="card flush" aria-label="상담 받는 시간"><div className="list">
              <div className="li" style={{ flexWrap: "wrap" }}>
                <span className="f1 num" style={TIME}>{hoursText(hours) ?? hours.content}</span>
                <RuleSwitch m={hours} label="상담 받는 시간 규칙 쓰기" />
              </div>
            </div></section>
            <p className="cap" style={{ margin: "8px 2px 0" }}>{inUse(hours) ? "지금은 끄면 다시 켤 수 없어요" : "꺼진 규칙은 아직 다시 켤 수 없어요"}</p>
          </Group>
        )}
      </main>
      {open && <BusySheet alarm={open === "new" ? null : open} off={off} setOff={setOff} onClose={() => setOpen(null)} />}
    </>
  );
}
