import { Link, useParams } from "react-router";
import { Back } from "./Icons";
import ReviewsV2 from "./ReviewsV2";

/**
 * 확인을 기다리는 일(12/22 성주). AI가 혼자 정하지 못해 선생님 판단을 기다리는 일만 모은다(GET /staff/reviews).
 * 홈 'AI가 준비해 뒀어요' 아래 'AI가 확인을 기다리고 있어요'에서 들어온다. 보호자 글은 받은함에만 둔다.
 */
export default function ChecksV2() {
  const { reviewId } = useParams();
  return (
    <>
      <header className="hd sm">
        <div className="f1">
          <Link to={reviewId ? "/teacher/checks" : "/teacher/home"} className="back"><Back />{reviewId ? "확인을 기다리는 일" : "홈"}</Link>
          <h1>{reviewId ? "확인할 일" : "확인을 기다리는 일"}</h1>
          {!reviewId && <p className="sub">확인할 항목을 선택해 주세요.</p>}
        </div>
      </header>
      <main className="main" style={{ paddingTop: 4 }}><ReviewsV2 /></main>
    </>
  );
}
