import { Link } from "react-router";
import { useState } from "react";
import { Button } from "@/components/Button";
import { Icon } from "@/components/Icon";
import { ScreenTop } from "@/components/ScreenTop";

type Audience = "staff" | "parent";

function Page({ audience, title, sub, back, children }: { audience: Audience; title: string; sub: string; back: string; children: React.ReactNode }) {
  return (
    <div className="mx-auto max-w-[680px] px-4 pb-28 lg:pb-10">
      <ScreenTop audience={audience} back={{ to: back, label: "뒤로" }} title={title} sub={sub} />
      <div className="mt-4 flex items-center gap-2 rounded-xl border border-line bg-card px-3 py-2.5 text-footnote shadow-card">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-tint px-2.5 py-1 font-bold text-accent-ink"><Icon name="check" className="size-3.5" />화면 준비됨</span>
        <span className="text-ink2">서버 API가 머지되면 이 화면에 바로 연결해요.</span>
      </div>
      {children}
    </div>
  );
}

function Label({ children, right }: { children: React.ReactNode; right?: React.ReactNode }) {
  return <div className="mb-2.5 mt-6 flex items-center justify-between px-1"><h2 className="text-headline font-bold">{children}</h2>{right}</div>;
}

function Status({ children, tone = "blue" }: { children: React.ReactNode; tone?: "blue" | "mint" | "orange" | "gray" }) {
  const cls = tone === "mint" ? "bg-ok-tint text-ok" : tone === "orange" ? "bg-[#FFF3E5] text-[#9B5A18]" : tone === "gray" ? "bg-fill text-ink2" : "bg-tint text-accent-ink";
  return <span className={`inline-flex rounded-full px-2.5 py-1 text-caption font-bold ${cls}`}>{children}</span>;
}

function PlaceholderPhoto({ label, wide = false }: { label: string; wide?: boolean }) {
  return (
    <div className={`grid place-items-center overflow-hidden rounded-xl bg-gradient-to-br from-[#DDE9FF] via-[#F4F7FF] to-[#DDF4EF] text-center ${wide ? "aspect-[16/9]" : "aspect-square"}`}>
      <span className="grid gap-1 text-caption font-semibold text-ink2"><Icon name="photo" className="mx-auto size-6 text-accent" />{label}</span>
    </div>
  );
}

function LockedAction({ children, reason = "API 연결 후 사용할 수 있어요" }: { children: React.ReactNode; reason?: string }) {
  return <Button className="w-full" lockedReason={reason}>{children}</Button>;
}

export function TeacherPhotoWorkspace() {
  const [faceChoice, setFaceChoice] = useState<string | null>(null);
  const [showAllKids, setShowAllKids] = useState(false);
  const [useInNote, setUseInNote] = useState(false);
  const [noteRepresentative, setNoteRepresentative] = useState<string | null>(null);
  const candidates = [{ name: "하늘", score: "72%" }, { name: "바다", score: "15%" }, { name: "노을", score: "6%" }];
  const classKids = ["하늘", "바다", "노을", "가온", "윤슬", "지아", "지안", "서준"];
  return (
    <Page audience="staff" back="/teacher/home" title="오늘 사진 정리" sub="사진을 아이별로 나누고 가정에 보낼 사진을 확인해요">
      <Label right={<Status>오늘</Status>}>사진 올리기</Label>
      <section className="rounded-2xl border-2 border-dashed border-line bg-card p-5 text-center shadow-card">
        <span className="mx-auto grid size-12 place-items-center rounded-2xl bg-tint text-accent-ink"><Icon name="photo" className="size-6" /></span>
        <h3 className="mt-3 text-headline font-bold">오늘 찍은 사진을 한 번에 올려요</h3>
        <p className="mt-1 text-footnote leading-relaxed text-ink2">최대 20장 · JPEG, PNG, WebP<br />사진 AI가 흐린 사진과 얼굴을 먼저 정리해요.</p>
        <div className="mt-4"><LockedAction>사진 선택하기</LockedAction></div>
      </section>

      <Label right={<Status tone="gray">정리 결과 미리보기</Status>}>AI가 나눠 보여 줄 묶음</Label>
      <div className="grid grid-cols-2 gap-2">
        {[["아이별 사진", "12장", "mint"], ["확인할 얼굴", "2명", "orange"], ["흐린 사진", "3장", "gray"], ["아이가 안 보이는 사진", "4장", "blue"]].map(([title, value, tone]) => (
          <section key={title} className="rounded-2xl bg-card p-4 shadow-card">
            <Status tone={tone as "blue" | "mint" | "orange" | "gray"}>{title}</Status>
            <strong className="mt-3 block text-title font-bold tabular-nums">{value}</strong>
          </section>
        ))}
      </div>

      <Label right={<span className="text-footnote text-ink2">후보 3명까지</span>}>확인할 얼굴</Label>
      <section className="rounded-2xl bg-card p-4 shadow-card">
        <div className="grid grid-cols-[96px_1fr] gap-3">
          <PlaceholderPhoto label="얼굴 영역" />
          <div className="min-w-0">
            <Status tone="orange">선생님 확인 필요</Status>
            <h3 className="mt-2 text-callout font-bold">누구인지 조금 애매해요</h3>
            <p className="mt-1 text-footnote text-ink2">후보를 고르면 다음 사진부터 더 잘 찾아요.</p>
          </div>
        </div>
        <div className="mt-3 grid grid-cols-3 gap-2" role="group" aria-label="AI가 찾은 아이 후보">
          {candidates.map(({ name, score }) => (
            <button
              key={name}
              type="button"
              aria-pressed={faceChoice === name}
              onClick={() => { setFaceChoice(name); setShowAllKids(false); }}
              className={`h-10 rounded-xl text-footnote font-semibold transition-[transform,background-color] duration-150 active:scale-[.97] ${faceChoice === name ? "bg-brand-fill text-on-brand" : "bg-fill text-ink2"}`}
            >
              {name} {score}
            </button>
          ))}
        </div>
        <button type="button" aria-expanded={showAllKids} onClick={() => setShowAllKids((open) => !open)} className="mt-2 flex h-10 w-full items-center justify-center gap-1 rounded-xl text-footnote font-semibold text-accent-ink transition-transform duration-150 active:scale-[.97]">
          {showAllKids ? "아이 명단 닫기" : "다른 아이 선택하기"}
          <Icon name="chevR" className={`size-3.5 transition-transform duration-150 ${showAllKids ? "-rotate-90" : "rotate-90"}`} />
        </button>
        {showAllKids && (
          <div className="mt-2 rounded-xl border border-line bg-fill p-3">
            <p className="mb-2 text-caption font-bold text-ink2">별빛반 아이</p>
            <div className="grid grid-cols-4 gap-2" role="group" aria-label="별빛반 아이 전체 명단">
              {classKids.map((name) => (
                <button key={name} type="button" aria-pressed={faceChoice === name} onClick={() => { setFaceChoice(name); setShowAllKids(false); }} className={`h-9 rounded-lg text-footnote font-semibold transition-[transform,background-color] duration-150 active:scale-[.97] ${faceChoice === name ? "bg-brand-fill text-on-brand" : "bg-card text-ink"}`}>{name}</button>
              ))}
            </div>
            <button type="button" onClick={() => { setFaceChoice("모르는 얼굴"); setShowAllKids(false); }} className="mt-2 h-10 w-full rounded-lg bg-card text-footnote font-semibold text-ink2 transition-transform duration-150 active:scale-[.97]">명단에 없는 얼굴이에요</button>
          </div>
        )}
        {faceChoice && (
          <div className="mt-3 flex items-center justify-between rounded-xl bg-ok-tint px-3 py-2.5 text-footnote">
            <span className="inline-flex items-center gap-1.5 font-bold text-ok"><Icon name="check" className="size-4" />{faceChoice === "모르는 얼굴" ? "명단에 없는 얼굴로 선택" : `${faceChoice}로 선택`}</span>
            <button type="button" onClick={() => setFaceChoice(null)} className="min-h-8 px-2 font-semibold text-ink2 active:scale-[.97]">다시 선택</button>
          </div>
        )}
      </section>

      <Label>가정에 보낼 사진</Label>
      <div className="grid grid-cols-3 gap-2">
        {["활동 사진", "단체 사진", "놀이 사진"].map((label) => <PlaceholderPhoto key={label} label={label} />)}
      </div>
      <p className="mt-2 rounded-xl bg-tint p-3 text-footnote leading-relaxed text-accent-ink">공개는 되돌릴 수 있는 사진 선택과 분리해 마지막에 한 번만 확인해요. 자동으로 붙은 아이도 공개 전에 함께 보여 줍니다.</p>

      <Label>사진을 어디에 사용할까요?</Label>
      <section className="grid gap-2 rounded-2xl bg-card p-3 shadow-card">
        <div className="flex min-h-16 items-center gap-3 rounded-xl bg-ok-tint px-3">
          <span className="grid size-9 place-items-center rounded-full bg-ok text-card"><Icon name="check" className="size-4" /></span>
          <span className="min-w-0 flex-1"><b className="block text-callout">가정 사진함에 보내기</b><span className="block text-footnote text-ink2">사진에 나온 아이의 가정에서 볼 수 있어요</span></span>
          <Status tone="mint">기본</Status>
        </div>
        <button type="button" aria-pressed={useInNote} onClick={() => { setUseInNote((value) => !value); if (useInNote) setNoteRepresentative(null); }} className={`flex min-h-16 items-center gap-3 rounded-xl border-[1.5px] px-3 text-left transition-[transform,background-color,border-color] duration-150 active:scale-[.98] ${useInNote ? "border-accent bg-tint" : "border-line bg-card"}`}>
          <span className={`grid size-9 place-items-center rounded-full ${useInNote ? "bg-brand-fill text-on-brand" : "bg-fill text-ink2"}`}><Icon name={useInNote ? "check" : "plus"} className="size-4" /></span>
          <span className="min-w-0 flex-1"><b className="block text-callout">알림장 대표 사진으로 사용</b><span className="block text-footnote text-ink2">선택 사항 · 한 장만 골라요</span></span>
        </button>
      </section>

      {useInNote && (
        <section className="mt-3 rounded-2xl border-[1.5px] border-accent bg-card p-3 shadow-card">
          <div className="mb-3 flex items-start justify-between gap-2"><div><h3 className="text-callout font-bold">알림장 대표 사진</h3><p className="mt-0.5 text-footnote text-ink2">알림장에 보여 줄 사진 한 장을 골라 주세요.</p></div><Status>{noteRepresentative ? "선택함" : "선택 필요"}</Status></div>
          <div className="grid grid-cols-3 gap-2" role="group" aria-label="알림장 대표 사진 선택">
            {["활동 사진", "단체 사진", "놀이 사진"].map((label) => (
              <button key={label} type="button" aria-pressed={noteRepresentative === label} onClick={() => setNoteRepresentative(label)} className={`relative overflow-hidden rounded-xl border-2 transition-transform duration-150 active:scale-[.97] ${noteRepresentative === label ? "border-accent" : "border-transparent"}`}>
                <PlaceholderPhoto label={label} />
                {noteRepresentative === label && <span className="absolute right-1.5 top-1.5 grid size-6 place-items-center rounded-full bg-brand-fill text-on-brand"><Icon name="check" className="size-3.5" /></span>}
              </button>
            ))}
          </div>
          <p className="mt-3 text-caption leading-relaxed text-ink2">여기서는 알림장에 사진을 연결만 해요. 실제 발송 전 알림장 확인 화면에서 사진과 공통 내용을 다시 보여 줍니다.</p>
        </section>
      )}
      <div className="mt-4"><LockedAction>{useInNote ? "사진함에 보내고 알림장에 연결하기" : "선택한 사진 가정에 보내기"}</LockedAction></div>
    </Page>
  );
}

export function TeacherConsultationWorkspace() {
  return (
    <Page audience="staff" back="/teacher/home" title="상담 관리" sub="예정된 상담과 상담 기록을 한곳에서 확인해요">
      <Label right={<Status tone="mint">확정</Status>}>다가오는 상담</Label>
      <section className="rounded-2xl bg-card p-4 shadow-card">
        <div className="flex items-start justify-between gap-3">
          <div><h3 className="text-title font-bold">하늘이 보호자 상담</h3><p className="mt-1 text-footnote text-ink2">12월 2일(수) 오후 4:00 · 30분</p></div>
          <Status>화상</Status>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-2">
          <Button variant="gray" disabled>대면으로 바꾸기</Button>
          <Button disabled>화상 들어가기</Button>
        </div>
        <p className="mt-2 text-caption text-ink2">상담 10분 전부터 들어갈 수 있어요. 입장할 때마다 새 링크를 받아요.</p>
      </section>

      <Label right={<Status tone="orange">가상 음성만</Status>}>상담 기록</Label>
      <section className="rounded-2xl bg-card p-4 shadow-card">
        <h3 className="text-headline font-bold">상담 내용을 정리해요</h3>
        <p className="mt-1 text-footnote leading-relaxed text-ink2">실제 녹음은 올릴 수 없어요. 팀에서 준비한 가상 음성만 AI가 요약해요.</p>
        <div className="mt-3 rounded-xl bg-fill p-3">
          <div className="flex items-center justify-between"><b className="text-callout">음성 파일</b><span className="text-caption text-ink2">mp3 · m4a · wav</span></div>
          <p className="mt-1 text-footnote text-ink2">선택한 파일이 여기에 표시돼요.</p>
        </div>
        <label className="mt-3 flex items-start gap-2 text-footnote text-ink2"><input type="checkbox" disabled className="mt-0.5 size-4" />팀에서 준비한 가상 음성임을 확인했어요.</label>
        <div className="mt-4"><LockedAction>상담 기록 초안 만들기</LockedAction></div>
      </section>

      <Label right={<Status tone="gray">초안 화면</Status>}>AI가 정리할 항목</Label>
      <section className="grid gap-3 rounded-2xl bg-card p-4 shadow-card">
        {["상담 요약", "보호자가 걱정한 것", "서로 약속한 일", "다음 상담 날짜"].map((label) => <div key={label} className="rounded-xl border border-line p-3"><b className="text-footnote text-ink2">{label}</b><div className="mt-2 h-8 rounded-lg bg-fill" /></div>)}
        <div className="rounded-xl border border-[#F2C48C] bg-[#FFF7ED] p-3"><Status tone="orange">건강 언급</Status><p className="mt-2 text-footnote text-ink2">건강·가정 관련 문장은 다른 항목과 구분해서 선생님이 확인해요.</p></div>
        <p className="text-caption text-ink2">임시 저장은 바로 반영하고, 되돌릴 수 없는 ‘최종 확정’에서만 한 번 확인해요.</p>
      </section>
    </Page>
  );
}

export function TeacherBusWorkspace() {
  return (
    <Page audience="staff" back="/teacher/home" title="통학버스 운행" sub="모의 노선을 고르고 운행 중에만 위치를 보내요">
      <Label right={<Status tone="gray">운행 전</Status>}>노선 선택</Label>
      <section className="rounded-2xl bg-card p-4 shadow-card">
        <button disabled className="flex min-h-16 w-full items-center gap-3 rounded-xl bg-fill px-3 text-left"><span className="grid size-10 place-items-center rounded-xl bg-tint text-accent-ink"><Icon name="class" className="size-5" /></span><span className="flex-1"><b className="block text-callout">시연 버스(가상)</b><span className="text-footnote text-ink2">정류장 6곳</span></span><Icon name="chevR" className="size-4 text-ink2" /></button>
        <div className="mt-3 grid grid-cols-2 gap-2"><Button variant="gray" disabled>등원 운행</Button><Button variant="gray" disabled>하원 운행</Button></div>
        <div className="mt-4"><LockedAction>운행 시작</LockedAction></div>
      </section>

      <Label right={<Status>운행 중 화면</Status>}>위치 전송 상태</Label>
      <section className="overflow-hidden rounded-2xl bg-ink p-4 text-card shadow-card">
        <div className="flex items-center justify-between"><span className="text-footnote font-bold opacity-80">하원 운행</span><span className="inline-flex items-center gap-1.5 text-caption"><i className="size-2 rounded-full bg-ok" />위치 보내는 중</span></div>
        <strong className="mt-4 block text-title font-bold">다음 정류장까지 이동 중</strong>
        <p className="mt-1 text-footnote opacity-80">운행 화면을 열어 둔 동안 15~30초마다 위치를 보내요.</p>
        <div className="mt-4 grid grid-cols-2 gap-2"><div className="rounded-xl bg-card/10 p-3"><b className="text-title">3/6</b><span className="block text-caption opacity-80">지나온 정류장</span></div><div className="rounded-xl bg-card/10 p-3"><b className="text-title">08:42</b><span className="block text-caption opacity-80">다음 도착 예정</span></div></div>
      </section>
      <div className="mt-4"><Button variant="danger" className="w-full" disabled>운행 끝내기</Button></div>
      <p className="mt-2 text-center text-caption text-ink2">운행 종료처럼 되돌릴 수 없는 행동만 한 번 더 확인해요.</p>
    </Page>
  );
}

export function ParentPhotoWorkspace() {
  return (
    <Page audience="parent" back="/parent/feed?tab=mine" title="선생님이 보낸 사진" sub="우리 아이가 나온 사진과 성장 영상을 모아 봐요">
      <Label right={<Status tone="mint">공개된 사진만</Status>}>이번 주 사진</Label>
      <div className="grid grid-cols-3 gap-2">{["미술 놀이", "바깥 놀이", "단체 활동", "점심 시간", "산책", "교실 놀이"].map((label) => <PlaceholderPhoto key={label} label={label} />)}</div>
      <p className="mt-2 flex items-start gap-2 rounded-xl bg-card p-3 text-footnote text-ink2 shadow-card"><Icon name="lock" className="mt-0.5 size-4" />우리 아이 얼굴이 확인되고 선생님이 공개한 사진만 보여요.</p>

      <Label right={<Status tone="orange">확인 1건</Status>}>혹시 우리 아이인가요?</Label>
      <section className="rounded-2xl bg-card p-4 shadow-card">
        <div className="grid grid-cols-[112px_1fr] gap-3"><PlaceholderPhoto label="확인할 얼굴" /><div><h3 className="text-headline font-bold">하늘이가 맞나요?</h3><p className="mt-1 text-footnote leading-relaxed text-ink2">맞으면 우리 아이 사진에 들어가요. 아니면 다음 후보 가정에 물어봐요.</p></div></div>
        <div className="mt-3 grid grid-cols-2 gap-2"><Button variant="gray" disabled>아니에요</Button><Button disabled>네, 맞아요</Button></div>
      </section>

      <Label right={<Status tone="gray">영상 화면</Status>}>우리 아이 성장 영상</Label>
      <section className="overflow-hidden rounded-2xl bg-card shadow-card">
        <PlaceholderPhoto label="최근 사진 12장으로 만들어요" wide />
        <div className="p-4"><h3 className="text-headline font-bold">하늘이의 1년</h3><p className="mt-1 text-footnote text-ink2">사진이 3장 이상 모이면 소리 없는 짧은 영상을 만들 수 있어요.</p><div className="mt-3"><LockedAction>성장 영상 만들기</LockedAction></div></div>
      </section>
    </Page>
  );
}

export function ParentCommunityWorkspace() {
  return (
    <Page audience="parent" back="/parent/feed" title="우리 반 이야기" sub="놓친 소식과 보호자 모임을 편하게 확인해요">
      <Label right={<Status>AI 요약</Status>}>놓친 이야기 7개</Label>
      <section className="rounded-2xl border-[1.5px] border-accent bg-tint p-4">
        <ul className="grid gap-2 text-callout leading-relaxed"><li>· 다음 주 김장 체험 준비물을 안내했어요.</li><li>· 주말 공원 모임 후보 시간이 세 개 열렸어요.</li><li>· 겨울 발표회 사진이 새로 올라왔어요.</li></ul>
        <div className="mt-3 rounded-xl bg-card p-3 text-footnote text-[#9B5A18]">12월 20일 모임이 원 행사 날과 겹쳐요.</div>
        <Button variant="tinted" className="mt-3 w-full" disabled>다 봤어요</Button>
      </section>

      <Label right={<button disabled className="text-footnote font-semibold text-accent-ink">모임 열기</button>}>반 모임</Label>
      <section className="overflow-hidden rounded-2xl bg-card shadow-card">
        <div className="p-4"><div className="flex items-start justify-between gap-2"><div><h3 className="text-headline font-bold">주말 공원 모임</h3><p className="mt-1 text-footnote text-ink2">어린이대공원 · 60분</p></div><Status tone="orange">시간 고르는 중</Status></div></div>
        <div className="border-t border-sep p-4"><p className="text-footnote font-bold text-ink2">가능한 시간</p><div className="mt-2 grid gap-2">{["12월 5일(토) 오전 11:00", "12월 5일(토) 오후 2:00", "12월 6일(일) 오전 10:30"].map((time) => <button key={time} disabled className="flex h-11 items-center rounded-xl bg-fill px-3 text-footnote font-semibold text-ink2">{time}</button>)}</div></div>
        <div className="grid grid-cols-2 gap-2 border-t border-sep p-4"><Button variant="gray" disabled>이번에는 어려워요</Button><Button disabled>참석할게요</Button></div>
      </section>

      <Label>동네 소식</Label>
      <Link to="/parent/feed?tab=neighborhood" className="flex min-h-16 items-center gap-3 rounded-2xl bg-card px-4 py-3 shadow-card transition-transform duration-150 active:scale-[.98]"><span className="grid size-10 place-items-center rounded-xl bg-ok-tint text-ok"><Icon name="class" className="size-5" /></span><span className="flex-1"><b className="block text-callout">같은 동네 이야기 보기</b><span className="text-footnote text-ink2">작성자 이름은 숨기고 원 이름만 보여요</span></span><Icon name="chevR" className="size-4 text-ink2" /></Link>
    </Page>
  );
}

export function ParentBusWorkspace() {
  return (
    <Page audience="parent" back="/parent/home" title="통학버스" sub="우리 정류장까지 얼마나 남았는지만 알려 드려요">
      <Label right={<Status tone="mint">운행 중</Status>}>하원 버스</Label>
      <section className="rounded-[28px] bg-brand-fill p-5 text-on-brand shadow-card">
        <p className="text-footnote font-bold text-on-brand/80">시연 버스(가상)</p>
        <strong className="mt-3 block text-[32px] font-bold leading-tight">정류장 2개<br />남았어요</strong>
        <p className="mt-3 text-callout font-semibold">오후 4:42쯤 도착해요</p>
        <div className="mt-5 flex items-center gap-2"><span className="size-3 rounded-full bg-card" /><span className="h-1 flex-1 rounded-full bg-card/30"><i className="block h-full w-2/3 rounded-full bg-card" /></span><span className="size-3 rounded-full bg-card/30" /></div>
      </section>
      <section className="mt-4 rounded-2xl bg-card p-4 shadow-card"><h3 className="text-callout font-bold">지도 대신 필요한 정보만 보여요</h3><p className="mt-1 text-footnote leading-relaxed text-ink2">아이와 버스의 좌표는 보여 주지 않아요. 위치 수신이 늦으면 “조금 늦어지고 있어요”라고 알려 드려요.</p></section>
    </Page>
  );
}

export function ParentConsultationWorkspace() {
  return (
    <Page audience="parent" back="/parent/requests" title="화상 상담" sub="확정된 상담 시간과 입장 가능 시간을 확인해요">
      <Label right={<Status tone="mint">예약 확정</Status>}>하늘이 상담</Label>
      <section className="rounded-2xl bg-card p-4 shadow-card">
        <div className="grid grid-cols-[48px_1fr] gap-3"><span className="grid size-12 place-items-center rounded-2xl bg-tint text-accent-ink"><Icon name="consult" className="size-6" /></span><div><h3 className="text-title font-bold">화상 상담</h3><p className="mt-1 text-footnote text-ink2">12월 2일(수) 오후 4:00 · 30분</p></div></div>
        <div className="mt-4 rounded-xl bg-fill p-3"><b className="text-footnote">오후 3:50부터 들어갈 수 있어요</b><p className="mt-1 text-caption text-ink2">상담이 끝난 뒤 30분까지 입장할 수 있어요.</p></div>
        <div className="mt-4"><LockedAction reason="상담 시간이 되면 버튼이 열려요">화상 들어가기</LockedAction></div>
      </section>
      <section className="mt-4 rounded-2xl bg-tint p-4"><h3 className="text-callout font-bold text-accent-ink">입장 링크는 누를 때 새로 받아요</h3><p className="mt-1 text-footnote leading-relaxed text-ink2">가족별 전용 입장권이 포함되어 있어 링크를 저장하거나 다른 사람에게 전달하지 않아요.</p></section>
    </Page>
  );
}
