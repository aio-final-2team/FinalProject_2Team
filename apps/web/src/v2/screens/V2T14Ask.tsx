/* 캔버스 v2 아트보드 V2T14Ask (선생님 AI에게 묻기) 를 그대로 옮긴 화면. 12/18 성주: 캔버스에 최대한 맞추기, 데이터는 나중에 연결 */

export default function V2T14Ask() {
  return (
    <>

<header className="hd"><div className="f1"><h1>AI에게 묻기</h1><p className="sub num">원 자료에서 찾아 답해요</p></div><div className="acts"></div></header><main className="main" style={{gap: "10px", paddingBottom: "160px"}}>
<div className="chips"><span className="pill">내일 원 일정</span><span className="pill">알레르기 있는 아이</span><span className="pill">이번 달 가정통신문</span></div>
<div className="bub me" style={{marginTop: "6px"}}>금요일 점심에 견과류 들어간 메뉴 있어?</div>
<div className="row" style={{gap: "8px", alignItems: "flex-start"}}><img src="/v2/on.svg" alt="" style={{width: "28px", height: "28px", marginTop: "2px"}} /><div className="col" style={{gap: "6px", maxWidth: "86%"}}>
<div className="bub ans" style={{maxWidth: "100%"}}>금요일 점심 반찬 중 <b>멸치호두볶음</b>에 호두가 들어가요. 별빛반에서는 <b>은우</b>가 견과류 알레르기로 등록돼 있어요.</div>
<div className="chips"><span className="chip">12월 식단표 · 2쪽</span><span className="chip">아이 건강 정보</span></div></div></div>
<div className="bub me">은우 대체 반찬은?</div>
<div className="row" style={{gap: "8px", alignItems: "flex-start"}}><img src="/v2/on.svg" alt="" style={{width: "28px", height: "28px", marginTop: "2px"}} /><div className="bub ans">찾은 자료가 없어요. 영양 선생님께 확인해 주세요.</div></div>
</main>
<div style={{position: "absolute", left: "16px", right: "16px", bottom: "96px"}}><div className="inp">무엇이든 물어보세요<span className="go off"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m5 12 7-7 7 7" /><path d="M12 19V5" /></svg></span></div></div>

    </>
  );
}
