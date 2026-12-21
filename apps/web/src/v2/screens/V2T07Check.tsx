import { useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router";
import { Back, Chev } from "../live/Icons";

const STEPS = ["자료", "활동", "초안", "확인", "보냄"];

export default function V2T07Check() {
  const [params] = useSearchParams();
  const { state } = useLocation();
  const writing = params.get("phase") === "writing";
  const [confirmed, setConfirmed] = useState(false);
  const step = writing ? 2 : 3;
  const activities: string[] = state?.activities ?? ["바깥놀이에서 낙엽을 모아 크기 순서대로 늘어놓았어요."];
  const log = [
    ["자료 정리", `고른 활동 ${activities.length}개와 아이별 관찰 기록을 모았어요.`],
    ["초안 작성", writing ? "반 활동과 관찰 기록을 바탕으로 초안을 쓰고 있어요." : "반 활동과 관찰 기록으로 아이별 초안을 썼어요."],
    ...(!writing ? [["기록과 대조", "관찰 기록과 표현이 다른 문장 한 곳을 표시했어요."]] : []),
  ];

  return (
    <>
      <header className="hd">
        <div className="f1">
          <Link to={writing ? "/t2/V2T06Activity" : "/t2/V2T05Source"} state={writing ? state : undefined} className="back"><Back />{writing ? "활동 고르기" : "알림장 자료"}</Link>
          <h1>{writing ? "초안 만드는 중" : "알림장 확인"}</h1>
        </div>
      </header>
      <main className="main bb">
        <div className="steps" aria-label="알림장 단계">
          <span className="fill" style={{ width: `${step * 20}%` }} />
          {STEPS.map((label, index) => (
            <div key={label} className={index < step ? "d" : index === step ? "c" : undefined} aria-current={index === step ? "step" : undefined}>
              <i aria-hidden="true">{index < step ? "✓" : ""}</i>{label}
            </div>
          ))}
        </div>

        {writing ? (
          <section className="card" role="status">
            <p className="ai"><img src="/v2/on.svg" alt="" /><span><b>알림장 AI</b> · 아이별 초안을 쓰고 있어요.</span></p>
            <p className="bd15">고른 반 활동과 아이별 관찰 기록을 사용해요.</p>
          </section>
        ) : (
          <>
            <p className="ai"><img src="/v2/on.svg" alt="" /><span>
              <b>알림장 AI</b> · {confirmed ? "기록에 맞춰 문장을 고쳤어요." : "하늘이 초안에서 관찰 기록과 표현이 다른 문장을 확인해 주세요."}
            </span></p>
            <section className="card">
              <div className="sh">
                <div className="row" style={{ gap: 8 }}><span className="av sm">하</span><h2 className="hl">하늘</h2></div>
                <span className={confirmed ? "s-ok" : "s-now"}>{confirmed ? "확인 완료" : "선생님 확인 대기"}</span>
              </div>
              <div className="col" style={{ gap: 4 }}>
                <h3 className="cap">반 활동</h3>
                {activities.map((text) => <p key={text} className="bd15">{text}</p>)}
              </div>
              <div className="col" style={{ gap: 4, borderTop: "1px solid var(--sep)", paddingTop: 10 }}>
                <h3 className="cap">아이별 초안</h3>
                <p className="bd15">{confirmed ? "가장 작은 잎에 아기 잎이라는 이름을 붙였어요." : "하늘이가 친구들과 함께 낙엽에 이름을 붙였어요."}</p>
              </div>
              {!confirmed && (
                <>
                  <div className="col" style={{ gap: 4, borderTop: "1px solid var(--sep)", paddingTop: 10 }}>
                    <h3 className="cap">관찰 기록 원문</h3>
                    <p className="bd15">가장 작은 잎에 “아기 잎”이라고 이름 붙였어요.</p>
                  </div>
                  <button type="button" className="btn pri" onClick={() => setConfirmed(true)}>기록에 맞게 고치고 확인</button>
                </>
              )}
            </section>
          </>
        )}

        <details className="card">
          <summary className="sh" style={{ cursor: "pointer", listStyle: "none" }}>
            <h2 style={{ fontSize: 15 }}>AI가 한 일</h2><span className="chev"><Chev /></span>
          </summary>
          <ol className="list">
            {log.map(([title, description]) => (
              <li key={title} className="li">
                <div className="f1"><p className="t">{title}</p><p className="m">{description}</p></div>
              </li>
            ))}
          </ol>
        </details>
      </main>
      <div className="bbar">
        {writing ? (
          <Link to="/t2/V2T07Check" state={state} className="b1">작성 완료 화면 보기</Link>
        ) : confirmed ? (
          <p className="why" role="status">초안 확인을 마쳤어요.</p>
        ) : (
          <button type="button" className="b1 off" disabled>확인 후 보내기</button>
        )}
      </div>
      <span className="hbar" />
    </>
  );
}
