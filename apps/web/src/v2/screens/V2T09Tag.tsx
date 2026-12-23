/* 캔버스 v2 아트보드 V2T09Tag (선생님 사진 올리기 3 사람 태그) 를 그대로 옮긴 화면. 12/18 성주: 캔버스에 최대한 맞추기, 데이터는 나중에 연결 */
import { Link } from "react-router";

export default function V2T09Tag() {
  return (
    <>

<header className="hd" style={{alignItems: "center", paddingTop: "0", paddingBottom: "6px"}}><Link to="/teacher/photos/tidy" className="ib44" aria-label="뒤로"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg></Link><h1 className="dp" style={{fontSize: "18px", lineHeight: "24px"}}>사람 태그</h1><Link to="/teacher/photos/post" className="txtbtn">다음</Link></header>
<div style={{flex: "none", position: "relative", height: "300px", overflow: "hidden"}}><img className="ph" src="/v2/p8.jpg" alt="" style={{height: "300px"}} />
<span className="cnt num">3 / 9</span>
<span className="facebox" style={{left: "95px", top: "109px", width: "35px", height: "41px"}}></span><span className="tag" style={{left: "94px", top: "149px", position: "absolute"}}>하늘</span>
<span className="facebox" style={{left: "214px", top: "103px", width: "34px", height: "38px", position: "absolute"}}></span><span className="tag" style={{left: "214px", top: "141px", position: "absolute"}}>지아</span>
<span className="facebox q" style={{left: "0px", top: "164px", width: "64px", height: "44px"}}></span><span className="tag q" style={{left: "20px", top: "214px"}}>누구?</span>
</div>
<main className="main nb" style={{paddingTop: "12px"}}>
<div className="row" style={{gap: "10px", overflow: "hidden", flex: "none", padding: "4px 2px"}}><div style={{position: "relative", flex: "none"}}><img className="ph" src="/v2/p2.jpg" alt="" style={{width: "52px", height: "52px", borderRadius: "10px"}} /></div><div style={{position: "relative", flex: "none"}}><img className="ph" src="/v2/p6.jpg" alt="" style={{width: "52px", height: "52px", borderRadius: "10px"}} /></div><div style={{position: "relative", flex: "none"}}><img className="ph" src="/v2/p8.jpg" alt="" style={{width: "52px", height: "52px", borderRadius: "10px", boxShadow: "0 0 0 2.5px var(--blue)"}} /><span style={{position: "absolute", top: "-4px", right: "-4px", width: "16px", height: "16px", borderRadius: "50%", background: "var(--blue)", color: "#fff", fontSize: "11px", fontWeight: "800", display: "grid", placeItems: "center", border: "2px solid var(--page)"}}>?</span></div><div style={{position: "relative", flex: "none"}}><img className="ph" src="/v2/p1.jpg" alt="" style={{width: "52px", height: "52px", borderRadius: "10px"}} /></div><div style={{position: "relative", flex: "none"}}><img className="ph" src="/v2/p4.jpg" alt="" style={{width: "52px", height: "52px", borderRadius: "10px"}} /></div><div style={{position: "relative", flex: "none"}}><img className="ph" src="/v2/p7.jpg" alt="" style={{width: "52px", height: "52px", borderRadius: "10px"}} /></div><div style={{position: "relative", flex: "none"}}><img className="ph" src="/v2/p3.jpg" alt="" style={{width: "52px", height: "52px", borderRadius: "10px"}} /></div><div style={{position: "relative", flex: "none"}}><img className="ph" src="/v2/p2.jpg" alt="" style={{width: "52px", height: "52px", borderRadius: "10px"}} /></div><div style={{position: "relative", flex: "none"}}><img className="ph" src="/v2/p5.jpg" alt="" style={{width: "52px", height: "52px", borderRadius: "10px"}} /></div></div>
<section className="card"><div className="sh"><h2>이 얼굴은 누구인가요?</h2><span className="fn">우리 반에서만</span></div>
<div className="row" style={{gap: "12px", alignItems: "flex-start"}}>
<div style={{width: "64px", height: "64px", borderRadius: "50%", overflow: "hidden", flex: "none", boxShadow: "0 0 0 2px var(--blue)"}}><img className="ph" src="/v2/p8.jpg" alt="" style={{width: "210px", height: "140px", maxWidth: "none", margin: "-74px 0 0 -10px"}} /></div>
<div className="chips" style={{gap: "8px"}}><span className="pill on">서아</span><span className="pill">아린</span><span className="pill">수아</span><span className="pill">모르는 얼굴</span></div></div></section>
<p className="fn" style={{padding: "0 4px"}}>확실한 얼굴 14명은 자동으로 이름을 붙였어요. 고르면 바로 저장돼요.</p>
</main><span className="hbar"></span>

    </>
  );
}
