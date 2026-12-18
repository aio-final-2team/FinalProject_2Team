/* 캔버스 v2 아트보드 V2T09Tidy (선생님 사진 올리기 2 정리) 를 그대로 옮긴 화면. 12/18 성주: 캔버스에 최대한 맞추기, 데이터는 나중에 연결 */
import { Link } from "react-router";

export default function V2T09Tidy() {
  return (
    <>

<header className="hd" style={{alignItems: "center", paddingTop: "0", paddingBottom: "6px"}}><Link to="/teacher/photos/new" className="ib44" aria-label="뒤로"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg></Link><h1 className="dp" style={{fontSize: "18px", lineHeight: "24px"}}>정리</h1><Link to="/teacher/photos/tag" className="txtbtn">다음</Link></header>
<main className="main nb">
<p className="ai"><img src="/v2/on.svg" alt="" /><span><b>사진 AI</b>&nbsp;<br />흐린 사진 1장을 빼 두고, 비슷한 사진 2묶음은 한 장씩 남겼어요. 사진은 우리 서버 안에서만 정리해요.</span></p>
<section className="card"><div className="sh"><h2>흐린 사진 1</h2><span className="lk"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" /><path d="M3 3v5h5" /></svg>&nbsp;되돌리기</span></div>
<div className="g4" style={{borderRadius: "10px", overflow: "hidden"}}><div className="cell"><img className="ph" src="/v2/p5.jpg" alt="" style={{filter: "blur(2.5px)", transform: "scale(1.08)"}} /><span className="sel" style={{background: "rgba(11,31,58,.55)"}}><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M18 6 6 18" /><path d="m6 6 12 12" /></svg></span></div></div></section>
<section className="card"><div className="sh"><h2>비슷한 사진 2묶음</h2><span className="fn">테두리 사진만 올려요</span></div>
<div className="row" style={{gap: "10px"}}><div style={{position: "relative", width: "96px", height: "96px"}}><img className="ph" src="/v2/p6.jpg" alt="" style={{width: "96px", height: "96px", borderRadius: "12px", boxShadow: "0 0 0 3px var(--blue)"}} /></div><div style={{position: "relative", width: "96px", height: "96px"}}><img className="ph dim" src="/v2/p6.jpg" alt="" style={{width: "96px", height: "96px", borderRadius: "12px", objectPosition: "30% 40%"}} /></div></div>
<div className="row" style={{gap: "10px"}}><div style={{width: "96px", height: "96px"}}><img className="ph" src="/v2/p7.jpg" alt="" style={{width: "96px", height: "96px", borderRadius: "12px", boxShadow: "0 0 0 3px var(--blue)"}} /></div><div style={{width: "96px", height: "96px"}}><img className="ph dim" src="/v2/p7.jpg" alt="" style={{width: "96px", height: "96px", borderRadius: "12px", objectPosition: "70% 50%"}} /></div></div></section>
<p className="fn" style={{textAlign: "center", fontWeight: "600"}}>12장 중 9장을 올려요</p>
</main><span className="hbar"></span>

    </>
  );
}
