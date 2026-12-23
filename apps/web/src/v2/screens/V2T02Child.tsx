/* 캔버스 v2 아트보드 V2T02Child (선생님 아이 한 명) 를 그대로 옮긴 화면. 12/18 성주: 캔버스에 최대한 맞추기, 데이터는 나중에 연결 */
import { Link } from "react-router";

export default function V2T02Child() {
  return (
    <>

<header className="hd" style={{paddingBottom: "6px"}}><div className="f1"><Link to="/teacher/home" className="back"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>우리 반</Link>
<div className="row" style={{gap: "14px", marginTop: "6px"}}><span className="av lg" style={{boxShadow: "0 0 0 2.5px var(--page),0 0 0 4.5px var(--blue)"}}>하</span><div><h1>하늘</h1><p className="sub num">등원 08:52 · 보호자 엄마</p></div></div></div>
<div className="acts"><Link to="/teacher/records" className="ib44 blue" aria-label="기록 남기기"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12h14" /><path d="M12 5v14" /></svg></Link></div></header>
<main className="main">
<section className="now"><p className="k num"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m10.5 20.5 10-10a4.95 4.95 0 1 0-7-7l-10 10a4.95 4.95 0 1 0 7 7Z" /><path d="m8.5 8.5 7 7" /></svg>12:00 투약 · 10분 남았어요</p><p className="w">감기 시럽 3ml · 점심 먹은 뒤</p>
<p className="d" style={{background: "rgba(255,255,255,.12)", borderRadius: "10px", padding: "8px 10px", marginTop: "6px"}}>"점심 먹고 감기 시럽 3ml 먹여 주세요. 가방 앞주머니에 있어요."&nbsp; 07:48</p>
<div className="bt"><span className="wb">투약 완료 기록</span></div></section>
<section className="card"><div className="sh"><h2>오늘 기록 2</h2><Link to="/teacher/records" className="btn gray sm"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12h14" /><path d="M12 5v14" /></svg>기록</Link></div>
<div className="list"><div className="li"><div className="f1"><p className="bd15">가장 작은 잎에 "아기 잎"이라고 이름 붙였어요</p><p className="fn num">10:20 · 바깥놀이</p></div></div>
<div className="li"><div className="f1"><p className="bd15">미끄럼틀을 혼자 세 번 탔어요</p><p className="fn num">10:45 · 바깥놀이</p></div></div></div></section>
<section className="card" style={{paddingBottom: "12px"}}><div className="sh"><h2>하늘이가 나온 사진 4</h2><Link to="/teacher/photos" className="lk">전체<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m9 18 6-6-6-6" /></svg></Link></div>
<div className="g4" style={{borderRadius: "10px", overflow: "hidden"}}><img className="ph" src="/v2/p6.jpg" alt="" style={{}} /><img className="ph" src="/v2/p4.jpg" alt="" style={{}} /><img className="ph" src="/v2/p2.jpg" alt="" style={{}} /><img className="ph" src="/v2/p8.jpg" alt="" style={{}} /></div></section>
<Link to="/teacher/notes/check" className="card" style={{flexDirection: "row", alignItems: "center"}}><div className="f1"><p className="fn">오늘 알림장에 기록 2개, 사진 4장이 들어가요</p></div><span className="chev"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m9 18 6-6-6-6" /></svg></span></Link>
</main>

    </>
  );
}
