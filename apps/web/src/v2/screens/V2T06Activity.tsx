/* 캔버스 v2 아트보드 V2T06Activity (선생님 활동 고르기) 를 그대로 옮긴 화면. 12/18 성주: 캔버스에 최대한 맞추기, 데이터는 나중에 연결 */
import { Link } from "react-router";

export default function V2T06Activity() {
  return (
    <>

<header className="hd sm"><div className="f1"><Link to="/teacher/notes" className="back"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>알림장</Link><h1>활동 고르기</h1><p className="sub num">사진 AI가 만든 후보 2개</p></div><div className="acts"></div></header><main className="main bb">
<div className="steps" aria-label="알림장 단계"><span className="fill" style={{width: "20%"}}></span><div className="d"><i><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg></i>자료</div><div className="c"><i></i>활동</div><div className=""><i></i>초안</div><div className=""><i></i>확인</div><div className=""><i></i>보냄</div></div>
<p className="ai"><img src="/v2/on.svg" alt="" /><span><b>사진 AI</b><br />10장으로 활동 글 후보를 만들었어요.&nbsp;<br />오늘의 대표사진을 골라주세요.</span></p>
<section className="card" style={{padding: "0", overflow: "hidden", boxShadow: "0 0 0 2px var(--blue),var(--shadow)"}}>
<div style={{position: "relative"}}><img className="ph" src="/v2/p2.jpg" alt="" style={{height: "150px"}} /><span className="cnt num">1/4</span><span className="sel on" style={{top: "10px", left: "10px", right: "auto"}}><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg></span></div>
<div style={{padding: "12px 14px 14px", display: "flex", flexDirection: "column", gap: "8px"}}><div className="dots"><i className="on"></i><i></i><i></i><i></i></div>
<p className="hl dp" style={{fontWeight: "700"}}>낙엽 모으기</p><p className="bd15">바깥놀이에서 낙엽을 모아 크기 순서대로 늘어놓았어요. 가장 작은 잎과 큰 잎을 견주어 보며 이야기를 나눴어요.</p>
<div className="row"><span className="btn gray sm"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20h9" /><path d="M16.38 3.62a1 1 0 0 1 3 3L7.37 18.64a2 2 0 0 1-.86.5l-2.87.84a.5.5 0 0 1-.62-.62l.84-2.87a2 2 0 0 1 .5-.86z" /></svg>고치기</span></div></div></section>
<section className="card" style={{flexDirection: "row", gap: "12px", alignItems: "center"}}><img className="ph" src="/v2/p7.jpg" alt="" style={{width: "72px", height: "72px", borderRadius: "12px"}} /><div className="f1"><p className="hl dp" style={{fontSize: "16px"}}>함께 책 읽기</p><p className="fn">선생님과 동그랗게 앉아 그림책을 읽고…</p></div><span className="radio"></span></section>
</main>
<div className="bbar"><p className="why">준비물·식단은 다음 단계에서 같이 확인해요</p><Link to="/teacher/notes/check" className="b1">이 활동으로 초안 만들기</Link></div><span className="hbar"></span>

    </>
  );
}
