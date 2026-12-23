/* 캔버스 v2 아트보드 V2T03Record (선생님 기록 남기기) 를 그대로 옮긴 화면. 12/18 성주: 캔버스에 최대한 맞추기, 데이터는 나중에 연결 */
import { Link } from "react-router";

export default function V2T03Record() {
  return (
    <>

<header className="hd"><div className="f1"><Link to="/teacher/home" className="back"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>우리 반</Link><h1>하늘</h1><p className="sub num">등원 08:52 · 보호자 엄마</p></div><div className="acts"><Link to="/teacher/records" className="ib44 blue" aria-label="기록 남기기"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12h14" /><path d="M12 5v14" /></svg></Link><Link to="/teacher/notifications" className="ib44" aria-label="알림"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" /><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" /></svg></Link></div></header><main className="main"><section className="card" style={{height: "300px"}}></section></main>
<div className="scrim"></div>
<section className="sheet"><span className="grab"></span>
<div className="sh"><h2 className="dp" style={{fontSize: "20px"}}>기록 남기기</h2><Link to="/teacher/child" className="ib44" aria-label="닫기"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M18 6 6 18" /><path d="m6 6 12 12" /></svg></Link></div>
<div className="seg"><span className="on">관찰 기록</span><Link to="/teacher/photos/new" style={{display: "grid"}}><span>사진 올리기</span></Link></div>
<div className="col" style={{gap: "8px"}}><p className="fn" style={{fontWeight: "600"}}>누구의 기록인가요? · 여러 명 고를 수 있어요</p>
<div className="row" style={{gap: "12px", overflow: "hidden"}}>
<span className="f know" style={{width: "52px"}}><span className="av">하</span>하늘</span><span className="f" style={{width: "52px"}}><span className="av">지</span>지아</span><span className="f" style={{width: "52px"}}><span className="av">서</span>서준</span><span className="f" style={{width: "52px"}}><span className="av">하</span>하윤</span><span className="f" style={{width: "52px"}}><span className="av">서</span>서아</span><span className="f" style={{width: "52px"}}><span className="av">시</span>시우</span></div></div>
<p className="field">가장 작은 잎에 "아기 잎"이라고 이름 붙였어요</p>
<p className="ai"><img src="/v2/on.svg" alt="" /><span><b>알림장 AI</b>&nbsp;<br />남긴 기록은 오늘 알림장 초안에 쓰여요. 보내기 전에 선생님이 확인해요.</span></p>
<Link to="/teacher/child" className="b1">기록 저장</Link>
</section>

    </>
  );
}
