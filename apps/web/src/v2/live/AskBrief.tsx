import { AGENT } from "@/domain/agentNames";
import { useState } from "react";
import { Link } from "react-router";
import { useQueries, useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { usePhotoUrl } from "@/api/feed";
import { Chev } from "./Icons";
import { EditField, EvidenceChips, Face, thisWeek, useClassId, useKids, type Evidence } from "./media";

/**
 * AI에게 묻기 첫 말: 각 AI가 준비해 둔 일을 먼저 볼 순서대로 한 줄씩(12/18 성주: 카드 대신 목록, 한 번에 하나만 펼침).
 * 순서: 긴급 → 답장 초안 → 알림장 확인 → 얼굴 확인 → 날짜 다른 일정. 긴급은 펼치지 않고 받은함 글로 간다.
 * 처리 버튼은 지금 화면들이 쓰는 팀 API 그대로(카드 decisions, 알림장 PATCH resolved_checks·confirm, 얼굴 PATCH). 보내기·확정은 선생님이 눌러야만.
 */
type CardItem = { id: string; is_urgent?: boolean; child_name: string; title: string; version: number };
type Note = { id: string; child_id: string; status: string; version: number; open_checks: { id: string; problem: string; action?: string | null; sentence?: string | null }[] };
type Review = { id: string; photo_id: string; decision: string; candidates: { child_id: string; percent: number }[] };
type Cal = { date: string; title: string; conflict?: boolean; conflict_dates?: string[]; sources?: { document_title: string }[] };
type Row = { key: string; label: string; where: string; urgent?: boolean; to?: string; body?: React.ReactNode };

const md = (d: string) => `${Number(d.slice(5, 7))}/${Number(d.slice(8))}`;

export function AskBrief() {
  const cls = useClassId();
  const { today } = thisWeek();
  const kids = useKids();
  const name = (id?: string) => kids.data?.find((k) => k.id === id)?.display_name ?? "";
  const [open, setOpen] = useState<string | null>(null);
  const [done, setDone] = useState<Record<string, true>>({});
  const finish = (k: string) => { setDone((v) => ({ ...v, [k]: true })); setOpen(null); };
  /* 31일이 없는 달에 31일을 보내면 서버가 거절한다. 그 달의 마지막 날을 구한다 */
  const monthEnd = new Date(Date.UTC(+today.slice(0, 4), +today.slice(5, 7), 0)).toISOString().slice(0, 10);
  const [cards, notes, photos, cal] = useQueries({
    queries: [
      { queryKey: ["brief-cards"], queryFn: () => api<{ items: CardItem[] }>("/api/v1/cards?filter=needs_review&size=100").then((r) => r.items) },
      { queryKey: ["brief-notes", cls, today], queryFn: () => api<{ items: Note[] }>(`/api/v1/daily-notes?date=${today}&classroom_id=${cls}&size=100`).then((r) => r.items.filter((n) => n.status === "needs_check" && n.open_checks.length)) },
      { queryKey: ["brief-photos", cls, today], queryFn: () => api<{ items: { id: string; file_url: string }[]; review: Review[] }>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${today}`) },
      { queryKey: ["brief-cal", today.slice(0, 7)], queryFn: () => api<{ items: Cal[] }>(`/api/v1/calendar?from=${today.slice(0, 8)}01&to=${monthEnd}`).then((r) => r.items.filter((e) => e.conflict)) },
    ],
  });
  const faces = (photos.data?.review ?? []).filter((r) => r.decision === "ambiguous" && !done[`face-${r.id}`]);
  const rows: Row[] = [
    ...(cards.data ?? []).filter((c) => c.is_urgent).map((c) => ({ key: `u-${c.id}`, label: `${c.child_name} · ${c.title}`, where: "받은함", urgent: true, to: `/teacher/inbox/${c.id}` })),
    ...(cards.data ?? []).filter((c) => !c.is_urgent).map((c) => ({ key: `c-${c.id}`, label: `${c.child_name} · ${c.title}`, where: "답장 초안", body: <ReplyBody id={c.id} onDone={() => finish(`c-${c.id}`)} /> })),
    ...(notes.data ?? []).map((n) => ({ key: `n-${n.id}`, label: `${name(n.child_id)} · 알림장 확인`, where: "알림장", body: <NoteBody note={n} onDone={() => finish(`n-${n.id}`)} /> })),
    ...(faces.length ? [{ key: "faces", label: `얼굴 ${faces.length}개 확인`, where: "사진", body: <FaceBody review={faces[0]} file={photos.data?.items.find((p) => p.id === faces[0].photo_id)?.file_url ?? ""} name={name} photo={(id) => kids.data?.find((k) => k.id === id)?.profile_photo} kids={(kids.data ?? []).map((k) => k.id)} onDone={() => setDone((v) => ({ ...v, [`face-${faces[0].id}`]: true }))} /> }] : []),
    ...[...new Map((cal.data ?? []).map((e) => [e.title, e])).values()].map((e) => ({ key: `cal-${e.title}`, label: `${e.title} 날짜 다름`, where: "원 일정", body: <CalBody e={e} all={(cal.data ?? []).filter((x) => x.title === e.title)} /> })),
  ].filter((r) => !done[r.key]);
  const loading = cards.isLoading || notes.isLoading;
  return (
    <div className="row" style={{ gap: 8, alignItems: "flex-start", width: "100%", minWidth: 0 }}>
      <img src="/v2/on.svg" alt="" style={{ width: 28, height: 28, marginTop: 2, flex: "none" }} />
      <div className="bub ans" style={{ maxWidth: "100%", flex: 1, minWidth: 0, display: "flex", flexDirection: "column", gap: 4 }}>
        <span>{loading ? "확인할 일을 모으는 중이에요…" : rows.length ? "먼저 볼 순서대로 정리했어요." : "지금 확인할 일은 없어요."}</span>
        {rows.map((r, i) => {
          const on = open === r.key;
          const head = (
            <>
              <span className="num" style={{ width: 16, fontSize: 13, fontWeight: 800, color: "var(--blue)" }}>{i + 1}</span>
              {r.urgent && <span style={{ background: "#FF8086", color: "var(--navy)", borderRadius: 999, padding: "1px 7px", fontSize: 11, fontWeight: 800 }}>긴급</span>}
              <span style={{ flex: 1, minWidth: 0, fontWeight: on ? 700 : 500, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.label}</span>
              <span style={{ fontSize: 12, color: "var(--ink3)", display: "flex", alignItems: "center", gap: 3, flex: "none" }}>{r.where}<span style={{ display: "inline-flex", transform: r.to ? "none" : on ? "rotate(-90deg)" : "rotate(90deg)", width: 10 }}><Chev /></span></span>
            </>
          );
          const st = { display: "flex", alignItems: "center", gap: 8, padding: "9px 0", borderTop: i ? ".5px solid var(--sep)" : 0, width: "100%", textAlign: "left" as const, fontSize: 14 };
          return (
            <div key={r.key}>
              {r.to ? <Link to={r.to} style={st}>{head}</Link> : <button type="button" style={st} aria-expanded={on} onClick={() => setOpen(on ? null : r.key)}>{head}</button>}
              {on && <div style={{ background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)", borderRadius: 12, padding: 10, display: "flex", flexDirection: "column", gap: 8, margin: "2px 0 6px" }}>{r.body}</div>}
            </div>
          );
        })}
      </div>
    </div>
  );
}

const Btns = ({ left, right }: { left: React.ReactNode; right: React.ReactNode }) => <div className="row" style={{ gap: 6 }}>{left}{right}</div>;
const sm = { height: 36, fontSize: 13, borderRadius: 10, whiteSpace: "nowrap" as const };
const smg = { ...sm, background: "var(--card)" }; /* 펼친 칸 바탕(--fill) 위에서 보조 버튼이 묻히지 않게 */

function ReplyBody({ id, onDone }: { id: string; onDone: () => void }) {
  const q = useQuery({ queryKey: ["v2-card", id], queryFn: () => api<{ card: { version: number; draft: { text?: string } }; evidence: Evidence[] }>(`/api/v1/cards/${id}`) });
  const [edit, setEdit] = useState<string | null>(null);
  const d = q.data;
  if (!d) return <p className="fn">초안을 불러오는 중이에요…</p>;
  const send = async () => {
    await api(`/api/v1/cards/${id}/decisions`, { method: "POST", body: JSON.stringify({ version: d.card.version, decision: edit !== null ? "edit_approve" : "approve", ...(edit !== null ? { edited_content: { text: edit } } : {}) }) });
    onDone();
  };
  return (
    <>
      {edit === null ? <p style={{ fontSize: 13, lineHeight: 1.55 }}>{d.card.draft.text}</p> : <EditField label="답장" max={2000} small value={edit} onChange={setEdit} />}
      <EvidenceChips items={d.evidence} />
      <Btns left={edit === null ? <button type="button" className="btn gray f1" style={smg} onClick={() => setEdit(d.card.draft.text ?? "")}>고치기</button> : <button type="button" className="btn gray f1" style={smg} onClick={() => setEdit(null)}>취소</button>}
        right={<button type="button" className="btn pri" style={{ ...sm, flex: 2 }} onClick={send}>{edit !== null ? "고친 대로 보내기" : "이대로 보내기"}</button>} />
    </>
  );
}

function NoteBody({ note, onDone }: { note: Note; onDone: () => void }) {
  const c = note.open_checks[0];
  const fix = async () => {
    await api(`/api/v1/daily-notes/${note.id}`, { method: "PATCH", body: JSON.stringify({ version: note.version, resolved_checks: note.open_checks.map((x) => x.id), confirm: true }) });
    onDone();
  };
  return (
    <>
      <p style={{ fontSize: 13, lineHeight: 1.55 }}>{c.problem}</p>
      {c.sentence && <p style={{ fontSize: 13, lineHeight: 1.55, background: "var(--card)", borderRadius: 8, padding: 8 }}>{c.sentence}</p>}
      <Btns left={<Link to="/teacher/notes/check" className="btn gray f1" style={smg}>고치기</Link>} right={<button type="button" className="btn pri" style={{ ...sm, flex: 2 }} onClick={fix}>{c.action ?? "확인했어요"}</button>} />
    </>
  );
}

function FaceBody({ review, file, name, photo, kids, onDone }: { review: Review; file: string; name: (id?: string) => string; photo: (id?: string) => React.ComponentProps<typeof Face>["photo"]; kids: string[]; onDone: () => void }) {
  const img = usePhotoUrl(file);
  const [other, setOther] = useState(false);
  const assign = async (child: string | null) => {
    await api(`/api/v1/class-photos/${review.photo_id}/faces/${review.id}`, { method: "PATCH", body: JSON.stringify({ child_id: child }) });
    setOther(false);
    onDone();
  };
  const pick = other ? kids.filter((k) => !review.candidates.some((c) => c.child_id === k)) : review.candidates.map((c) => c.child_id);
  return (
    <>
      {img.data ? <img src={img.data} alt="확인할 얼굴이 있는 사진" className="pic sm" /> : <span className="pic sm" />}
      <p className="fn">누구인지 확실하지 않아서 붙이지 않았어요.</p>
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
        {pick.map((id) => (
          <button key={id} type="button" onClick={() => assign(id)} style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 3, width: 52 }}>
            <Face name={name(id)} photo={photo(id)} size={40} />
            <span style={{ fontSize: 12 }}>{name(id)}</span>
          </button>
        ))}
      </div>
      <Btns left={<button type="button" className="btn gray f1" style={smg} onClick={() => assign(null)}>우리 반 아이 아니에요</button>} right={<button type="button" className="btn gray f1" style={smg} onClick={() => setOther((v) => !v)}>{other ? "후보만 보기" : "다른 아이"}</button>} />
    </>
  );
}

function CalBody({ all }: { e: Cal; all: Cal[] }) {
  return (
    <>
      {all.map((x) => <p key={x.date} style={{ fontSize: 13 }}><b className="num">{md(x.date)}</b> · {(x.sources ?? []).map((s) => s.document_title).join(", ")}</p>)}
      <p className="fn">{AGENT.schedule}가 한쪽으로 정하지 않았어요. 원에 확인해 주세요.</p>
      <Link to="/teacher/calendar" className="btn gray" style={smg}>원 일정에서 보기</Link>
    </>
  );
}
