import { useSession } from "@/app/session";
import { Head, Row } from "./MoreParts";

/* ── 내 정보 (기존 AccountPage 중 선생님에게 필요한 것). 알림 미루는 시간은 홈의 알림에서만 연다(12/29 성주) ── */
export function MeV2() {
  const { user } = useSession();
  return (
    <>
      <Head title="내 정보" />
      <main className="main">
        <section className="card">
          <div className="row" style={{ gap: 12 }}><span className="av" style={{ width: 48, height: 48, fontSize: 18 }}>{(user?.display_name ?? "선생님")[0]}</span><div className="f1"><p className="hl">{user?.display_name ?? "선생님"}</p><p className="fn">선생님</p></div></div>
        </section>
        <section className="card flush"><div className="list">
          <Row t="계정 관리" m="소속 · 카카오 연결 · 탈퇴" to="/account" />
        </div></section>
      </main>
    </>
  );
}
