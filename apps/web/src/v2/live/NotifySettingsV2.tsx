import { LoadFail, Fail } from "./OnState";
import { useToast } from "@/components/Toast";
import { useEffect, useState } from "react";
import { useNotificationSettings, useSaveNotificationSettings } from "@/api/staff";
import { Head } from "./MoreParts";

/* ── 알림 미루는 시간 (기존 NotifySettingsPage). GET·PATCH /me/notification-settings ── */
export function NotifySettingsV2() {
  const q = useNotificationSettings();
  const save = useSaveNotificationSettings();
  const [s, setS] = useState("");
  const [e, setE] = useState("");
  useEffect(() => { if (q.data) { setS(q.data.quiet_start ?? ""); setE(q.data.quiet_end ?? ""); } }, [q.data]);
  const toast = useToast();
  const [fail, setFail] = useState({ at: "", text: "" }); /* 어느 단추에서 안 됐는지 */
  const no = (at: string, text: string) => () => setFail({ at, text: `${text} 다시 눌러 주세요.` });
  const ok = (title: string) => () => { setFail({ at: "", text: "" }); toast({ kind: "ok", title }); };
  const same = s !== "" && s === e;
  const half = (s === "") !== (e === "");
  return (
    <>
      <Head title="알림 미루는 시간" back="알림" to="/teacher/notifications" />
      <main className="main">
        {q.isError && !q.data ? <LoadFail title="정해 둔 시간을 불러오지 못했어요" onRetry={() => void q.refetch()} /> : <section className="card">
          <div className="sh"><h2>이 시간에는 알림을 미뤄요</h2></div>
          <div className="row" style={{ gap: 8 }}>
            <label className="f1"><span className="cap">시작</span><input type="time" className="field" style={{ width: "100%", marginTop: 4 }} value={s} onChange={(x) => setS(x.target.value)} /></label>
            <label className="f1"><span className="cap">끝</span><input type="time" className="field" style={{ width: "100%", marginTop: 4 }} value={e} onChange={(x) => setE(x.target.value)} /></label>
          </div>
          <p className="cap">{same ? "시작과 끝이 같을 수 없어요" : half ? "시작과 끝을 모두 정해 주세요" : "이 시간 알림은 끝날 때 한 번에 와요. 아이 안전 알림은 바로 와요."}</p>
          <div className="row" style={{ gap: 8 }}>
            <button type="button" className="btn gray f1" onClick={() => { setS(""); setE(""); }}>비우기</button>
            <button type="button" className="btn pri f1" disabled={!q.data || same || half || save.isPending} onClick={() => save.mutate({ quiet_start: s || null, quiet_end: e || null }, { onSuccess: ok("저장했어요"), onError: no("save", "저장하지 못했어요.") })}>저장</button>
          </div>
          {fail.at === "save" && <Fail>{fail.text}</Fail>}
        </section>}
      </main>
    </>
  );
}
