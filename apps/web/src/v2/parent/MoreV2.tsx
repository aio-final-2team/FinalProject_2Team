import { calendarDate } from "@/domain/calendar";
import { notificationPath } from "@/domain/notificationTarget";
import { EventRow, MonthCal, ScheduleList, useSchedule } from "../MonthCal";
import { distinctNotifications } from "@/api/notifications";
import { setTheme, useTheme } from "@/app/theme";
/* 학부모 v2 · 전체(P10)와 알림(P9). 캔버스 형태 그대로.
   전체에는 내 정보 시트에 있던 것(내 AI 기억·동의·계정·로그아웃)이 들어온다(12/22 성주). */
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { useDocument, type Chunk, type Doc } from "@/api/documents";
import { docKind, docTitle } from "@/domain/docTitle";
import { Markdown } from "@/components/Markdown";
import { useSession } from "@/app/session";
import { useNotifications, useReadNotification, type Notification } from "@/api/notifications";
import { groupParentAlerts, type AlertLine } from "./alertLines";
import { usePushOpen } from "@/app/usePushOpen";
import { kstDate, kstDay, useCalendar } from "@/api/staff";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { nameI } from "@/domain/notes";
import { Av, BackTop, Ic } from "./ParentV2Layout";
import { hm, md, useChild, useTodayBooking, useTodayRequests } from "./data";
import { BState } from "./BState";
import { OrgCallCard, OrgCallRow } from "./OrgCall";

/** '전체'에서 이 말로 찾으면 전화 줄이 나온다(찾기 전에는 늘 보인다) */
const CALL = "원에 전화하기 전화번호 대표번호 연락처 긴급 연락";
type Row = { to: string; t: string; d?: string; ic: keyof typeof Ic; tone?: "blue" };

export function AllV2() {
  const { child } = useChild();
  const room = child?.classroom_name ?? undefined;
  const { consult } = useTodayRequests(child?.id);
  const booking = useTodayBooking(consult?.id);
  const { theme } = useTheme();
  const { signOut } = useSession();
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const next = (useCalendar(kstDate(0), kstDate(30)).data ?? [])[0];
  const name = child ? nameI(child.display_name) : "우리 아이";
  const groups = useMemo(() => {
    const g: { name: string; rows: Row[] }[] = [
      { name, rows: [
        { to: "/parent/consultations", ic: "tConsult", t: "상담", d: booking ? `오늘 ${hm(booking.booking.period.start)} 예약 있음` : undefined },
        { to: "/parent/all/care-history", ic: "tMed", t: "하원·투약 기록", d: "지난 요청과 처리 결과" },
        ...(SHOW_OPTIONAL_FEATURES ? [{ to: "/parent/bus", ic: "bus" as const, t: "통학버스", d: "운행 중일 때는 홈 맨 위에도 떠요" }] : []),
        { to: "/parent/child", ic: "photo", t: `${name} 사진`, d: "선생님이 보낸 사진과 성장 영상" },
        { to: "/parent/memory#allergy", ic: "shield", t: "알레르기 관리", d: "등록된 알레르기 확인하고 고치기" },
      ] },
      { name: "원", rows: [
        /* 선생님 전체와 같은 이름·순서. 원 소식은 피드 탭에 있어 여기서 뺌(12/29 성주) */
        { to: "/parent/all/meals", ic: "menu", t: "식단표" },
        { to: "/parent/all/docs", ic: "letter", t: "가정통신문" },
        { to: "/parent/schedule", ic: "tConsult", t: "원 일정", d: next ? `${md(next.date)} ${next.title}` : "선생님이 확인한 원 일정" },
      ] },
      { name: "설정", rows: [
        { to: "/parent/memory", ic: "spark", tone: "blue", t: "유치온이 기억한 내용", d: "알레르기·돌봄 메모, 상담과 연락" },
        { to: "/parent/all/consents", ic: "shield", t: "보호자 동의 내역" },
        ...(child ? [{ to: `/parent/children/${child.id}/face-enrollment`, ic: "person" as const, t: "아이 얼굴 등록", d: "등록 내역 · 다시 등록 · 지우기" }] : []),
        { to: "/parent/all/me", ic: "person", t: "내 정보", d: "이름 · 소속 · 계정 관리" },
      ] },
    ];
    const k = q.trim();
    /* 찾을 때는 아래 메뉴에 있는 화면도 나온다(12/30 QA: "묻고 전하기"를 찾으면 없다고 나옴). 평소에는 메뉴와 겹쳐서 넣지 않는다 */
    if (k) g.unshift({ name: "메뉴", rows: [
      { to: "/parent/home", ic: "home", t: "홈", d: "오늘 알림장, 하원·투약" },
      { to: "/parent/feed", ic: "feed", t: "피드", d: "원 소식과 우리 반 글" },
      { to: "/parent/buddy", ic: "tInquiry", t: "묻고 전하기", d: "알림장 질문, 문의·상담, 하원·투약 부탁" },
      { to: "/parent/requests", ic: "req", t: "요청", d: "선생님께 보낸 글과 답" },
      { to: "/parent/notifications", ic: "bell", t: "알림", d: "지금까지 온 알림" },
    ] });
    return g.map((x) => ({ ...x, rows: k ? x.rows.filter((r) => (r.t + (r.d ?? "")).includes(k)) : x.rows, call: x.name === "원" && CALL.includes(k) })).filter((x) => x.rows.length || x.call);
  }, [q, name, booking, next, child]);

  return (
    <>
      <header className="top" style={{ flexDirection: "column", alignItems: "stretch", gap: 10 }}>
        <div><h1 className="ttl">전체</h1>{child && <p className="sub">{[`${name} 보호자`, room].filter(Boolean).join(" · ")}</p>}</div>
        <label className="search" role="search">{Ic.search}<input value={q} onChange={(e) => setQ(e.target.value)} placeholder="기능 이름으로 찾기 (예: 일정, 동의)" aria-label="기능 찾기" style={{ flex: 1, border: 0, outline: 0, background: "transparent", font: "inherit", color: "var(--ink)", minWidth: 0 }} /></label>
      </header>
      <main className="body">
        {groups.map((g) => (
          <section key={g.name} className="grp">
            <p className="sec">{g.name}</p>
            <div className="card flush">
              <div className="list">
                {g.rows.map((r) => <Link key={r.to} className="li" to={r.to}><span className={`ibx${r.tone ? ` ${r.tone}` : ""}`} aria-hidden="true">{Ic[r.ic]}</span><div className="grow"><p className="t">{r.t}</p>{r.d && <p className="d">{r.d}</p>}</div><span className="chv" aria-hidden="true">{Ic.chev}</span></Link>)}
                {g.call && <OrgCallRow />}
                {g.name === "설정" && !q.trim() && <div className="li" style={{ cursor: "default" }}><div className="grow"><p className="t">화면 모드</p></div><div className="seg" role="radiogroup" aria-label="화면 모드">{(["light", "dark"] as const).map((t) => <button key={t} type="button" role="radio" aria-checked={theme === t} className={theme === t ? "on" : ""} onClick={() => setTheme(t)}>{t === "light" ? "라이트" : "다크"}</button>)}</div></div>}
              </div>
            </div>
          </section>
        ))}
        {!groups.length && <p className="small" style={{ textAlign: "center" }}>'{q.trim()}'에 맞는 기능이 없어요.</p>}
        {/* 로그아웃은 전체 맨 아래에(12/24 성주: 내 정보 안에 숨지 않게). 넓은 화면은 옆 메뉴 맨 아래에 있어 여기서는 감춘다 */}
        <button type="button" className="btn ghost all-out" onClick={() => { signOut(); nav("/login"); }}>로그아웃</button>
      </main>
    </>
  );
}

/** 알림 줄의 동그라미 아이콘: 무슨 소식인지에 맞춘다 */
const alertIcon = (n: Notification): keyof typeof Ic =>
  n.kind === "org_post" ? "news" : n.kind === "bus_arriving" ? "bus" : n.kind === "class_photo_published" ? "photo"
  : n.kind.startsWith("consult") || n.kind.startsWith("class_meetup") ? "tConsult"
  : n.kind.startsWith("note_") || n.subject_type === "daily_note" ? "news"
  : n.request_id || n.kind === "feed_comment" ? "tInquiry" : "bell";

/* 12/23 알림(벤치마킹: iOS 알림 묶음·토스 알림함). 학부모 알림은 모두 바로 오고(기획서 F2), 화면에서만 날짜별로 묶는다.
   - 같은 날 버스 도착 알림은 한 줄로 합쳐 시각만 나열한다.
   - 투약·귀가·요청 처리 알림은 합치지 않고 한 건씩(진행 상황은 홈 두 칸, 알림은 '선생님이 처리했어요' 결과). */
type Line = AlertLine;
const dayTitle = (d: string) => d === kstDate(0) ? "오늘" : d === kstDate(-1) ? "어제" : `${md(d)} (${"일월화수목금토"[new Date(`${d}T12:00:00Z`).getUTCDay()]})`;

export function AlertsV2() {
  const list = useNotifications();
  const read = useReadNotification();
  const nav = useNavigate();
  const [unavailable, setUnavailable] = useState(false);
  const { pick, kids } = useChild();
  const items = distinctNotifications(list.data?.items ?? []);
  const day = (n: Notification) => kstDay(n.deliver_after);
  const groups: { d: string; items: Notification[] }[] = [];
  for (const n of items) { const d = day(n); let g = groups.find((x) => x.d === d); if (!g) { g = { d, items: [] }; groups.push(g); } g.items.push(n); }
  /* 눌렀을 때 갈 곳. 갈 곳이 없는 알림(얼굴 확인 알림 같은)은 null이고 눌리는 것처럼 보이지 않게 칸만 그린다 */
  const where = (n: Notification): string | null =>
    n.target ? notificationPath(n, "parent") : n.kind === "consultation_starting" && n.request_id ? `/parent/consultations/${n.request_id}/room` /* 곧 시작: 화상이면 들어가는 방, 대면이면 시간·장소 */
    : n.kind === "class_photo_published" ? "/parent/child"
    : n.kind === "join_approved" ? "/parent/home"
    : n.request_id ? `/parent/requests/${n.request_id}`
    : n.subject_type === "daily_note" || n.kind.startsWith("note_") ? `/parent/notes/${day(n)}`
    : n.kind === "bus_arriving" ? "/parent/bus"
    /* 요청·알림장에 매이지 않은 알림은 그 소식이 있는 피드로 보낸다 */
    : n.kind === "org_post" && n.subject_id ? `/parent/feed?tab=org&post=${n.subject_id}`
    : n.kind === "feed_comment" ? `/parent/feed?post=${n.subject_id}` /* 어느 칸의 글인지는 피드가 찾는다 */
    : n.kind.startsWith("class_meetup") ? "/parent/feed?tab=meetup"
    : null;
  const go = (l: Line) => {
    const n = l.n;
    if (l.times) items.filter((x) => x.kind === "bus_arriving" && day(x) === day(n) && !x.read_at).forEach((x) => read.mutate(x.id));
    else if (!n.read_at) read.mutate(n.id);
    setUnavailable(false);
    if (n.target?.kind === "unavailable") { setUnavailable(true); return; }
    const to = where(n);
    if (!to) return;
    if (n.target?.child_id) pick(n.target.child_id);
    if (n.kind === "class_photo_published" && n.subject_type === "child" && n.subject_id) pick(n.subject_id);
    nav(to);
  };
  usePushOpen(list, (n) => go({ n, unread: !n.read_at }));
  const base = (n: Notification) => n.kind === "note_sent" ? "알림장이 왔어요" : n.kind === "bus_arriving" ? "버스 도착 알림" : n.title;
  /* 아이가 둘 이상이면 어느 아이 소식인지 앞에 붙인다 */
  const title = (n: Notification) => kids.length > 1 && n.child_name ? `${n.child_name} · ${base(n)}` : base(n);
  return (
    <>
      <BackTop to="/parent/home" label="홈" title="알림" />
      {unavailable && <p role="alert" className="body">지워졌거나 지금은 볼 수 없는 내용이에요.</p>}
      <main className="body">
        {list.isPending ? <div className="skel" /> : list.isError ? (
          <BState face="sorry"><h3>알림을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => list.refetch()}>다시 불러오기</button></BState>
        ) : !groups.length ? <BState face="guide"><h3>아직 받은 알림이 없어요</h3></BState> : groups.map((g) => (
          <section key={g.d} className="pweek">
            <p className="pweek-t">{dayTitle(g.d)}</p>
            <div className="card rlist">
              {groupParentAlerts(g.items).map((l) => {
                const Row = where(l.n) || l.n.target?.kind === "unavailable" ? "button" : "div"; /* 갈 곳이 없는 알림은 버튼이 아니라 칸 */
                return (
                  <Row key={l.n.id} {...(Row === "button" ? { type: "button" as const } : { style: { cursor: "default" } })} className={`rrow nline2${l.unread ? " unread" : ""}`} onClick={() => go(l)}>
                    <span className="nic" aria-hidden="true">{Ic[alertIcon(l.n)]}</span>
                    <span className="rmain">
                      <b>{title(l.n)}</b>
                      <span className="rst">{l.times ? [...l.times].reverse().join(" · ") : [l.n.request_title && `“${l.n.request_title}”`, l.n.body, hm(l.n.deliver_after)].filter(Boolean).join(" · ")}</span>
                    </span>
                    {l.unread ? <span className="unread" aria-label="읽지 않음" /> : <span />}
                  </Row>
                );
              })}
            </div>
          </section>
        ))}
      </main>
    </>
  );
}

/** 원 일정(12/23 벤치마킹: Google·Apple 캘린더 목록): 달별로 묶고, 줄은 날짜·제목·남은 날. 출처는 맨 아래 한 줄로 모은다 */
export function ScheduleV2() {
  const today = kstDate(0);
  const s = useSchedule(today, calendarDate(useSearchParams()[0].get("date")));
  const rows = s.rows.map((e) => ({ e, node: (
    <EventRow key={`${e.occasion ?? e.event_id ?? e.document_id}:${e.date}`} e={e} today={today} to={`/parent/notice/${e.document_id}`}
      warn={e.conflict && e.conflict_dates?.length ? `통신문마다 날짜가 달라요(${e.conflict_dates.map(md).join(", ")}). 선생님께 확인해 주세요.` : undefined} />
  ) }));
  return (
    <>
      <BackTop to="/parent/all" label="전체" title="원 일정" sub="원에서 확정한 일정이에요. 누르면 원문이 열려요." />
      <main className="body">
        <MonthCal s={s} />
        <ScheduleList s={s} rows={rows} fail={<BState face="sorry"><h3>일정을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => void s.q.refetch()}>다시 불러오기</button></BState>} />
        <OrgCallCard />
      </main>
    </>
  );
}

/** 원에서 확인 중인 값 뒤에 '확인 중'을, 맞지 않다고 정한 값 뒤에 '바뀌었어요'를 붙인다. 이름을 가린 줄이라 값을 못 찾으면 줄 끝에 붙인다 */
const markChecking = (c: Chunk, checking: Doc["checking"] = []) => c.content.split("\n").map((text, i) => checking
  .filter((at) => at.index === c.index && at.line === i + 1)
  .reduce((line, { value, changed }) => {
    const mark = changed ? "(바뀌었어요)" : "(확인 중)";
    return line.includes(value) ? line.replace(value, () => value + mark) : `${line} ${mark}`;
  }, text)).join("\n");

/** 본문 첫 줄이 제목과 같으면 뺀다(선생님 DocumentV2와 같은 규칙). '확인 중' 표시는 원문 줄 번호로 붙으므로 표시를 붙인 글에서 뺀다 */
function dropTitle(text: string, titles: string[]) {
  const [first, ...rest] = text.trimStart().split("\n");
  return titles.includes(first.replace(/^#+\s*/, "").trim()) ? rest.join("\n").trim() : text;
}

/** 원 일정의 출처 통신문 원문(12/24). 데이터는 GET /documents/{id}: 보호자가 볼 수 있는 사용 중 자료만 서버가 준다 */
export function NoticeV2() {
  const { id } = useParams();
  const q = useDocument(id);
  const from = useSearchParams()[0].get("from");
  const back = from === "meals" ? { to: "/parent/all/meals", label: "식단표" } : from === "docs" ? { to: "/parent/all/docs", label: "가정통신문" } : { to: "/parent/schedule", label: "원 일정" };
  const d = q.data;
  const chunks = (d?.chunks ?? []).filter((c) => !c.suspicious && c.content.trim());
  return (
    <>
      <BackTop {...back} title={d ? docTitle(d) : from === "meals" ? "식단표" : "가정통신문"} sub={(d && docKind(d)) ?? undefined} />
      <main className="body">
        {q.isPending ? <div className="skel" /> : q.isError || !d ? (
          <BState face="sorry"><h3>자료를 열지 못했어요</h3></BState>
        ) : (
          <section className="card" style={{ display: "grid", gridTemplateColumns: "minmax(0,1fr)", gap: 12, padding: 16 }}>
            {d.checking?.some((at) => !at.changed) && <p className="small" role="note" style={{ margin: 0 }}>원에서 확인하고 있는 내용이 있어요. 아래에 '확인 중'이라고 적힌 곳이에요.</p>}
            {chunks.map((c, i) => ({ index: c.index, text: i ? markChecking(c, d.checking) : dropTitle(markChecking(c, d.checking), [d.title, docTitle(d)]) })).filter((c) => c.text.trim()).map((c) => <Markdown key={c.index} text={c.text} />)}
          </section>
        )}
        <OrgCallCard />
      </main>
    </>
  );
}

/** 내 정보: 선생님 '알림 설정 · 내 정보'(MeV2)와 같은 구성(화면 모드·로그아웃·동의 내역은 전체에 바로). 알림 받는 시간 API는 교직원 전용이라 학부모에는 없다 */
export function MeV2() {
  const { user } = useSession();
  const { child, kids } = useChild();
  const room = child?.classroom_name ?? undefined;
  const who = child ? `${nameI(child.display_name)} 보호자` : "보호자";
  return (
    <>
      <BackTop to="/parent/all" label="전체" title="내 정보" />
      <main className="body">
        <section className="card" style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
          <Av name={user?.display_name ?? who} />
          <div style={{ minWidth: 0 }}>
            <h3>{user?.display_name ?? who}</h3>
            <p className="small" style={{ margin: 0 }}>{[user?.display_name && user.display_name !== who ? who : "보호자", room, kids.length > 1 ? `아이 ${kids.length}명` : null].filter(Boolean).join(" · ")}</p>
          </div>
        </section>
        <div className="card flush">
          <div className="list">
            <Link className="li" to="/parent/all/account"><span className="ibx" aria-hidden="true">{Ic.person}</span><div className="grow"><p className="t">계정 관리</p><p className="d">소속 · 카카오 연결 · 탈퇴</p></div><span className="chv" aria-hidden="true">{Ic.chev}</span></Link>
          </div>
        </div>
      </main>
    </>
  );
}
