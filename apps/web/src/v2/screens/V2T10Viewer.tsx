/* 캔버스 v2 아트보드 V2T10Viewer (선생님 사진 보기) 를 그대로 옮긴 화면. 12/18 성주: 캔버스에 최대한 맞추기, 데이터는 나중에 연결 */
import { Link } from "react-router";

export default function V2T10Viewer() {
  return (
    <>

<div className="row sp" style={{padding: "0 8px", flex: "none", color: "#fff"}}><Link to="/teacher/photos" className="ib44" style={{color: "#fff"}} aria-label="닫기"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M18 6 6 18" /><path d="m6 6 12 12" /></svg></Link><span className="num" style={{fontWeight: "600"}}>2 / 5</span><span className="ib44" style={{color: "#fff"}}><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="1" /><circle cx="19" cy="12" r="1" /><circle cx="5" cy="12" r="1" /></svg></span></div>
<div style={{flex: "1", display: "flex", alignItems: "center", position: "relative"}}>
<div style={{position: "relative", width: "100%", maxWidth: "390px", marginInline: "auto"}}><img className="ph" src="/v2/p8.jpg" alt="" style={{height: "260px"}} />
<span className="facebox" style={{left: "112px", top: "110px", width: "36px", height: "40px"}}></span><span className="tag" style={{left: "104px", top: "156px", background: "rgba(255,255,255,.92)", color: "#0B1F3A"}}>하늘</span>
<span className="facebox" style={{left: "228px", top: "102px", width: "34px", height: "38px"}}></span><span className="tag" style={{left: "224px", top: "146px", background: "rgba(255,255,255,.92)", color: "#0B1F3A"}}>지아</span>
<span className="facebox" style={{left: "30px", top: "166px", width: "38px", height: "44px"}}></span><span className="tag" style={{left: "26px", top: "216px", background: "rgba(255,255,255,.92)", color: "#0B1F3A"}}>서아</span>
<span className="facebox" style={{left: "318px", top: "120px", width: "34px", height: "40px"}}></span><span className="tag" style={{left: "306px", top: "166px", background: "rgba(255,255,255,.92)", color: "#0B1F3A"}}>로운</span>
</div>
<span style={{position: "absolute", left: "14px", bottom: "14px", width: "32px", height: "32px", borderRadius: "50%", background: "rgba(255,255,255,.18)", display: "grid", placeItems: "center", color: "#fff"}}><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="12" cy="8" r="5" /><path d="M20 21a8 8 0 0 0-16 0" /></svg></span></div>
<div style={{flex: "none", padding: "12px 16px 40px", color: "#fff", display: "flex", flexDirection: "column", gap: "8px"}}>
<div className="row" style={{gap: "18px"}}><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z" /></svg><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z" /></svg><span style={{marginLeft: "auto"}} className="btn sm">태그 고치기</span></div>
<p style={{fontWeight: "700", fontSize: "14px"}} className="num">좋아요 12개 · 댓글 3개</p>
<p style={{fontSize: "14px", color: "rgba(255,255,255,.85)"}}>이수진 선생님 · 별빛반 · 11:20<br />선생님과 동그랗게 앉아 그림책을 읽었어요.</p></div><span className="hbar"></span>

    </>
  );
}
