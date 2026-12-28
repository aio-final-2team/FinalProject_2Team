import { useEffect, useRef, useState } from "react";
import { useAudience, useAudienceActions, type Audience, type AudienceTarget } from "@/api/documents";
import { Fail } from "./OnState";

/**
 * 안내문 문장별 대상 확인(장부 Y-430). 한 조각에 여러 반의 말이 섞여 있어서 대상은 문장마다 붙는다.
 * AI가 제안한 대상을 선생님·원장이 확인하거나 고치고, 확인한 것만 학부모 질문 답에 쓰인다. 대상을 안 정한 문장은 지금처럼 그대로 쓰인다.
 */
const label = (t: AudienceTarget, a: Audience) =>
  t.kind === "all" ? "원 전체" : t.kind === "age" ? (t.ages ?? []).map((n) => `만 ${n}세 반`).join("·")
    : (t.classroom_ids ?? []).map((id) => a.classrooms.find((c) => c.id === id)?.name ?? "반").join("·");
/* 표 칸 안 줄바꿈(`<br>`)은 화면에서만 줄로 보인다. 저장·비교하는 문장 글은 그대로다 */
const shown = (t: string) => t.replace(/<br\s*\/?>/gi, "\n");
const same = (x: AudienceTarget | null, y: AudienceTarget | null) => JSON.stringify(x) === JSON.stringify(y);
const OPTIONS: { v: string; t: AudienceTarget | null; name: string }[] = [
  { v: "none", t: null, name: "정해지지 않음" }, { v: "all", t: { kind: "all" }, name: "원 전체" },
  ...[3, 4, 5].map((n) => ({ v: `age${n}`, t: { kind: "age", ages: [n] } as AudienceTarget, name: `만 ${n}세 반` })),
];

/* 조각 원문을 줄·문장 단위로 나눈다(서버가 받는 단위와 같다: 한 줄 전체 또는 마침표로 끝나는 문장) */
const units = (content: string) =>
  content.split("\n").map((l) => l.replace(/^\s*(?:[-*•]\s+|\d+[.)]\s+)/, "").trim()).filter((l) => l && !l.startsWith("#") && !/^\|[\s:|-]+\|?$/.test(l))
    .flatMap((l) => (l.startsWith("|") ? [l] : l.split(/(?<=[.!?。])\s+/).filter(Boolean)));

export default function AudienceCard({ id, classroomIds = [], autoSuggest = false, onClose }: { id: string; classroomIds?: string[]; autoSuggest?: boolean; onClose?: () => void }) {
  const q = useAudience(id);
  const { suggest, save } = useAudienceActions(id);
  const asked = useRef(false);
  const [more, setMore] = useState(false);
  const a = q.data;
  useEffect(() => {
    if (autoSuggest && a && !asked.current && a.confirmed_count === 0 && a.proposed_count === 0) { asked.current = true; suggest.mutate(); }
  }, [autoSuggest, a]); // eslint-disable-line react-hooks/exhaustive-deps
  if (q.isError) return null; /* 이 계정으로 확인할 수 없는 자료(원 전체는 원장만)면 카드를 안 보인다 */
  if (!a) return null;
  const lines = a.chunks.flatMap((c) => c.lines.map((l) => ({ ...l, i: c.chunk_index })));
  const open = lines.filter((l) => l.proposed && !l.confirmed);
  /* 반 자료는 그 자료가 닿는 반만 대상으로 고를 수 있다(서버 audience.confirm) */
  const rooms = a.classrooms.filter((c) => !classroomIds.length || classroomIds.includes(c.id)).map((c) => ({ v: c.id, t: { kind: "classrooms", classroom_ids: [c.id] } as AudienceTarget, name: c.name }));
  const optionsFor = (l: (typeof lines)[number]) => {
    const all = [...OPTIONS, ...rooms];
    /* 여러 반을 묶은 확인값처럼 고르기 목록에 없는 값은 그대로 한 칸 보여 준다(없으면 '정해지지 않음'으로 잘못 보인다) */
    return l.confirmed && !all.some((o) => same(o.t, l.confirmed)) ? [...all, { v: "cur", t: l.confirmed, name: label(l.confirmed, a) }] : all;
  };
  const choose = (l: (typeof lines)[number], v: string) => {
    const t = optionsFor(l).find((o) => o.v === v)?.t ?? null;
    save.mutate([{ chunk_index: l.i, text: l.text, target: t }]);
  };
  /* AI가 제안하지 않은 문장도 선생님이 직접 골라 대상을 정할 수 있다 */
  const listed = new Set(lines.map((l) => `${l.i}|${l.text}`));
  const others = a.chunks.flatMap((c) => units(c.content).filter((t) => !listed.has(`${c.chunk_index}|${t}`)).map((t) => ({ i: c.chunk_index, text: t })));
  const pick = (o: { i: number; text: string }, v: string) => {
    const t = [...OPTIONS, ...rooms].find((x) => x.v === v)?.t ?? null;
    if (t) save.mutate([{ chunk_index: o.i, text: o.text, target: t }]);
  };
  return (
    <section className="card" aria-label="안내 대상 확인" style={{ gap: 12 }}>
      <div>
        <p className="t" style={{ fontWeight: 700 }}>이 안내는 누구에게 해당하나요?</p>
        <p className="cap">한 안내문 안에 반마다 다른 말이 섞여 있으면, 문장마다 대상을 확인해 두면 AI가 짐작하지 않아요. 확인한 것만 답에 쓰여요.</p>
      </div>
      {a.reconfirm_needed && <p role="alert" className="cap" style={{ color: "var(--danger)", fontWeight: 700 }}>새 판이라 이전 확인이 이어지지 않아요. 다시 확인해 주세요.</p>}
      {suggest.isError && <Fail>AI 제안을 받지 못했어요. 다시 눌러 주세요.</Fail>}
      {save.isError && <Fail>저장하지 못했어요. 다시 눌러 주세요.</Fail>}
      {!lines.length && <p className="m">{suggest.isPending ? "AI가 대상을 살피는 중이에요" : "대상이 한정된 문장이 아직 없어요. AI에게 살펴 달라고 할 수 있어요."}</p>}
      {lines.map((l) => (
        <div key={`${l.i}|${l.text}`} style={{ display: "grid", gap: 6, paddingTop: 10, borderTop: "1px solid var(--line)" }}>
          <p className="m" style={{ color: "var(--ink)", wordBreak: "keep-all", whiteSpace: "pre-line" }}>{shown(l.text)}</p>
          {l.reason && l.reason !== l.text && <p className="cap" style={{ wordBreak: "keep-all" }}>AI가 본 근거 · {l.reason}</p>}
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
            <span className="cap" style={{ fontWeight: 700, color: l.confirmed ? "var(--ink)" : "var(--blue-ink)" }}>
              {l.confirmed ? `확인했어요 · ${label(l.confirmed, a)}` : l.proposed ? `AI 제안 · ${label(l.proposed, a)} (확인 전)` : "정해지지 않음"}
            </span>
            {l.proposed && !l.confirmed && (
              <button type="button" className="btn pri sm" disabled={save.isPending} onClick={() => save.mutate([{ chunk_index: l.i, text: l.text, target: l.proposed }])}>제안대로 확인</button>
            )}
            <select aria-label="대상 고르기" className="srch" style={{ height: 36, padding: "0 10px", flex: "none" }} disabled={save.isPending}
              value={optionsFor(l).find((o) => same(o.t, l.confirmed))?.v ?? "none"} onChange={(e) => choose(l, e.target.value)}>
              {optionsFor(l).map((o) => <option key={o.v} value={o.v}>{o.name}</option>)}
            </select>
          </div>
        </div>
      ))}
      {more && others.map((o) => (
        <div key={`${o.i}|${o.text}`} style={{ display: "grid", gap: 6, paddingTop: 10, borderTop: "1px solid var(--line)" }}>
          <p className="m" style={{ color: "var(--ink)", wordBreak: "keep-all", whiteSpace: "pre-line" }}>{shown(o.text)}</p>
          <select aria-label="이 문장의 대상 고르기" className="srch" style={{ height: 36, padding: "0 10px", flex: "none", justifySelf: "start" }} disabled={save.isPending}
            value="none" onChange={(e) => pick(o, e.target.value)}>
            {[...OPTIONS, ...rooms].map((x) => <option key={x.v} value={x.v}>{x.v === "none" ? "정해지지 않음" : x.name}</option>)}
          </select>
        </div>
      ))}
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        {others.length > 0 && <button type="button" className="btn gray sm" aria-expanded={more} onClick={() => setMore((v) => !v)}>{more ? "다른 문장 접기" : "다른 문장도 대상 정하기"}</button>}
        <button type="button" className="btn gray sm" disabled={suggest.isPending} onClick={() => suggest.mutate()}>{suggest.isPending ? "살피는 중이에요" : lines.length ? "AI 제안 다시 받기" : "AI에게 대상 제안받기"}</button>
        {open.length > 1 && (
          <button type="button" className="btn pri sm" disabled={save.isPending}
            onClick={() => save.mutate(open.map((l) => ({ chunk_index: l.i, text: l.text, target: l.proposed })))}>제안대로 모두 확인 ({open.length})</button>
        )}
        {onClose && <button type="button" className="btn gray sm" onClick={onClose}>나중에 할게요</button>}
      </div>
    </section>
  );
}
