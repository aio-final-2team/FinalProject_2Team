/* 캔버스 v2 아트보드 V2T08Send (선생님 알림장 보내기 확인) 를 그대로 옮긴 화면. 12/18 성주: 캔버스에 최대한 맞추기, 데이터는 나중에 연결 */
import { Link } from "react-router";

export default function V2T08Send() {
  return (
    <>

<header className="hd"><div className="f1"><h1>오늘 알림장</h1><p className="sub num">별빛반 20명 · 17:00까지 보내요</p></div><div className="acts"></div></header><main className="main"><div className="steps" aria-label="알림장 단계"><span className="fill" style={{width: "60%"}}></span><div className="d"><i><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg></i>자료</div><div className="d"><i><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg></i>활동</div><div className="d"><i><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg></i>초안</div><div className="c"><i></i>확인</div><div className=""><i></i>보냄</div></div><section className="card" style={{height: "240px"}}></section></main>
<div className="scrim"></div>
<section className="sheet"><span className="grab"></span>
<h2 className="dp" style={{fontSize: "22px", lineHeight: "30px"}}>20명에게 보낼까요?</h2>
<section className="card" style={{flexDirection: "row", gap: "12px", padding: "12px"}}><img className="ph" src="/v2/p2.jpg" alt="" style={{width: "76px", height: "76px", borderRadius: "12px"}} /><div className="f1 col"><p className="cap" style={{fontWeight: "700"}}>모든 가정에 같이 가는 내용</p><p className="bd15" style={{fontSize: "14px"}}>낙엽 모으기 · 바깥놀이에서 낙엽을 모아 크기 순서대로…</p><p className="fn">준비물: 내일 체육복</p></div></section>
<p className="fn">아이별 이야기와 보호자 요청 결과는 그 아이 보호자에게만 보여요. 보낸 뒤 5초 안에는 되돌릴 수 있어요.</p>
<div className="row"><Link to="/teacher/notes/check" className="btn gray f1" style={{height: "52px"}}>계속 확인하기</Link><Link to="/teacher/notes/sent" className="btn pri f1" style={{height: "52px", fontSize: "16px"}}>20명에게 보내기</Link></div>
</section>

    </>
  );
}
