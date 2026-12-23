/* 캔버스 v2 아트보드 V2T05Sent (선생님 알림장 보낸 뒤) 를 그대로 옮긴 화면. 12/18 성주: 캔버스에 최대한 맞추기, 데이터는 나중에 연결 */

import { Link } from "react-router";

export default function V2T05Sent() {
  return (
    <>

<header className="hd"><div className="f1"><h1>오늘 알림장</h1><p className="sub num">별빛반 20명 · 16:47에 보냈어요</p></div><div className="acts"></div></header><main className="main">
<div className="steps" aria-label="알림장 단계"><span className="fill" style={{width: "80%"}}></span><div className="d"><i><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg></i>자료</div><div className="d"><i><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg></i>활동</div><div className="d"><i><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg></i>초안</div><div className="d"><i><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg></i>확인</div><div className="d"><i><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg></i>보냄</div></div>
<section className="card"><div className="row" style={{gap: "12px"}}><span className="ibx ok" style={{width: "44px", height: "44px", borderRadius: "14px"}}><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg></span><div><p className="hl dp" style={{fontSize: "19px"}}>20명에게 보냈어요</p><p className="fn num">마감 13분 전</p></div></div>
<div className="col" style={{gap: "6px", marginTop: "4px"}}><div className="row sp"><span className="fn" style={{fontWeight: "600"}}>읽은 가정</span><span className="num" style={{fontWeight: "700"}}>0 / 20</span></div><div className="bar"><i style={{width: "2%"}}></i></div></div></section>
<section className="card flush"><div className="list">
<Link to="/teacher/notes/history" className="li"><span className="ibx"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" /><path d="M14 2v4a2 2 0 0 0 2 2h4" /><path d="M16 13H8" /><path d="M16 17H8" /><path d="M10 9H8" /></svg></span><div className="f1"><p className="t">보낸 알림장 보기</p><p className="m">아이별 20건</p></div><span className="chev"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m9 18 6-6-6-6" /></svg></span></Link>
<Link to="/teacher/notes/past" className="li"><span className="ibx"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10" /><path d="M12 6v6l4 2" /></svg></span><div className="f1"><p className="t">지난 알림장</p><p className="m">12월 10일 · 12월 9일 …</p></div><span className="chev"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m9 18 6-6-6-6" /></svg></span></Link></div></section>
</main>
<div className="toast"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg>20명에게 보냈어요<span className="u">되돌리기 5</span></div>

    </>
  );
}
