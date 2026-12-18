import { useState } from "react";
import { Link } from "react-router";
import { Back, Check, Chev } from "./Icons";
import { NOW, setLive, useLive } from "./state";

/**
 * 오늘 케어(v2 모양). 흐름은 팀 프로토타입(프로토타입_1211/app src.html tCare) 그대로:
 * 지금 챙길 일 · 다음 예정 → 줄을 누르면 아래 시트(보호자 원문, 내용, 반려·완료) → 완료하면 '마친 일'로 옮겨 간다.
 * 상담은 받은함의 상담 카드로 간다. 목데이터라 서버에는 보내지 않는다.
 */
type Item = { id: "med" | "pick" | "consult" | "done1"; time: string; title: string; detail: string; };
const ITEMS: Item[] = [
  { id: "med", time: "12:00", title: "하늘 · 투약", detail: "점심 식사 뒤 · 보호자 요청" },
  { id: "consult", time: "16:00", title: "서준 · 화상 상담", detail: "친구 관계 이야기" },
  { id: "pick", time: "16:05", title: "지아 · 하원 인계", detail: "할머니가 데리러 와요." },
];
const mins = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3));

export default function CareV2() {
  const live = useLive();
  const [sheet, setSheet] = useState<null | "med" | "pick">(null);
  const [reject, setReject] = useState(false);
  const doneAt = (id: Item["id"]) => (id === "med" ? live.medDoneAt : id === "pick" ? live.pickDoneAt : null);
  const rejected = (id: Item["id"]) => (id === "med" ? live.medRejected : id === "pick" ? live.pickRejected : false);
  const open = ITEMS.filter((i) => !doneAt(i.id) && !rejected(i.id));
  const due = open.filter((i) => mins(i.time) - mins(NOW) <= 10);
  const next = open.filter((i) => mins(i.time) - mins(NOW) > 10);
  const finished = [
    { time: "09:10", title: "은우 · 투약", what: "투약 완료" },
    ...ITEMS.filter((i) => doneAt(i.id) || rejected(i.id)).map((i) => ({ time: doneAt(i.id) ?? i.time, title: i.title, what: rejected(i.id) ? "반려함" : i.id === "med" ? "투약 완료" : "인계 완료" })),
  ];
  const row = (i: Item) => {
    const inner = (
      <>
        <span className="num s-now" style={{ width: 56, fontSize: 15 }}>{i.time}</span>
        <div className="f1"><p className="t">{i.title}</p><p className="m">{i.detail}</p></div>
        <span className="chev"><Chev /></span>
      </>
    );
    return i.id === "consult" ? (
      <Link key={i.id} to="/teacher/inbox" className="li">{inner}</Link>
    ) : (
      <button key={i.id} type="button" className="li" style={{ textAlign: "left", width: "100%" }} onClick={() => { setReject(false); setSheet(i.id as "med" | "pick"); }}>{inner}</button>
    );
  };
  const group = (title: string, items: Item[]) =>
    items.length > 0 && (
      <section>
        <p className="cap" style={{ fontWeight: 700, color: "var(--ink2)", margin: "4px 2px 8px" }}>{title}</p>
        <div className="card flush"><div className="list">{items.map(row)}</div></div>
      </section>
    );
  const close = () => setSheet(null);
  return (
    <>
      <header className="hd"><div className="f1"><Link to="/teacher/home" className="back"><Back />뒤로</Link><h1>오늘 케어</h1><p className="sub">투약 · 하원 · 상담</p></div></header>
      <main className="main">
        {group("지금 챙길 일", due)}
        {group("다음 예정", next)}
        {open.length === 0 && <p className="cap">남은 돌봄 일정이 없어요.</p>}
        <details className="card">
          <summary className="sh" style={{ listStyle: "none", cursor: "pointer" }}><h2 style={{ fontSize: 16, color: "var(--ink2)" }}>마친 일 {finished.length}건</h2><span className="chev"><Chev /></span></summary>
          <div className="list">
            {finished.map((f) => (
              <div key={f.title + f.time} className="li"><span className="ibx ok"><Check /></span><div className="f1"><p className="t">{f.title}</p><p className="m num">{f.time} · {f.what}</p></div></div>
            ))}
          </div>
        </details>
      </main>
      {sheet && (
        <>
          <div className="scrim" onClick={close} />
          <div className="sheet" role="dialog" aria-label={sheet === "med" ? "투약 완료 기록" : "하원 인계"}>
            <span className="grab" />
            {sheet === "med" ? (
              <>
                <span className="chip blue num" style={{ alignSelf: "flex-start" }}>12:00 투약 · 10분 남음</span>
                <div className="row" style={{ gap: 12 }}><span className="av">하</span><p className="hl dp" style={{ fontSize: 19 }}>하늘 · 감기 시럽 3ml</p></div>
                <p className="cap">"점심 먹고 감기 시럽 3ml 먹여 주세요. 가방 앞주머니에 있어요." · 보호자 원문 07:48</p>
                <Facts rows={[["약", "감기 시럽"], ["양", "3ml"], ["시간", "점심 먹은 뒤"]]} />
                <p className="cap">08:05 확인함 · 보호자에게 확인 알림이 갔어요</p>
                {reject ? <RejectBox kind="med" onCancel={() => setReject(false)} onDone={() => { setLive({ medRejected: true }); close(); }} /> : (
                  <>
                    <p className="cap">실제로 먹인 뒤에 눌러 주세요. 누르면 보호자에게 완료 알림이 가요.</p>
                    <div className="row" style={{ gap: 8 }}><button type="button" className="btn gray" style={{ height: 52, flex: 1 }} onClick={() => setReject(true)}>반려</button><button type="button" className="b1" style={{ flex: 2 }} onClick={() => { setLive({ medDoneAt: "12:04" }); close(); }}>투약 완료 기록</button></div>
                  </>
                )}
              </>
            ) : (
              <>
                <span className="chip blue num" style={{ alignSelf: "flex-start" }}>16:05 하원 인계</span>
                <div className="row" style={{ gap: 12 }}><span className="av">지</span><p className="hl dp" style={{ fontSize: 19 }}>지아 · 할머니와 하원</p></div>
                <p className="cap">"오늘은 할머니가 16:05에 데리러 가요." · 보호자 원문 08:10</p>
                <Facts rows={[["데리러 오는 분", "할머니"], ["희망 시각", "16:05"]]} />
                <p className="cap">08:52 확인함 · 보호자에게 확인 알림이 갔어요</p>
                {reject ? <RejectBox kind="pick" onCancel={() => setReject(false)} onDone={() => { setLive({ pickRejected: true }); close(); }} /> : (
                  <>
                    <p className="cap">아이를 인계한 뒤에 눌러 주세요. 누르면 보호자에게 완료 알림이 가요.</p>
                    <div className="row" style={{ gap: 8 }}><button type="button" className="btn gray" style={{ height: 52, flex: 1 }} onClick={() => setReject(true)}>반려</button><button type="button" className="b1" style={{ flex: 2 }} onClick={() => { setLive({ pickDoneAt: "16:07" }); close(); }}>인계했어요</button></div>
                  </>
                )}
              </>
            )}
          </div>
        </>
      )}
    </>
  );
}

function Facts({ rows }: { rows: [string, string][] }) {
  return (
    <div style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "8px 18px", padding: "12px 14px", borderRadius: 14, background: "var(--fill)", fontSize: 15 }}>
      {rows.map(([a, b]) => [<span key={a} className="cap">{a}</span>, <b key={a + "v"}>{b}</b>])}
    </div>
  );
}

function RejectBox({ kind, onCancel, onDone }: { kind: "med" | "pick"; onCancel: () => void; onDone: () => void }) {
  const [why, setWhy] = useState("");
  return (
    <>
      <p className="cap" style={{ fontWeight: 600 }}>반려 사유 · 보호자에게 그대로 전해져요</p>
      <textarea className="field" style={{ minHeight: 84, padding: 12, borderRadius: 12, background: "var(--card)", boxShadow: "inset 0 0 0 1px var(--sep)", font: "inherit" }} placeholder={kind === "med" ? "예: 약 이름이 가방에 적혀 있지 않아 먹이지 못했어요" : "예: 등록된 분이 아니어서 원에 먼저 연락 부탁드려요"} value={why} onChange={(e) => setWhy(e.target.value)} />
      <div className="row" style={{ gap: 8 }}><button type="button" className="btn gray" style={{ height: 52, flex: 1 }} onClick={onCancel}>취소</button><button type="button" className={`b1${why.trim() ? "" : " off"}`} style={{ flex: 2 }} disabled={!why.trim()} onClick={onDone}>반려하기</button></div>
    </>
  );
}
