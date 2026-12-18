import { useState } from "react";
import { Link } from "react-router";
import { Chev } from "./Icons";
import { Face, useKidPhotos } from "./media";

/**
 * 받은함(v2). 12/18 성주: 한 줄 = 아이 이름 · 종류(문의/상담/민원) · 요약 · 처리 일정 + 상태 하나, 오른쪽 '>'.
 * 기한·보낸 분은 쓰지 않는다. 들어가면 답변 AI가 안내한다(받은함 안 화면). 목데이터.
 */
type Kind = "문의" | "상담" | "민원";
type Item = { id: string; child: string; kind: Kind; summary: string; when: string; status: string; tone: "now" | "ok" | "wait" | "done"; urgent?: boolean };
const DATA: Record<"need" | "doing" | "done", Item[]> = {
  need: [
    { id: "k1", child: "건우", kind: "민원", summary: "무릎 다친 일 설명 요청", when: "오늘 하원 전 연락", status: "확인 필요", tone: "now", urgent: true },
    { id: "k2", child: "하윤", kind: "문의", summary: "내일 준비물", when: "오늘 17:00 전 답장", status: "확인 필요", tone: "now" },
    { id: "k5", child: "서아", kind: "상담", summary: "낮잠 습관 상담 신청", when: "상담 시간 정하기", status: "확인 필요", tone: "now" },
  ],
  doing: [
    { id: "k3", child: "서준", kind: "상담", summary: "친구 관계 이야기", when: "오늘 16:00 화상 상담", status: "확정", tone: "ok" },
    { id: "k4", child: "지호", kind: "문의", summary: "낮잠 이불 교체", when: "내일 등원 때 전달", status: "진행 중", tone: "wait" },
  ],
  done: [
    { id: "k6", child: "도윤", kind: "문의", summary: "체육복 입고 등원하는 날", when: "어제 18:10 답장함", status: "끝남", tone: "done" },
    { id: "k7", child: "아린", kind: "상담", summary: "편식 상담", when: "12월 9일 상담함", status: "끝남", tone: "done" },
  ],
};
const TABS = [
  { k: "need" as const, label: "확인 필요" },
  { k: "doing" as const, label: "진행 중" },
  { k: "done" as const, label: "끝남" },
];
const TONE = { now: { color: "var(--blue)" }, ok: { color: "var(--ok)" }, wait: { color: "var(--ink2)" }, done: { color: "var(--ink3)" } };

export default function InboxV2() {
  const [tab, setTab] = useState<"need" | "doing" | "done">("need");
  const list = DATA[tab];
  const photoOf = useKidPhotos();
  return (
    <>
      <header className="hd"><div className="f1"><h1>받은함</h1><p className="sub">보호자 문의 · 상담 · 민원</p></div></header>
      <div className="under" role="tablist">
        {TABS.map((t) => (
          <button key={t.k} type="button" role="tab" aria-selected={tab === t.k} className={tab === t.k ? "on" : ""} onClick={() => setTab(t.k)}>
            {t.label} <b className="num">{DATA[t.k].length}</b>
          </button>
        ))}
      </div>
      <main className="main" style={{ paddingTop: 14 }}>
        <section className="card flush"><div className="list">
          {list.map((i) => (
            <Link key={i.id} to={`/teacher/inbox/${i.id}`} className="li" style={{ alignItems: "flex-start", paddingBlock: 12 }}>
              <span style={{ marginTop: 2 }}><Face name={i.child} photo={photoOf(i.child)} /></span>
              <div className="f1" style={{ minWidth: 0 }}>
                <p className="t" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  {i.child}
                  <span className="chip" style={i.kind === "민원" ? { background: "#FDECEC", color: "#B42318" } : i.kind === "상담" ? { background: "var(--lav-tint)", color: "var(--lav)" } : undefined}>{i.kind}</span>
                </p>
                <p className="m" style={{ color: "var(--ink)", fontSize: 14, marginTop: 4 }}>{i.summary}</p>
                <p className="m num" style={{ marginTop: 2 }}>{i.when}</p>
              </div>
              <span style={{ fontSize: 13, fontWeight: 700, whiteSpace: "nowrap", marginTop: 3, ...TONE[i.tone] }}>{i.status}</span>
              <span className="chev" style={{ marginTop: 2 }}><Chev /></span>
            </Link>
          ))}
        </div></section>
        {tab === "need" && (
          <details className="card">
            <summary className="sh" style={{ listStyle: "none", cursor: "pointer" }}><h2 style={{ fontSize: 15, color: "var(--ink2)" }}>답변 AI가 바로 답한 문의 2</h2><span className="chev"><Chev /></span></summary>
            <div className="list">
              <Row child="수아" summary="12월 원 일정" />
              <Row child="이안" summary="이번 주 식단" />
            </div>
            <p className="cap">원 자료로 답한 문의예요. 선생님 확인 없이 갔어요.</p>
          </details>
        )}
      </main>
    </>
  );
}

function Row({ child, summary }: { child: string; summary: string }) {
  return (
    <div className="li"><div className="f1"><p className="t" style={{ display: "flex", gap: 6, alignItems: "center" }}>{child}<span className="chip">문의</span></p><p className="m">{summary}</p></div><span style={{ fontSize: 13, fontWeight: 700, color: "var(--ink3)" }}>끝남</span></div>
  );
}
