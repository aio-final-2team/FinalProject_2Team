/* 캔버스 v2 아트보드 V2T07Check (선생님 알림장 확인) 를 그대로 옮긴 화면. 12/18 성주: 캔버스에 최대한 맞추기, 데이터는 나중에 연결 */

import { useState } from "react";
import { Link } from "react-router";

export default function V2T07Check() {
  /* 12/18 벤치마킹(토스·Things 오늘 목록): 확인할 아이만 카드로, 하나 끝낼 때마다 남은 수가 줄고 다 끝나면 보내기가 열린다 */
  const [ok, setOk] = useState(false);
  return (
    <>

<header className="hd"><div className="f1"><h1>오늘 알림장</h1><p className="sub num">별빛반 20명 · 17:00까지 보내요</p></div><div className="acts"></div></header><main className="main bb">
<div className="steps" aria-label="알림장 단계"><span className="fill" style={{width: "60%"}}></span><div className="d"><i><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg></i>자료</div><div className="d"><i><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg></i>활동</div><div className="d"><i><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg></i>초안</div><div className="c"><i></i>확인</div><div className=""><i></i>보냄</div></div>
<section className="card" style={{backgroundColor: "transparent", backgroundImage: "none"}}><p className="ai"><img src="/v2/on.svg" alt="" /><span><b>알림장 AI</b> <span className="to">→ 선생님</span><br />초안 20건을 오늘 기록과 대조했어요.</span></p>
<div className="three"></div></section>
<p className="cap" style={{ fontWeight: 700 }}>{ok ? "확인할 아이를 모두 봤어요" : "확인할 아이 1명 남았어요"}</p>
{ok ? <section className="card tight"><div className="row"><span className="av sm">하</span><p className="hl f1">하늘</p><span className="s-ok" style={{fontSize: "13px"}}>확인 끝</span></div><p className="fn">보호자 요청 줄을 "감기 시럽 3ml를 점심 먹은 뒤 먹였어요."로 바꿨어요.</p></section> : <section className="card"><div className="sh"><div className="row"><span className="av sm">하</span><p className="hl">하늘</p></div><span className="s-now" style={{fontSize: "13px"}}>확인 필요</span></div>
<div className="col" style={{gap: "6px"}}><div className="chips"><span className="chip">반 활동</span></div><p className="bd15">바깥놀이에서 낙엽을 모아 크기 순서대로 늘어놓았어요.</p></div>
<div className="col" style={{gap: "6px", borderTop: ".5px solid var(--sep)", paddingTop: "10px"}}><div className="chips"><span className="chip">관찰 기록</span></div><p className="bd15">가장 작은 잎에 "아기 잎"이라고 이름 붙였어요.</p></div>
<div className="col" style={{gap: "6px", borderTop: ".5px solid var(--sep)", paddingTop: "10px"}}><div className="chips"><span className="chip">보호자 요청</span></div><p className="bd15">감기 시럽 3ml를 점심 먹은 뒤 먹일 예정이에요.</p>
<p className="ai" style={{padding: "8px 10px", fontSize: "13px"}}><span><b>알림장 AI</b> · 12:04 투약 완료 기록이 있어요</span></p></div>
<div className="row"><span className="btn gray f1"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20h9" /><path d="M16.38 3.62a1 1 0 0 1 3 3L7.37 18.64a2 2 0 0 1-.86.5l-2.87.84a.5.5 0 0 1-.62-.62l.84-2.87a2 2 0 0 1 .5-.86z" /></svg>고치기</span><button type="button" className="btn f1" onClick={() => setOk(true)}>"먹였어요"로 바꾸기</button></div></section>}
</main>
<div className="bbar"><p className="why">{ok ? "20명 모두 보낼 수 있어요" : "하늘이 확인이 남아 있어 아직 보낼 수 없어요"}</p>{ok ? <Link to="/teacher/notes/send" className="b1">20명에게 보내기</Link> : <span className="b1 off">20명에게 보내기</span>}</div><span className="hbar"></span>

    </>
  );
}
