/* 캔버스 v2 아트보드 V2T05Source (선생님 알림장 자료) 를 그대로 옮긴 화면. 12/18 성주: 캔버스에 최대한 맞추기, 데이터는 나중에 연결 */
import { Link } from "react-router";

export default function V2T05Source() {
  return (
    <>

<header className="hd"><div className="f1"><h1>오늘 알림장</h1><p className="sub num">별빛반 20명 · 17:00까지 보내요</p></div><div className="acts"></div></header><main className="main bb">
<div className="steps" aria-label="알림장 단계"><span className="fill" style={{width: "0%"}}></span><div className="c"><i></i>자료</div><div className=""><i></i>활동</div><div className=""><i></i>초안</div><div className=""><i></i>확인</div><div className=""><i></i>보냄</div></div>
<p className="ai"><img src="/v2/on.svg" alt="" /><span><b>사진 AI</b>&nbsp;<br />흐린 사진 3장을 빼고, 오늘 사진 42장을 활동 2개로 묶었어요.</span></p>
<section className="card"><div className="sh"><h2>오늘 모인 자료</h2></div>
<div className="list">
<div className="li"><span className="ibx"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect width="18" height="18" x="3" y="3" rx="2" /><circle cx="9" cy="9" r="2" /><path d="m21 15-3.09-3.09a2 2 0 0 0-2.82 0L6 21" /></svg></span><div className="f1"><p className="t">사진 42장</p><p className="m">바깥놀이 21 · 점심 16 · 책 읽기 5</p></div><div style={{display: "flex"}}><img className="ph" src="/v2/p2.jpg" alt="" style={{width: "34px", height: "34px", borderRadius: "8px", border: "2px solid #fff"}} /><img className="ph" src="/v2/p6.jpg" alt="" style={{width: "34px", height: "34px", borderRadius: "8px", border: "2px solid #fff", marginLeft: "-10px"}} /><img className="ph" src="/v2/p7.jpg" alt="" style={{width: "34px", height: "34px", borderRadius: "8px", border: "2px solid #fff", marginLeft: "-10px"}} /></div></div>
<div className="li"><span className="ibx"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20h9" /><path d="M16.38 3.62a1 1 0 0 1 3 3L7.37 18.64a2 2 0 0 1-.86.5l-2.87.84a.5.5 0 0 1-.62-.62l.84-2.87a2 2 0 0 1 .5-.86z" /></svg></span><div className="f1"><p className="t">관찰 기록 24개</p><p className="m">17명에게 남김</p></div></div>
<div className="li"><span className="ibx"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m10.5 20.5 10-10a4.95 4.95 0 1 0-7-7l-10 10a4.95 4.95 0 1 0 7 7Z" /><path d="m8.5 8.5 7 7" /></svg></span><div className="f1"><p className="t">보호자 요청 3건</p><p className="m">투약 1 · 귀가 1 · 결석 1</p></div></div>
</div></section>
<section className="card tight"><p className="hl" style={{fontSize: "15px"}}>기록이 없는 아이 3명&nbsp;<span style={{color: "rgb(78, 91, 116)", fontSize: "11px"}}>이대로 두면 반 활동 문장만 들어가요.</span></p><p className="fn">도윤(결석) · 채아 · 준서<br /></p>
<div className="row" style={{marginTop: "4px", textAlign: "justify"}}><Link to="/teacher/records" className="btn gray sm">기록 남기기</Link></div></section>
</main>
<div className="bbar"><Link to="/teacher/notes/activity" className="b1">활동 찾기</Link></div><span className="hbar"></span>

    </>
  );
}
