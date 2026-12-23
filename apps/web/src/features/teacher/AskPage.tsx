import { AGENT, ASK_TITLE } from "@/domain/agentNames";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { ApiError } from "@/api/client";
import { useStaffAsk, type StaffAnswer } from "@/api/staff";
import { useSession } from "@/app/session";
import { SymbolMark } from "@/components/Brand";
import { Markdown } from "@/components/Markdown";
import { Sheet } from "@/components/Sheet";
import { ScreenTop } from "@/components/ScreenTop";
import { Icon } from "@/components/Icon";
import { useToast } from "@/components/Toast";

type Turn = { q: string; a: StaffAnswer };
const MAX = 2000;

// shortcut: 확인 결과가 별도 필드로 오면 그 값을 쓴다. 지금은 staff_ask.UNCHECKED_NOTE 끝 문단만 화면 용어로 옮긴다.
const UNCHECKED_NOTE = "\n\n(검사 AI가 확인을 마치지 못한 답이에요. 아래 자료와 같이 봐 주세요.)";
const comparableNotice = (text: string) => text.replaceAll(".", "").trimEnd();
const answerText = (answer: string) => {
  const start = answer.trimEnd().lastIndexOf("\n\n");
  if (start < 0) return answer;
  const notice = answer.slice(start);
  return comparableNotice(notice) === comparableNotice(UNCHECKED_NOTE)
    ? answer.slice(0, start) + notice.replace("검사 AI", AGENT.checker)
    : answer;
};

const STORE = (uid?: string) => `yuchion.ask.${uid ?? "-"}`;
/** 시험해서 답이 나온 질문만 예시로 둔다. 날짜나 자료 이름이 들어 있어야 찾기 쉽다 */
/* 12/02 팀 서버(실제 AI)에서 근거와 함께 답이 나온 질문만 둔다 */
const EXAMPLES = [
  { kind: "식단표", q: "12월 1일 점심 메뉴는요?", tone: "bg-[var(--sun-tint,#fff4db)]" },
  { kind: "원 일정", q: "12월 행사 일정이 어떻게 되나요?", tone: "bg-tint" },
  { kind: "주간 계획", q: "이번 달 준비물 안내 있나요?", tone: "bg-lav-tint" },
  { kind: "운영 안내", q: "하원 시간이 몇 시예요?", tone: "bg-fill" },
];

/** 이 탭에서 나눈 대화는 화면을 옮겨 다녀도 남긴다. 저장이 막힌 브라우저면 이번 화면에서만 쓴다 */
const load = (uid?: string): Turn[] => {
  try {
    return JSON.parse(sessionStorage.getItem(STORE(uid)) ?? "[]");
  } catch {
    return [];
  }
};
const save = (uid: string | undefined, t: Turn[]) => {
  try {
    sessionStorage.setItem(STORE(uid), JSON.stringify(t));
  } catch {
    /* 저장이 막혀도 이번 화면에서는 동작한다 */
  }
};

/** 같은 문서는 한 번만 센다. 위치는 모아서 보여 준다 */
function groupEvidence(ev: StaffAnswer["evidence"]) {
  const m = new Map<string, { id: string; title: string; locs: string[]; date: string | null }>();
  for (const e of ev) {
    const g = m.get(e.document_id) ?? { id: e.document_id, title: e.title, locs: [], date: e.effective_date };
    if (e.location && e.location !== "본문" && !g.locs.includes(e.location)) g.locs.push(e.location);
    m.set(e.document_id, g);
  }
  return [...m.values()];
}
const dateLabel = (d: string | null) => (d ? `${Number(d.slice(5, 7))}월 ${Number(d.slice(8, 10))}일부터` : "");

/**
 * 교직원용 답변 에이전트에게 묻기(12/02 시안 1A·2A·3B·4A·5). 서버가 질문마다 따로 답한다(앞 대화를 기억하지 못한다).
 * 원 자료를 근거로 답하고, 근거는 답 아래 한 줄로 접어 두었다가 누르면 시트로 전부 보여 준다.
 * '온' 모션은 상태마다 하나: 첫 화면 curious, 찾는 중 scan2, 답 blink, 못 찾음 blink2.
 */
export function AskPage() {
  const ask = useStaffAsk();
  const { user } = useSession();
  const uid = user?.id;
  const toast = useToast();
  const [text, setText] = useState("");
  const [turns, setTurns] = useState<Turn[]>(() => load(uid));
  const [pending, setPending] = useState<string | null>(null);
  const [slow, setSlow] = useState(false);
  const [sources, setSources] = useState<StaffAnswer | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const q = text.trim();

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [turns.length, pending]);

  /* 팀 서버에서 답까지 10~80초가 걸린다. 진행 단계는 알 수 없어서 지난 시간만 말한다 */
  useEffect(() => {
    if (!pending) return setSlow(false);
    const t = setTimeout(() => setSlow(true), 15000);
    return () => clearTimeout(t);
  }, [pending]);

  /* 입력칸은 글 길이에 맞춰 늘어난다(최대 4줄) */
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 108)}px`;
  }, [text]);

  const send = (question: string) => {
    const t = question.trim();
    if (!t || ask.isPending) return;
    setPending(t);
    setText("");
    ask.mutate(t, {
      onSuccess: (a) =>
        setTurns((p) => {
          const next = [...p, { q: t, a }].slice(-20);
          save(uid, next);
          return next;
        }),
      onError: (e) => {
        setText(t);
        if (e instanceof ApiError && e.status === 503) toast({ kind: "error", title: "지금은 답변을 만들 수 없어요", sub: "잠시 뒤에 다시 물어봐 주세요" });
        else if (e instanceof ApiError && e.status === 403) toast({ kind: "error", title: "선생님 계정에서만 쓸 수 있어요" });
        else toast({ kind: "error", title: "답변을 받지 못했어요", sub: "연결을 확인하고 다시 눌러 주세요" });
      },
      onSettled: () => setPending(null),
    });
  };
  const empty = turns.length === 0 && !pending;
  const docs = sources ? groupEvidence(sources.evidence) : [];

  return (
    <div className="mx-auto max-w-[680px] px-4 pb-56 lg:pb-6">
      <ScreenTop
        back={{ to: "/teacher/home", label: "홈" }}
        title={ASK_TITLE}
        sub="원 자료를 보고 답해요"
        right={
          turns.length ? (
            <button
              type="button"
              onClick={() => {
                setTurns([]);
                save(uid, []);
              }}
              className="inline-flex h-9 items-center rounded-md px-2.5 text-footnote font-semibold text-ink2 active:scale-[.97]"
            >
              대화 지우기
            </button>
          ) : undefined
        }
      />

      {empty ? (
        <div className="pt-10 text-center">
          <span className="inline-block animate-[y-float_3s_ease-in-out_infinite] motion-reduce:animate-none">
            <SymbolMark motion="curious" className="size-16" />
          </span>
          <h2 className="mt-3 font-display text-[22px] font-bold">무엇을 찾아 드릴까요?</h2>
          <p className="mt-1 text-footnote text-ink2">원 자료를 찾아서 근거와 함께 답해요</p>
          <div className="mt-6 grid grid-cols-2 gap-2 text-left" role="group" aria-label="질문 예시">
            {EXAMPLES.map((e) => (
              <button key={e.q} type="button" onClick={() => send(e.q)} className={`min-h-[92px] rounded-2xl p-3 active:scale-[.98] ${e.tone}`}>
                <span className="block font-display text-footnote font-bold text-ink2">{e.kind}</span>
                <span className="mt-1.5 block font-sans text-body leading-snug">{e.q}</span>
              </button>
            ))}
          </div>
        </div>
      ) : (
        <div className="mt-4 grid gap-5" aria-live="polite">
          {turns.map((t, i) => {
            const found = t.a.evidence.length > 0;
            const g = groupEvidence(t.a.evidence);
            return (
              <div key={i} className="grid gap-3">
                <p className="ml-auto max-w-[82%] break-keep rounded-2xl rounded-br-md bg-brand-fill px-3.5 py-2.5 text-callout text-on-brand">{t.q}</p>
                {found ? (
                  <div className="min-w-0">
                    <span className="flex items-center gap-2 text-caption font-bold text-ink2">
                      <SymbolMark motion={i === turns.length - 1 ? "blink" : undefined} className="size-6" />
                      {AGENT.reply}
                    </span>
                    <Markdown text={answerText(t.a.answer)} className="mt-1.5 text-body" />
                    {t.a.conflict && <p className="mt-2 text-footnote font-semibold text-danger">자료마다 내용이 달라요. 근거 자료를 확인해 주세요.</p>}
                    <button type="button" onClick={() => setSources(t.a)} className="mt-2.5 flex w-full items-center gap-2 rounded-xl bg-card px-3 py-2 text-left shadow-card active:scale-[.99]">
                      <span className="grid size-5 shrink-0 place-items-center rounded-md bg-tint text-[11px] font-bold text-accent-ink">{g.length}</span>
                      <span className="min-w-0 flex-1 truncate text-footnote font-semibold">
                        근거 · {g[0].title}
                        {g.length > 1 ? ` 외 ${g.length - 1}개` : ""}
                      </span>
                      <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
                    </button>
                  </div>
                ) : (
                  <div className="flex items-start gap-2">
                    <SymbolMark motion={i === turns.length - 1 ? "blink2" : undefined} className="mt-0.5 size-8 shrink-0" />
                    <div className="min-w-0">
                      <p className="rounded-2xl rounded-tl-md bg-card px-3.5 py-2.5 text-callout shadow-card">원 자료에서 못 찾았어요.</p>
                      <p className="mt-1.5 px-1 text-caption text-ink2">날짜나 자료 이름을 넣어 다시 물어봐 주세요.</p>
                    </div>
                  </div>
                )}
              </div>
            );
          })}

          {pending && (
            <div className="grid gap-3">
              <p className="ml-auto max-w-[82%] break-keep rounded-2xl rounded-br-md bg-brand-fill px-3.5 py-2.5 text-callout text-on-brand">{pending}</p>
              <div className="flex items-start gap-2" role="status" aria-label="원 자료를 찾고 있어요">
                <SymbolMark motion="scan2" className="mt-1 size-8 shrink-0" />
                <div>
                  <p className="flex h-10 w-fit items-center gap-1.5 rounded-2xl rounded-tl-md bg-card px-4 shadow-card" aria-hidden>
                    {[0, 1, 2].map((d) => (
                      <span key={d} className="m-dot size-1.5 rounded-full bg-ink2" style={{ animationDelay: `${d * 0.15}s` }} />
                    ))}
                  </p>
                  <p className="mt-1.5 px-1 text-caption text-ink2">{slow ? "자료가 많아서 조금 더 걸려요 · 보통 30초 안쪽" : "원 자료를 찾고 있어요 · 보통 30초 안쪽"}</p>
                </div>
              </div>
            </div>
          )}
          <div ref={end} />
        </div>
      )}

      {/* 입력 칸: 휴대폰에서는 아래 탭 바 바로 위에 붙는다. 캐릭터가 솟는 높이(--tab-lift)만큼 아래 여백을 둔다 */}
      <div data-bottom-bar className="glass fixed inset-x-0 bottom-[calc(64px+env(safe-area-inset-bottom))] z-20 border-t border-sep bg-bar px-4 pb-[calc(10px+var(--tab-lift,0px))] pt-2 backdrop-blur-xl lg:sticky lg:bottom-0 lg:mt-6 lg:border-t-0 lg:bg-page lg:backdrop-blur-none">
        <div className="mx-auto grid max-w-[680px] gap-1.5">
          <p className="text-center text-caption text-ink2">질문마다 따로 답해요 · 앞 대화는 기억하지 않아요</p>
          <form
            className={`flex items-end gap-2 rounded-[26px] border-[1.5px] py-1.5 pl-4 pr-1.5 shadow-card ${pending ? "border-line bg-fill" : "border-line bg-card focus-within:border-accent"}`}
            onSubmit={(e) => {
              e.preventDefault();
              send(q);
            }}
          >
            <textarea
              ref={box}
              value={text}
              rows={1}
              maxLength={MAX}
              disabled={!!pending}
              aria-label="질문"
              placeholder={pending ? "답을 받은 뒤에 물어볼 수 있어요" : "원 자료에 대해 물어보세요"}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  send(q);
                }
              }}
              className="max-h-[108px] min-h-9 min-w-0 flex-1 resize-none bg-transparent py-1.5 text-body outline-none disabled:text-ink2"
            />
            <button
              type="submit"
              disabled={!q || ask.isPending}
              aria-label="묻기"
              className="grid size-9 shrink-0 place-items-center rounded-full bg-brand-fill text-on-brand transition-transform duration-100 active:scale-[.94] disabled:bg-fill2 disabled:text-ink2"
            >
              <svg viewBox="0 0 24 24" className="size-5" aria-hidden fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><path d="M12 19V5M5 12l7-7 7 7" /></svg>
            </button>
          </form>
        </div>
      </div>

      {/* 근거 전부: 같은 문서는 한 줄, 누르면 원 자료로 */}
      <Sheet open={!!sources} onClose={() => setSources(null)} title={`근거 자료 ${docs.length}개`}>
        <p className="-mt-1 text-footnote text-ink2">누르면 원 자료로 가요</p>
        <ul className="grid gap-1.5">
          {docs.map((d, i) => (
            <li key={d.id}>
              <Link to={`/teacher/class/${d.id}`} className="flex items-center gap-2.5 rounded-xl bg-g px-3 py-2.5 active:scale-[.99]">
                <span className="grid size-6 shrink-0 place-items-center rounded-md bg-tint text-caption font-bold text-accent-ink">{i + 1}</span>
                <span className="min-w-0 flex-1">
                  <b className="block truncate text-footnote">{d.title}</b>
                  <span className="block truncate text-caption text-ink2">{[d.locs.join(", "), dateLabel(d.date)].filter(Boolean).join(" · ")}</span>
                </span>
                <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
              </Link>
            </li>
          ))}
        </ul>
      </Sheet>
    </div>
  );
}
