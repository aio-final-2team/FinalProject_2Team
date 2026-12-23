/* 캔버스 v2 아트보드 V2T01Busy (선생님 홈 11:50 바쁜 날) 를 그대로 옮긴 화면. 12/18 성주: 캔버스에 최대한 맞추기, 데이터는 나중에 연결 */
import { Link } from "react-router";
import { AgentSummary, UrgentCard } from "../live/AgentSummary";
import { BusBand } from "../live/BusV2";
import { AddButton, HomeCare, HomeHeader, HomeKids } from "../live/HomeParts";

export default function V2T01Busy() {
  return (
    <>

<HomeHeader actions={<><AddButton /><Link to="/teacher/notifications" className="ib44" aria-label="알림"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" /><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" /></svg></Link></>} /><main className="main">
<BusBand />
<UrgentCard />
<AgentSummary />

<HomeCare />
<HomeKids />
</main>

    </>
  );
}
