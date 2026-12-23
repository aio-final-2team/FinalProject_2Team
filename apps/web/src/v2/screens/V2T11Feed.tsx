/* 캔버스 v2 아트보드 V2T11Feed (선생님 반 피드) 를 그대로 옮긴 화면. 12/18 성주: 캔버스에 최대한 맞추기, 데이터는 나중에 연결 */
import { Link } from "react-router";

export default function V2T11Feed() {
  return (
    <>

<header className="hd"><div className="f1"><Link to="/teacher/all" className="back"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>전체</Link><h1>반 피드</h1><p className="sub num">별빛반 · 보호자 20가정</p></div><div className="acts"><Link to="/teacher/photos/new" className="btn sm"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12h14" /><path d="M12 5v14" /></svg>올리기</Link></div></header><main className="main" style={{paddingLeft: "0", paddingRight: "0"}}>
<article className="post" style={{margin: "0 12px"}}>
<div className="ph-h"><span className="av sm">이</span><div className="f1"><p className="nm">이수진 선생님</p><p className="mt num">별빛반 · 2시간 전 · 별빛반 보호자</p></div><span className="ib44"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="1" /><circle cx="19" cy="12" r="1" /><circle cx="5" cy="12" r="1" /></svg></span></div>
<div style={{position: "relative"}}><img className="ph" src="/v2/p2.jpg" alt="" style={{aspectRatio: "4/5", height: "auto", maxHeight: "330px"}} /><span className="cnt num">1/9</span><span style={{position: "absolute", left: "10px", bottom: "10px", width: "28px", height: "28px", borderRadius: "50%", background: "rgba(11,31,58,.6)", color: "#fff", display: "grid", placeItems: "center"}}><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="12" cy="8" r="5" /><path d="M20 21a8 8 0 0 0-16 0" /></svg></span></div>
<div className="act"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z" /></svg><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z" /></svg><span style={{marginLeft: "auto"}} className="dots"><i className="on"></i><i></i><i></i><i></i><i></i></span><span style={{marginLeft: "auto", width: "52px"}}></span></div>
<p className="likes num">좋아요 12개</p>
<p className="cp"><b>이수진 선생님</b> 오늘 바깥놀이에서 낙엽을 모았어요. 크기 순서대로 늘어놓고… <span style={{color: "var(--ink2)"}}>더 보기</span></p>
<p className="cm">댓글 3개 모두 보기</p></article>
<article className="post" style={{margin: "0 12px"}}><div className="ph-h"><span className="av sm">이</span><div className="f1"><p className="nm">이수진 선생님</p><p className="mt">별빛반 · 어제</p></div><span className="ib44"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="1" /><circle cx="19" cy="12" r="1" /><circle cx="5" cy="12" r="1" /></svg></span></div><img className="ph" src="/v2/p6.jpg" alt="" style={{height: "200px"}} /></article>
</main>

    </>
  );
}
