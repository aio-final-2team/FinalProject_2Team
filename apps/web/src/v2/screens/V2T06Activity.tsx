import { useState } from "react";
import { Link, useLocation } from "react-router";
import { Back } from "../live/Icons";

const ACTIVITIES = [
  { title: "낙엽 모으기", photo: "/v2/p2.jpg", text: "바깥놀이에서 낙엽을 모아 크기 순서대로 늘어놓았어요." },
  { title: "함께 책 읽기", photo: "/v2/p7.jpg", text: "선생님과 동그랗게 앉아 그림책을 읽었어요." },
];

export default function V2T06Activity() {
  const { state } = useLocation();
  const [selected, setSelected] = useState<number[]>(state?.selected ?? [0]);
  const toggle = (index: number) =>
    setSelected((current) => current.includes(index) ? current.filter((value) => value !== index) : [...current, index]);

  return (
    <>
      <header className="hd sm">
        <div className="f1">
          <Link to="/t2/V2T05Source" className="back"><Back />알림장 자료</Link>
          <h1>활동 고르기</h1>
        </div>
      </header>
      <main className="main bb">
        <div className="steps" aria-label="알림장 단계">
          <span className="fill" style={{ width: "20%" }} />
          <div className="d"><i>✓</i>자료</div><div className="c"><i />활동</div>
          <div><i />초안</div><div><i />확인</div><div><i />보냄</div>
        </div>
        <p className="ai"><img src="/v2/on.svg" alt="" /><span><b>사진 AI</b> · 오늘 한 활동을 골라 주세요.</span></p>
        {ACTIVITIES.map((activity, index) => {
          const checked = selected.includes(index);
          return (
            <label key={activity.title} className="card" style={{ cursor: "pointer", border: checked ? "2px solid var(--blue)" : "2px solid transparent" }}>
              <img src={activity.photo} alt="" className="ph" style={{ height: index === 0 ? 150 : 112, borderRadius: 12 }} />
              <span className="row" style={{ gap: 10 }}>
                <span className="hl dp f1">{activity.title}</span>
                <input type="checkbox" aria-label={activity.title} checked={checked} onChange={() => toggle(index)} style={{ width: 20, height: 20, accentColor: "var(--blue)" }} />
              </span>
              <span className="bd15">{activity.text}</span>
            </label>
          );
        })}
      </main>
      <div className="bbar">
        {selected.length ? (
          <Link className="b1" to="/t2/V2T07Check?phase=writing" state={{ selected, activities: ACTIVITIES.filter((_, index) => selected.includes(index)).map((activity) => activity.text) }}>
            고른 활동으로 초안 만들기
          </Link>
        ) : (
          <>
            <p className="why">활동을 한 개 이상 골라 주세요.</p>
            <button className="b1 off" type="button" disabled>고른 활동으로 초안 만들기</button>
          </>
        )}
      </div>
      <span className="hbar" />
    </>
  );
}
