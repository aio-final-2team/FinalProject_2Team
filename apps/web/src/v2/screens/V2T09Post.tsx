/* 캔버스 v2 아트보드 V2T09Post (선생님 사진 올리기 4 글과 공개) 를 그대로 옮긴 화면. 12/18 성주: 캔버스에 최대한 맞추기, 데이터는 나중에 연결 */
import { Link } from "react-router";

export default function V2T09Post() {
  return (
    <>

<header className="hd" style={{alignItems: "center", paddingTop: "0", paddingBottom: "6px"}}><Link to="/teacher/photos/tag" className="ib44" aria-label="뒤로"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg></Link><h1 className="dp" style={{fontSize: "18px", lineHeight: "24px"}}>새 게시물</h1><span style={{width: "44px"}}></span></header>
<main className="main bb">
<section className="card" style={{flexDirection: "row", gap: "12px", alignItems: "flex-start"}}><div style={{position: "relative", flex: "none"}}><img className="ph" src="/v2/p2.jpg" alt="" style={{width: "78px", height: "78px", borderRadius: "12px"}} /><span style={{position: "absolute", right: "5px", top: "5px", color: "#fff"}}><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect width="14" height="14" x="8" y="8" rx="2" /><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2" /></svg></span></div>
<p className="bd15 f1">오늘 바깥놀이에서 낙엽을 모았어요. 크기 순서대로 늘어놓고 가장 작은 잎에 이름도 붙여 줬어요.</p></section>
<section className="card flush"><div className="list">
<div className="li"><span className="ibx"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="12" cy="8" r="5" /><path d="M20 21a8 8 0 0 0-16 0" /></svg></span><div className="f1"><p className="t">사람 태그</p></div><span className="fn num" style={{fontWeight: "600"}}>16명</span><span className="chev"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m9 18 6-6-6-6" /></svg></span></div>
<div className="li"><span className="ibx"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect width="18" height="18" x="3" y="4" rx="2" /><path d="M16 2v4" /><path d="M8 2v4" /><path d="M3 10h18" /></svg></span><div className="f1"><p className="t">활동</p></div><span className="fn" style={{fontWeight: "600"}}>낙엽 모으기</span><span className="chev"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m9 18 6-6-6-6" /></svg></span></div></div></section>
<p className="gt">누가 볼 수 있나요?</p>
<section className="card flush"><div className="list">
<div className="li"><span className="radio on"></span><div className="f1"><p className="t">별빛반 보호자</p><p className="m">20가정</p></div></div>
<div className="li"><span className="radio"></span><div className="f1"><p className="t">태그된 아이 가정만</p><p className="m">16가정</p></div></div>
<div className="li"><span className="radio"></span><div className="f1"><p className="t">원 전체</p><p className="m">햇살유치원 보호자 모두</p></div></div></div></section>
<p className="fn" style={{padding: "0 4px"}}>얼굴 사용에 동의하지 않은 아이(채아)가 나온 사진 1장은 채아 가정에만 보여요.</p>
</main>
<div className="bbar"><Link to="/teacher/feed" className="b1">9장 올리기</Link></div><span className="hbar"></span>

    </>
  );
}
