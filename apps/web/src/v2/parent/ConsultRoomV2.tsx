/* 학부모 v2 상담 방: 확정된 상담 하나를 연다. 캔버스 '화상 상담' 줄(열리기 전 → 들어가기 전 → 화상 중)과 예외(권한 거부·시간 지남·대면으로 바뀜·들어갈 수 없음)를 따른다.
   화상 접속은 POST /consultations/{booking_id}/join. 시작 10분 전부터 끝난 뒤 30분까지 열리고, 방 주소는 앱 안(iframe)에 띄운다(12/22 태웅님 답: 우리 Jitsi 서버는 끊김 제한 없음). */
import { isCancelled } from "@/domain/status";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "@/api/client";
import { useRequest } from "@/api/requests";
import { kstDate, kstDay } from "@/api/staff";
import { askMedia, jitsiRoomUrl, useConsultCancel } from "@/api/consult";
import { useSheetBack } from "@/components/useSheetBack";
import { dropDraft, useDraft } from "@/lib/draft";
import { useOnce } from "./once";
import waitingUrl from "@/assets/brand/buddy-waiting.svg";
import guideUrl from "@/assets/brand/buddy-guide.svg";
import doneUrl from "@/assets/brand/buddy-done.svg";
import { BackTop, Ic, useBackTo } from "./ParentV2Layout";
import { useDragDismiss, useSheetClose } from "./motion";
import { useKidPrefix } from "./Todo";

type Booking = { id: string; room: string; period: { start: string; end: string }; mode?: "in_person" | "video"; expected_end_at?: string | null; expected_start_at?: string | null; recording_started_at?: string | null };
type Join = { room_url: string; provider: "mock" | "jitsi"; opens_at: string; closes_at: string };

const MIN = 60_000;
/** 앱(Capacitor)인지 브라우저인지: 권한 다시 켜는 길이 달라서 안내를 나눈다 */
const NATIVE = !!(globalThis as { Capacitor?: { isNativePlatform?: () => boolean } }).Capacitor?.isNativePlatform?.();
/** 시각은 다른 화면과 같이 16:00 꼴로(12/25) */
const t = (iso: string | number) => new Date(iso).toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false });
const day = (iso: string) => (kstDay(iso) === kstDate(0) ? "오늘" : new Date(iso).toLocaleDateString("ko-KR", { timeZone: "Asia/Seoul", month: "long", day: "numeric", weekday: "short" }));

/** 서버가 취소·다시 잡기를 받는 마지막 때: 예정 시작, 앞 상담이 늦어지면 늦춰진 예상 시작(cancellation._started) */
const changeUntil = (b: Booking) => Math.max(Date.parse(b.period.start), b.expected_start_at ? Date.parse(b.expected_start_at) : 0);

function useNow(step = 30_000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const h = setInterval(() => setNow(Date.now()), step); return () => clearInterval(h); }, [step]);
  return now;
}

export function ConsultRoomV2() {
  const { requestId = "" } = useParams();
  const d = useRequest(requestId).data;
  const b = (d?.consultation?.booking ?? null) as Booking | null;
  const kid = useKidPrefix()(d?.request.child_name);
  const title = d?.request.title ?? "상담";
  const back = useBackTo({ to: "/parent/consultations", label: "상담" });

  if (!d) return <><BackTop {...back} title="상담" /><main className="body"><div className="skel" /></main></>;
  const st = d.request.status;
  const cancelled = isCancelled(d.request);
  if (st === "rejected") return (
    <><BackTop {...back} title={title} />
      <main className="body"><State img={guideUrl} title={cancelled ? "상담이 취소됐어요" : "이번 상담은 진행하지 않아요"} body="자세한 내용은 상담 대화에서 확인해 주세요." />
        <Link className="cbtn soft" to={`/parent/requests/${requestId}`}>상담 대화 보기</Link></main></>
  );
  if (!b) return (
    <><BackTop {...back} title={title} />
      <main className="body"><State img={guideUrl} title="아직 확정된 시간이 없어요" body="선생님이 시간을 정하면 여기서 볼 수 있어요." />
        <Link className="cbtn soft" to={`/parent/requests/${requestId}`}>상담 대화 보기</Link></main></>
  );
  if (b.mode !== "video") return <InPerson b={b} kid={kid} title={title} requestId={requestId} back={back} />;
  return <Video b={b} kid={kid} title={title} requestId={requestId} back={back} />;
}

function InPerson({ b, kid, title, requestId, back }: { b: Booking; kid: string; title: string; requestId: string; back: { to: string; label: string } }) {
  const now = useNow();
  const endIso = b.expected_end_at ?? b.period.end; /* 12/23 늦어짐: 서버가 준 끝 시각을 따른다 */
  const past = now > new Date(endIso).getTime();
  return (
    <>
      <BackTop {...back} title={title} sub={`${kid}${past ? "상담 · 시간 지남" : "상담 · 예약 확정"}`} />
      <main className="body">
        <section className="card cbig">
          <p className="cday">{day(b.period.start)}</p>
          <p className="ctime">{t(b.period.start)}</p>
          <p className="muted">{t(endIso)}까지</p>
          <div className="ckv"><span>방식</span><b>대면</b></div>
          {b.room && <div className="ckv"><span>장소</span><b>{b.room}</b></div>}
        </section>
        {!past && b.expected_start_at && <p className="cnote" role="status">앞 상담이 길어져 {t(b.expected_start_at)}쯤 시작해요</p>}
        {past
          ? <><p className="cnote">상담 시간이 지났어요. 더 할 말이 있으면 이 상담에 이어서 남겨 주세요</p><Link className="cbtn soft" to={`/parent/requests/${requestId}`}>이어서 말하기</Link></>
          : <><p className="cnote">기록을 위해 상담을 녹음할 수도 있어요. 녹음하면 선생님이 시작할 때 먼저 말씀드려요.</p><p className="cnote">선생님이 화상으로 바꾸면 알림으로 알려 드려요</p><Link className="cbtn soft" to={`/parent/requests/${requestId}`}>선생님께 할 말 남기기</Link><ChangeLink b={b} kid={kid} requestId={requestId} /></>}
      </main>
    </>
  );
}

function Video({ b, kid, title, requestId, back }: { b: Booking; kid: string; title: string; requestId: string; back: { to: string; label: string } }) {
  const now = useNow();
  const start = new Date(b.period.start).getTime();
  const end = new Date(b.expected_end_at ?? b.period.end).getTime(); /* 12/23 늦어짐: 서버가 준 끝 시각 */
  const opens = start - 10 * MIN;
  const closes = end + 30 * MIN;
  const [denied, setDenied] = useState(false);
  const [room, setRoom] = useState<Join | null>(null);
  const join = useMutation({ mutationFn: () => api<Join>(`/api/v1/consultations/${b.id}/join`, { method: "POST" }) });
  const err = join.error instanceof ApiError ? join.error : null;

  const enter = async () => {
    setDenied(false);
    if (!(await askMedia())) { setDenied(true); return; }
    join.mutate(undefined, { onSuccess: setRoom });
  };

  if (room) return <Call requestId={requestId} room={room} start={start} end={end} extendedTo={b.expected_end_at ?? null} recording={!!b.recording_started_at} onLeave={() => setRoom(null)} />;

  const when = `${day(b.period.start)} ${t(start)} ~ ${t(end)}`;
  const sub = `${kid}${when}`;
  const talk = <Link className="cbtn link" to={`/parent/requests/${requestId}`}>선생님께 할 말 남기기</Link>;

  if (denied) return (
    <><BackTop {...back} title="화상 상담" sub={sub} />
      <main className="body">
        <State img={guideUrl} title="카메라와 마이크를 쓸 수 없어요" body="선생님과 화상으로 이야기하려면 허용이 필요해요." />
        <ol className="card csteps">{(NATIVE
          ? ["휴대폰 설정을 열어요", "유치온에서 카메라와 마이크를 켜요", "돌아와서 다시 시도를 눌러요"]
          : ["주소창 왼쪽의 사이트 설정을 눌러요", "카메라와 마이크를 허용으로 바꿔요", "다시 시도를 눌러요"]).map((x) => <li key={x}>{x}</li>)}</ol>
        <button type="button" className="cbtn main" onClick={enter}>다시 시도</button>
      </main></>
  );

  if (err?.status === 403) return (
    <><BackTop {...back} title="화상 상담" sub={sub} />
      <main className="body"><State img={guideUrl} title="이 상담에는 들어갈 수 없어요" body="지금 연결된 보호자만 들어갈 수 있어요." />{talk}</main></>
  );

  if (now > closes || err?.status === 409) return (
    <><BackTop {...back} title="화상 상담" sub={sub} />
      <main className="body">
        {now > end
          ? <State img={doneUrl} title="상담을 마쳤어요" body="더 할 말이 있으면 이 상담에 이어서 남겨 주세요." />
          : <State img={guideUrl} title="지금은 들어갈 수 없어요" body="아직 열리지 않았거나 상담 방식이 바뀌었을 수 있어요. 시작 10분 전부터 들어갈 수 있어요." />}
        {/* 409는 너무 이르거나(서버 시각 기준) 대면으로 바뀐 경우. 끝나기 전이면 다시 시도할 수 있게 한다 */}
        {now <= end && <button type="button" className="cbtn main" onClick={() => join.reset()}>다시 확인하기</button>}
        <Link className="cbtn soft" to={`/parent/requests/${requestId}`}>이어서 말하기</Link>
      </main></>
  );

  const early = now < opens;
  const left = Math.max(0, Math.ceil((start - now) / MIN));
  return (
    <>
      <BackTop {...back} title="화상 상담" sub={`${kid}${title} · ${when}`} />
      <main className="body">
        <State
          img={waitingUrl}
          title={early ? "아직 들어갈 수 없어요" : left > 0 ? `${left}분 뒤 시작해요` : "지금 상담 시간이에요"}
          body={early ? `${t(opens)}부터 들어갈 수 있어요.` : "지금 들어가서 선생님을 기다릴 수 있어요."}
        />
        <section className="card clist">
          <p className="chead">들어가기 전에</p>
          <p className="crow"><b>카메라와 마이크</b><span>들어가면 사용을 물어봐요. 허용해 주세요.</span></p>
          <p className="crow"><b>조용한 곳</b><span>이어폰을 쓰면 더 잘 들려요.</span></p>
          <p className="crow"><b>와이파이</b><span>데이터로도 되지만 끊길 수 있어요.</span></p>
          {/* 12/23 #681 1번: 녹음 줄은 선생님이 녹음을 켰을 때만(recording_started_at). 녹음하지 않으면 줄도 없다 */}
          {b.recording_started_at && <p className="crow"><b>녹음</b><span>선생님이 기록을 위해 녹음하고 있어요.</span></p>}
        </section>
        {b.expected_start_at && <p className="cnote" role="status">앞 상담이 길어져 {t(b.expected_start_at)}쯤 시작해요</p>}
        <p className="cnote">상담이 끝나고 30분까지 다시 들어올 수 있어요</p>
        <div className="cbar">
          {early
            ? <span className="cbtn off">{t(opens)}에 열려요</span>
            : <button type="button" className="cbtn main" onClick={enter} disabled={join.isPending}>{Ic.video}{join.isPending ? "들어가는 중" : "들어가기"}</button>}
          {talk}
        </div>
        {/* #681 태웅님 3번: 403·409는 위에서 따로 안내하고, 서버 오류(500)·연결 끊김은 여기서 알린다 */}
        {join.isError && err?.status !== 403 && err?.status !== 409 && <p className="err" style={{ textAlign: "center" }} role="alert">들어가지 못했어요. 다시 눌러 주세요.</p>}
        {/* 시작 전에만: 시작하면 서버가 409로 막는다(3.70) */}
        <ChangeLink b={b} kid={kid} requestId={requestId} />
      </main>
    </>
  );
}

/** 화상 중: 방 주소를 앱 안에 띄우고, 위에 남은 시간과 '끝나기 10분 전' 띠 하나만 둔다 */
function Call({ requestId, room, start, end, extendedTo, recording, onLeave }: { requestId: string; room: Join; start: number; end: number; extendedTo: string | null; recording: boolean; onLeave: () => void }) {
  /* 12/23 #681 1번: 선생님이 녹음을 켠 동안만 띠를 보인다. 닫으면 접고, 다시 켜지면 또 보인다(요청 상세 15초 새로고침) */
  const [recHidden, setRecHidden] = useState(false);
  useEffect(() => { if (!recording) setRecHidden(false); }, [recording]);
  /* 12/23 성주: 선생님이 녹음을 켜면 보호자 화면에도 곧 '녹음 중'이 떠야 한다. 화상 중에는 5초마다 예약 상태를 다시 본다 */
  const qc = useQueryClient();
  useEffect(() => { const h = window.setInterval(() => qc.invalidateQueries({ queryKey: ["request", requestId] }), 5_000); return () => window.clearInterval(h); }, [qc, requestId]);
  const now = useNow(15_000);
  const left = Math.ceil((end - now) / MIN);
  const ending = now >= start && left > 0 && left <= 10;
  const [online, setOnline] = useState(() => navigator.onLine);
  const [lost, setLost] = useState(false);
  const [ask, setAsk] = useState(false);
  /* 뒤로: 나갈지 먼저 묻고, 묻는 창이 떠 있으면 창만 닫는다. 잘못 눌러 상담이 끊기지 않게 */
  useSheetBack(true, () => setAsk((v) => !v), true);
  const [key, setKey] = useState(0);
  const [popped, setPopped] = useState(false);
  useEffect(() => {
    const off = () => { setOnline(false); setLost(true); };
    const on = () => setOnline(true);
    window.addEventListener("offline", off);
    window.addEventListener("online", on);
    return () => { window.removeEventListener("offline", off); window.removeEventListener("online", on); };
  }, []);
  return (
    <div className="ccall">
      <header className="ccall-top">
        <div><b>화상 상담</b><span>{left > 0 ? `${left}분 남았어요` : "끝날 시간이 지났어요"}</span></div>
      </header>
      {/* 녹음 중이면 늘 보인다. ✕를 누르면 긴 안내만 접고 '녹음 중' 작은 칩은 남긴다(선생님 화면과 같이 양쪽에서 확인) */}
      {!lost && (recording || extendedTo || ending) && (
        <div className="cchips">
          {recording && (recHidden
            ? <p className="cchip" role="status"><span className="rec-dot" aria-hidden />녹음 중</p>
            : <p className="cchip" role="status"><span className="rec-dot" aria-hidden />선생님이 기록을 위해 녹음해요<button type="button" className="cchip-x" aria-label="녹음 안내 줄이기" onClick={() => setRecHidden(true)}>✕</button></p>)}
          {extendedTo ? <p className="cchip" role="status">{t(extendedTo)}까지 이어서 상담해요</p>
            : ending ? <p className="cchip" role="status">끝나기 10분 전이에요</p> : null}
        </div>
      )}
      {lost
        ? <section className="clost" role="alert">
            <img src={guideUrl} alt="" width={72} height={72} />
            <h2>{online ? "다시 연결할 수 있어요" : "연결이 끊겼어요"}</h2>
            <p>{online ? "다시 들어가기를 누르면 상담으로 돌아가요." : "와이파이나 데이터가 켜져 있는지 확인해 주세요. 연결되면 다시 들어갈 수 있어요."}</p>
            <button type="button" className="cbtn main" disabled={!online} onClick={() => { setLost(false); setKey((k) => k + 1); }}>다시 들어가기</button>
          </section>
        : popped
        ? <section className="clost">
            <img src={waitingUrl} alt="" width={72} height={72} />
            <h2>상담 중이에요</h2>
            <p>화상 창은 따로 열려 있어요. 닫았다면 다시 열 수 있어요.</p>
            <a className="cbtn main" href={jitsiRoomUrl(room.room_url)} target="_blank" rel="noreferrer">화상 창 다시 열기</a>
            <button type="button" className="cbtn link clight" onClick={() => setPopped(false)}>여기서 보기</button>
          </section>
        : <iframe key={key} className="cframe" src={jitsiRoomUrl(room.room_url)} title="화상 상담" allow="camera; microphone; fullscreen; display-capture; autoplay" />}
      {/* 12/23 성주: 나가기는 선생님 화면처럼 아래 막대에. 마이크·카메라는 화상 화면 안 Jitsi 막대에 있다 */}
      <div className="cbar-call">
        <button type="button" className="cend" onClick={() => setAsk(true)}>
          <span><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d="M4 14c5-5 11-5 16 0l-2 2-3-1v-2a10 10 0 0 0-6 0v2l-3 1z" /></svg></span>나가기
        </button>
        {!lost && !popped && <a className="copen" href={jitsiRoomUrl(room.room_url)} target="_blank" rel="noreferrer" onClick={() => setPopped(true)}>화면이 안 보이면 새 창으로 열기</a>}
      </div>
      {ask && <LeaveSheet onLeave={onLeave} onStay={() => setAsk(false)} />}
    </div>
  );
}

/** 나가기 확인 시트: 올라온 길로 내려가고, 손잡이를 끌어 닫을 수 있다 */
function LeaveSheet({ onLeave, onStay }: { onLeave: () => void; onStay: () => void }) {
  const { closing, close } = useSheetClose(onStay);
  const { panel, grab } = useDragDismiss(close);
  /* 12/24 QA 19번: 창이 올라오는 동안 누르면 빨간 '나가기' 대신 밑의 '계속하기'가 눌려 창이 닫혔다. 다 올라온 뒤부터 누름을 받는다 */
  const [ready, setReady] = useState(false);
  useEffect(() => { const h = window.setTimeout(() => setReady(true), 400); return () => window.clearTimeout(h); }, []);
  return (
    <div className={`csheet-bg${closing ? " closing" : ""}`} onClick={ready ? close : undefined}>
      <section className="csheet" ref={panel} style={ready ? undefined : { pointerEvents: "none" }} role="dialog" aria-modal="true" aria-labelledby="cleave-t" onClick={(e) => e.stopPropagation()}>
        <div className="sgrab" aria-hidden="true" {...grab}><i /></div>
        <h2 id="cleave-t">상담에서 나갈까요?</h2>
        <p>상담이 끝나고 30분까지 다시 들어올 수 있어요.</p>
        <button type="button" className="cbtn danger" onClick={onLeave}>나가기</button>
        <button type="button" className="cbtn link" onClick={close}>계속하기</button>
      </section>
    </div>
  );
}

/* 12/23 성주: 확정 상담 취소·다시 잡기(API 146, 3.70). 이유는 5~300자, 선생님께 알림으로 그대로 가요.
   다시 잡기는 같은 대화에서 새 시간을 고르고, 그냥 취소하면 이 상담은 닫혀요. 시작한 뒤엔 서버가 409로 막아요. */
function ChangeLink({ b, kid, requestId }: { b: Booking; kid: string; requestId: string }) {
  const [open, setOpen] = useState(false);
  const now = useNow();
  // 409 뒤 시작 시각을 새로 읽어도 열린 시트의 이유·안내는 닫기 전까지 남겨요.
  if (!open && now >= changeUntil(b)) return null;
  return (
    <>
      <button type="button" className="cbtn link cchange" onClick={() => setOpen(true)}>시간 바꾸기·취소</button>
      {open && <ChangeSheet b={b} kid={kid} requestId={requestId} onDone={() => setOpen(false)} />}
    </>
  );
}

function ChangeSheet({ b, kid, requestId, onDone }: { b: Booking; kid: string; requestId: string; onDone: () => void }) {
  const nav = useNavigate();
  const qc = useQueryClient();
  const m = useConsultCancel(requestId);
  const { closing, close } = useSheetClose(onDone);
  const { panel, grab } = useDragDismiss(close);
  /* #724와 같게: 시트가 열린 동안 뒤로 가기는 시트만 닫는다 */
  useSheetBack(true, close);
  const [re, setRe] = useState(true);
  const [reason, setReason] = useDraft(`consult-change.${b.id}`); /* 시트를 닫아도 쓰던 이유가 남게 */
  const once = useOnce();
  const n = reason.trim().length;
  const ok = n >= 5 && n <= 300;
  const err = m.error instanceof ApiError ? m.error : null;
  const send = () => m.mutate({ bookingId: b.id, reason: reason.trim(), reschedule: re }, {
    onSuccess: () => { dropDraft(`consult-change.${b.id}`); setReason(""); qc.invalidateQueries({ queryKey: ["consults"] }); nav(`/parent/requests/${requestId}`, { replace: true }); },
  });
  return (
    <div className={`csheet-bg${closing ? " closing" : ""}`} onClick={close}>
      <section className="csheet cchg" ref={panel} role="dialog" aria-modal="true" aria-labelledby="cchg-t" onClick={(e) => e.stopPropagation()}>
        <div className="sgrab" aria-hidden="true" {...grab}><i /></div>
        <h2 id="cchg-t">{kid}{day(b.period.start)} {t(b.period.start)} 상담</h2>
        <div className="cchg-pick" role="radiogroup" aria-label="어떻게 할까요">
          <button type="button" role="radio" aria-checked={re} className={re ? "on" : ""} onClick={() => setRe(true)}><b>다른 시간으로 바꾸기</b><span>이 대화에서 새 시간을 다시 골라요</span></button>
          <button type="button" role="radio" aria-checked={!re} className={!re ? "on" : ""} onClick={() => setRe(false)}><b>상담 취소</b><span>이번 상담을 닫아요. 필요하면 새로 신청해요</span></button>
        </div>
        <label className="cchg-lab" htmlFor="cchg-r">선생님께 전할 이유</label>
        <textarea id="cchg-r" className="cchg-r" rows={3} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="예: 아이 병원 예약과 겹쳤어요" />
        <p className="cchg-hint">{n > 0 && n < 5 ? "5자 이상 적어 주세요" : "이유는 선생님께 알림으로 그대로 가요"}</p>
        {m.isError && <p className="cchg-err" role="alert">{err?.status === 409 ? "지금은 바꿀 수 없어요. 상담이 이미 시작됐거나 바뀌었을 수 있어요." : err?.status === 404 || err?.status === 405 ? "아직 이 기능을 쓸 수 없어요. 상담 대화로 선생님께 남겨 주세요." : "보내지 못했어요. 다시 눌러 주세요."}</p>}
        <button type="button" className={`cbtn ${re ? "main" : "danger"}`} disabled={!ok || m.isPending} onClick={() => once(send)}>{m.isPending ? "보내는 중" : re ? "시간 다시 고르기" : "상담 취소하기"}</button>
        <button type="button" className="cbtn link" onClick={close}>그대로 두기</button>
      </section>
    </div>
  );
}

function State({ img, title, body }: { img: string; title: string; body: string }) {
  return (
    <section className="card cstate">
      <img src={img} alt="" width={72} height={72} />
      <h2>{title}</h2>
      <p>{body}</p>
    </section>
  );
}
