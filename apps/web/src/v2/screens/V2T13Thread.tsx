/* 캔버스 v2 아트보드 V2T13Thread (선생님 받은함 상세) 를 그대로 옮긴 화면. 12/18 성주: 캔버스에 최대한 맞추기, 데이터는 나중에 연결 */
import { Link } from "react-router";

export default function V2T13Thread() {
  return (
    <>

<header className="hd sm"><div className="f1"><Link to="/teacher/inbox" className="back"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>받은함</Link><h1>하윤 · 문의</h1><p className="sub num">엄마 · 10:12 · 확인 필요</p></div><div className="acts"></div></header><main className="main bb" style={{gap: "10px"}}>
<div className="bub in">내일 준비물이 뭔가요? 체육복 입고 가야 하나요?</div><p className="meta num" style={{marginTop: "-4px"}}>하윤 엄마 · 10:12</p>
<p className="ai"><img src="/v2/on.svg" alt="" /><span><b>답변 AI</b> <span className="to">→ 선생님</span><br />원 일정과 가정통신문에서 답을 찾아 초안을 썼어요.</span></p>
<div className="bub draft"><p className="cap s-ai" style={{marginBottom: "4px"}}>AI 초안 · 고칠 수 있어요</p>내일은 체육 수업이 있어 체육복을 입고 와 주세요. 물통도 함께 챙겨 주세요.</div>
<div className="chips" style={{alignSelf: "flex-end"}}><span className="chip">원 일정 · 12월 12일</span><span className="chip">가정통신문 12월 2주</span></div>
<section className="card tight" style={{marginTop: "4px"}}><p className="fn" style={{fontWeight: "700"}}>처리 기록</p>
</section>
</main>
<div className="bbar"><div className="row"><span className="btn gray" style={{height: "52px", flex: "none", padding: "0 18px"}}><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20h9" /><path d="M16.38 3.62a1 1 0 0 1 3 3L7.37 18.64a2 2 0 0 1-.86.5l-2.87.84a.5.5 0 0 1-.62-.62l.84-2.87a2 2 0 0 1 .5-.86z" /></svg>고치기</span><Link to="/teacher/inbox" className="b1" style={{flex: "1"}}>답 보내기</Link></div></div><span className="hbar"></span>

    </>
  );
}
