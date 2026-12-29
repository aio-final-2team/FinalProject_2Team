import { AGENT } from "@/domain/agentNames";

import { useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router";
import { useNotes } from "@/api/notes";
import { useCalendar } from "@/api/staff";
import { useMeals } from "@/api/meals";
import type { QuickGroup } from "./RecordSheet";
import { useToast } from "@/components/Toast";
import { useChildren } from "@/api/notes";
import { useSession } from "@/app/session";
import { ScreenTop } from "@/components/ScreenTop";
import { dateLabel, todayKST } from "@/domain/notes";
import { QueryState } from "@/components/QueryState";
import { ChildAvatar } from "@/components/ChildAvatar";
import { RecordSheet } from "./RecordSheet";
import { useNotebook } from "@/features/notes/notebookCtx";
import { useRecords } from "./store";

/**
 * 관찰 기록(12/02 시안 1A·2A·3A·4B). 반 전체를 아이 격자 + 상태(기록 N / 아직 없음)로 보고, (아직 없는 아이 칩은 12/04에 뺐다)
 * 기록은 알림장 초안을 만드는 순간에만 들어가서(다시 만들기에도 반영되지 않음), 초안이 이미 있으면 저장할 때 알려 주고
 * 알림장에서 직접 추가하도록 안내한다.
 */
export function RecordsPage() {
  const [params] = useSearchParams();
  const fromNotes = params.get("return") === "notes";
  const { user } = useSession();
  const cid = user?.classroom_ids[0];
  const date = todayKST();
  const kids = useChildren(cid);
  const { records, common, addMany, edit, remove, query: recordsQ } = useRecords(cid, date);
  const notes = useNotes(cid, date);
  const nav = useNavigate();
  const groups = useQuickGroups(date, common);
  const toast = useToast();
  const requestedChild = useLocation().state?.childId;
  const [open, setOpen] = useState<string | null>(() => typeof requestedChild === "string" ? requestedChild : null);
  const recordedKids = useMemo(() => (kids.data ?? []).filter((k) => records[k.id]?.length), [kids.data, records]);
  const all = kids.data ?? [];
  const list = all; /* '아직 없는 아이' 칩은 12/04 성주 지시로 뺐다 */
  const inputId = notes.data?.[0]?.input_id;
  const afterSave = (n: number, who: string) => {
    toast(
      inputId
        ? { kind: "ok", title: `${who} 기록을 저장했어요`, sub: "오늘 알림장은 이미 만들어서 이 기록은 들어가지 않아요. 필요하면 알림장에서 직접 추가해 주세요", action: { label: "알림장으로", run: () => nav("/teacher/notes") }, ms: 8000 }
        : { kind: "ok", title: n > 1 ? `${n}명에게 기록을 남겼어요` : `${who} 기록을 저장했어요` },
    );
  };
  const openKid = kids.data?.find((k) => k.id === open);
  /* 닫는 동안에도 시트를 그대로 두어야 닫힘 애니메이션이 돌고, 그동안 뒤 화면이 눌리지 않는다 */
  const lastKid = useRef(openKid);
  if (openKid) lastKid.current = openKid;
  const shownKid = openKid ?? lastKid.current;
  const nb = useNotebook();

  return (
    <div className="mx-auto max-w-[680px] px-4 pb-32 lg:pb-10">
      <ScreenTop back={nb ? undefined : fromNotes ? { to: "/teacher/notes", label: "알림장으로" } : { to: "/teacher/home", label: "홈" }} title={nb?.title ?? "관찰 기록"} sub={`${dateLabel(date)} · 수업 중 기억해 둘 내용을 짧게 남겨 주세요`} />
      {nb?.top}

      <div className="mt-4 rounded-[22px] bg-card p-4 shadow-card">
        <div className="flex items-baseline justify-between">
          <b className="text-headline">오늘 기록 {recordedKids.length}명</b>
          <span className="text-caption font-semibold text-ink2">{all.length}명 중</span>
        </div>
        <div className="mt-2 flex gap-[3px]" aria-hidden>
          {all.map((k, i) => <i key={k.id} className={`h-1.5 flex-1 rounded-full ${i < recordedKids.length ? "bg-[var(--home-mint,#6fcfb0)]" : "bg-fill"}`} />)}
        </div>
        <p className="mt-2 text-caption text-ink2">짧게 적어도 {AGENT.note}가 아이별 문장으로 다듬어요. 관찰 기록은 알림장 초안을 만들 때 아이별 내용으로 반영돼요. 보호자에게 바로 보이지 않아요.</p>
      </div>


      {(kids.isLoading || (kids.isError && kids.data === undefined)) && <QueryState queries={[kids]} skeleton={2} errorTitle="아이 목록을 불러오지 못했어요">{null}</QueryState>}
      {kids.data && (
        <section className="mt-4" aria-label="우리 반 아이들">
          {list.length ? (
            <ul className="grid grid-cols-4 gap-2 sm:grid-cols-5">
              {list.map((k) => {
                const r = records[k.id] ?? [];
                return (
                  <li key={k.id}>
                    <button type="button" onClick={() => setOpen(k.id)} className="relative grid w-full justify-items-center gap-1 rounded-2xl bg-card px-1 pb-2 pt-2.5 shadow-card transition-transform duration-100 active:scale-[.97]">
                      {/* 12/08 성주: 아이별 기록은 숫자 배지로만 */}
                      {r.length > 0 && <span aria-label={`기록 ${r.length}개`} className="absolute right-1.5 top-1.5 grid h-5 min-w-5 place-items-center rounded-full bg-[var(--home-mint,#6fcfb0)] px-1.5 text-caption font-bold text-ink tabular-nums">{r.length}</span>}
                      <ChildAvatar name={k.display_name} photo={k.profile_photo} size={44} tone={r.length ? "tint" : "fill"} />
                      <b className="max-w-full truncate text-footnote">{k.display_name}</b>
                    </button>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="rounded-[22px] bg-card p-4 text-center text-callout text-ink2 shadow-card">모든 아이를 기록했어요</p>
          )}
        </section>
      )}

      {recordsQ.isError && <p role="alert" className="mt-1 px-1 text-caption text-danger">오늘 기록을 불러오지 못했어요. 새로고침해 주세요.</p>}

      {shownKid && <RecordSheet key={shownKid.id} open={!!openKid} name={shownKid.display_name} entries={records[shownKid.id] ?? []} onClose={() => setOpen(null)} groups={groups} mates={all.map((k) => ({ id: k.id, name: k.display_name }))} selfId={shownKid.id} onSave={(t, withIds) => { const ids = [shownKid.id, ...withIds]; return addMany(ids, t).then((n) => { if (!n) throw new Error("저장 실패"); afterSave(n, ids.length > 1 ? `${n}명` : shownKid.display_name); }); }} onEdit={(i, t) => edit(shownKid.id, i, t).then(() => toast({ kind: "ok", title: "기록을 고쳤어요" }))} onRemove={(i) => remove(shownKid.id, i)} />}
    </div>
  );
}

/** 반 전체의 자유 글은 다른 아이의 빠른 기록으로 재사용하지 않아요. */
function useQuickGroups(date: string, common: string[]): QuickGroup[] {
  const cal = useCalendar(date, date).data ?? [];
  const meals = useMeals(date, date).data.find((day) => day.date === date)?.meals ?? [];
  const hour = Number(new Intl.DateTimeFormat("en-GB", { hour: "2-digit", hour12: false, timeZone: "Asia/Seoul" }).format(new Date()));
  const events = cal.filter((e) => e.date <= date && (e.end_date ?? e.date) >= date).slice(0, 2).map((e) => `${e.title} 잘 참여함`);
  const lunch = meals.find((meal) => meal.meal === "점심" && meal.status === "confirmed");
  const food = lunch?.dishes.length ? [...lunch.dishes.map((dish) => `${dish.name} 잘 먹음`), "점심 다 먹음", "점심 반 남김"] : [];
  const snack = meals.some((meal) => meal.meal === "오후 간식" && meal.status === "confirmed" && meal.dishes.length);
  const afternoon = ["낮잠 푹 잠", "낮잠 짧음", ...(snack ? ["간식 잘 먹음"] : [])];
  const today = hour < 11 ? [...events, ...food] : hour < 14 ? [...food, ...events] : [...afternoon, ...food, ...events];
  const groups: QuickGroup[] = [];
  const items = [...new Set(today)];
  if (items.length) groups.push({ title: "오늘", items });
  const choices = common.filter((item) => !items.includes(item));
  if (choices.length) groups.push({ title: "공통 기록", items: choices });
  return groups;
}
