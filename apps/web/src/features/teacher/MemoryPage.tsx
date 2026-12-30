import { fmtDate } from "@/domain/datetime";
import { AGENT, MEMORY_TITLE } from "@/domain/agentNames";
import { useState, type FormEvent } from "react";
import { ApiError } from "@/api/client";
import {
  KIND_LABEL, REASON_LABEL, allergyConfirmLabel, careCategory, isDeletable, isSuperseded, splitAllergyRows, statusOf,
  useConfirmMemory, useDeleteMemory, useMemories, useRuleDecision, useSaveAllergies, useSavedAnswerStatus,
  type Memory, type MemoryKind,
} from "@/api/memory";
import { Button } from "@/components/Button";
import { QueryState } from "@/components/QueryState";
import { ScreenTop } from "@/components/ScreenTop";
import { Sheet } from "@/components/Sheet";
import { StateView } from "@/components/StateView";
import { useToast } from "@/components/Toast";
import type { Role } from "@/domain/types";
import { useMe } from "@/v2/parent/data";

/** 역할마다 보이는 종류와 순서. 학부모는 돌봄 메모와 선호, 교사·원장은 승인한 답·규칙·말투·선호·거절한 이유 */
const ORDER: Record<Role, MemoryKind[]> = {
  parent: ["care_note", "preference"],
  teacher: ["saved_answer", "rule", "tone", "preference", "rejection_reason"],
  director: ["saved_answer", "rule", "tone", "preference", "rejection_reason"],
};
const BACK: Record<Role, { to: string; label: string }> = {
  parent: { to: "/parent/all", label: "전체" },
  teacher: { to: "/teacher/home", label: "홈" },
  director: { to: "/director/overview", label: "현황" },
};
const SUB: Record<Role, string> = {
  parent: "유치온은 확인하신 내용만 참고해요. 언제든 고치거나 지울 수 있어요",
  teacher: `${AGENT.memory}가 내 결정에서 배운 내용이에요. 아이 이름은 가려서 저장돼요`,
  director: `${AGENT.memory}가 내 결정에서 배운 내용이에요. 아이 이름은 가려서 저장돼요`,
};
const SAVED_STATUS: Record<string, string> = { active: "쓰는 중", off: "꺼짐" };
const RULE_STATUS: Record<string, string> = { active: "켜짐", proposed: "제안", pending: "제안", off: "꺼짐", declined: "꺼짐" };
const when = (iso: string) => fmtDate(iso);

/** 기억 관리 (API 31). 세 역할이 자기 것만 보고 지운다. 돌봄 메모는 보호자가 확인한 것만 쓰인다 */
const SHOW = 5;
const ALLERGY_MAX = 12;
const FOOD_RE = /^[가-힣a-zA-Z][가-힣a-zA-Z0-9 ·-]{0,15}$/;

/** 서버가 대신 붙인 제목만 내용 미리보기로 바꾸고, 표시 없는 옛 제목은 그대로 둔다. */
const ruleHead = (m: Memory) => {
  if (m.title_generated !== true) return m.title;
  const first = m.content.split(/[.。!?\n]/)[0].trim();
  return first.length > 24 ? `${first.slice(0, 24)}…` : first || m.title;
};

const listOf = (raw: unknown): string[] =>
  Array.isArray(raw) ? raw.filter((v): v is string => typeof v === "string" && !!v.trim()) : [];

function splitFoods(raw: string): string[] {
  return raw.split(/[,·/]/).map((s) => s.trim().replace(/\s+/g, " ")).filter(Boolean);
}

/** 보호자 전용 아이 알레르기 확인·직접 편집 칸. 기존 Sheet·Button·카드 모양만 쓴다 */
function ParentAllergies({ memories, onRefresh }: { memories: Memory[]; onRefresh: () => Promise<{ data?: Memory[] }> }) {
  const me = useMe();
  const save = useSaveAllergies();
  const toast = useToast();
  const [editing, setEditing] = useState<{
    id: string; name: string; initial: string[]; baseIds: number[]; legacy: { id: number; content: string }[];
  } | null>(null);
  const [draft, setDraft] = useState<string[]>([]);
  const [removeNoteIds, setRemoveNoteIds] = useState<number[]>([]);
  const [confirmClear, setConfirmClear] = useState(false);
  const [input, setInput] = useState("");
  const [err, setErr] = useState("");

  const children = (() => {
    const fromMe = (me.data?.children ?? []).map((c) => ({ id: c.id, name: c.display_name }));
    if (fromMe.length) return fromMe;
    const seen = new Map<string, string>();
    for (const m of memories) {
      if (m.kind === "care_note" && m.child_id && !seen.has(m.child_id)) {
        seen.set(m.child_id, m.child_name ?? "아이");
      }
    }
    return [...seen.entries()].map(([id, name]) => ({ id, name }));
  })();

  if (!children.length) return null;

  const allergyOf = (list: Memory[], childId: string) => {
    const rows = list.filter(
      (m) => m.kind === "care_note" && m.child_id === childId && m.confirm_status === "confirmed" && careCategory(m) === "알레르기",
    );
    return splitAllergyRows(rows);
  };

  const openEditor = (child: { id: string; name: string }) => {
    const { items, legacy, baseIds } = allergyOf(memories, child.id);
    setEditing({
      id: child.id, name: child.name, initial: items, baseIds,
      legacy: legacy.filter((r) => typeof r.id === "number").map((r) => ({ id: r.id as number, content: r.content })),
    });
    setDraft(items);
    setRemoveNoteIds([]);
    setConfirmClear(false);
    setInput("");
    setErr("");
  };

  const mergeInput = (base: string[], raw: string): { next: string[]; error?: string } => {
    const parts = splitFoods(raw);
    if (!parts.length) return { next: base };
    const next = [...base];
    for (const p of parts) {
      if (!FOOD_RE.test(p)) return { next: base, error: "음식 이름만 1~16자로 적어 주세요." };
      if (!next.includes(p)) next.push(p);
    }
    if (next.length > ALLERGY_MAX) return { next: base, error: `최대 ${ALLERGY_MAX}개까지 등록할 수 있어요.` };
    return { next };
  };

  const addItem = (e: FormEvent) => {
    e.preventDefault();
    const { next, error } = mergeInput(draft, input);
    if (error) return setErr(error);
    setDraft(next);
    setInput("");
    setConfirmClear(false);
    setErr("");
  };

  const toggleLegacy = (id: number) => {
    setRemoveNoteIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
    setConfirmClear(false);
    setErr("");
  };

  const commit = (next: string[], clearAll: boolean) => {
    if (!editing) return;
    save.mutate({
      childId: editing.id,
      items: next,
      clear_all: clearAll,
      base_ids: editing.baseIds,
      remove_note_ids: removeNoteIds,
    }, {
      onSuccess: () => {
        setEditing(null);
        setConfirmClear(false);
        toast({ kind: "ok", title: next.length ? "알레르기를 저장했어요" : "등록된 알레르기를 지웠어요" });
      },
      onError: async (e) => {
        if (e instanceof ApiError && e.status === 409) {
          const refreshed = await onRefresh();
          const active = (refreshed.data ?? []).filter((m) => m.confirm_status !== "discarded" && !isSuperseded(m));
          const fresh = allergyOf(active, editing.id);
          setEditing({
            id: editing.id, name: editing.name, initial: fresh.items, baseIds: fresh.baseIds,
            legacy: fresh.legacy.filter((r) => typeof r.id === "number").map((r) => ({ id: r.id as number, content: r.content })),
          });
          setDraft(fresh.items);
          setRemoveNoteIds([]);
          setConfirmClear(false);
          setErr("그사이 알레르기 목록이 바뀌어 최신 내용을 다시 불러왔어요. 확인한 뒤 다시 저장해 주세요.");
        } else if (e instanceof ApiError && e.status === 403) {
          setErr("자녀 건강 정보 동의가 필요해요. 전체 › 보호자 동의 내역에서 확인해 주세요.");
        } else if (e instanceof ApiError && e.status === 422) {
          setErr("음식 이름과 길이를 다시 확인해 주세요.");
        } else {
          setErr("저장하지 못했어요. 연결을 확인하고 다시 눌러 주세요.");
        }
      },
    });
  };

  const submit = () => {
    if (!editing) return;
    const { next, error } = mergeInput(draft, input);
    if (error) return setErr(error);
    setDraft(next);
    setInput("");
    setErr("");
    if (next.length === 0) {
      if (editing.initial.length === 0 && removeNoteIds.length === 0) {
        setErr("못 먹는 음식을 먼저 적어 주세요.");
        return;
      }
      if (!confirmClear) {
        setConfirmClear(true);
        return;
      }
      commit([], true);
      return;
    }
    commit(next, false);
  };

  return (
    <>
      <section id="allergy" className="mt-5" aria-label="알레르기">
        <h2 className="mb-2 px-1 text-footnote font-semibold text-ink2">알레르기</h2>
        <ul className="overflow-hidden rounded-lg bg-card shadow-card [&>li+li]:border-t [&>li+li]:border-sep">
          {children.map((c) => {
            const { items, legacy } = allergyOf(memories, c.id);
            const hasAny = items.length > 0 || legacy.length > 0;
            return (
              <li key={c.id} className="flex items-start gap-3 px-3 py-3">
                <span className="min-w-0 flex-1">
                  <b className="block break-keep text-callout font-semibold">{c.name} 알레르기</b>
                  {items.length > 0 && (
                    <span className="mt-0.5 block break-keep text-callout text-ink">{items.join(" · ")}</span>
                  )}
                  {legacy.length > 0 && (
                    <span className="mt-0.5 block break-keep text-footnote text-ink2">
                      {legacy.map((r) => r.content).filter(Boolean).join(" / ")}
                    </span>
                  )}
                  {!hasAny && (
                    <span className="mt-0.5 block text-footnote text-ink2">등록된 알레르기가 없어요</span>
                  )}
                </span>
                <button
                  type="button"
                  onClick={() => openEditor(c)}
                  aria-label={`${c.name} 알레르기 ${hasAny ? "고치기" : "등록하기"}`}
                  className="h-9 shrink-0 rounded-md bg-tint px-3 text-footnote font-semibold text-accent-ink active:scale-[.97]"
                >
                  {hasAny ? "고치기" : "등록하기"}
                </button>
              </li>
            );
          })}
        </ul>
      </section>

      <Sheet open={!!editing} onClose={() => { setEditing(null); setConfirmClear(false); }} title={editing ? `${editing.name} 알레르기 고치기` : "알레르기 고치기"}>
        <p className="text-footnote text-ink2">못 먹는 음식을 적어 주세요. 담임 선생님과 급식 안내에 바로 반영돼요.</p>
        {editing && editing.legacy.length > 0 && (
          <div className="rounded-md bg-g p-2.5 text-caption text-ink2">
            <p className="font-semibold text-ink">기존 메모 (따로 고르지 않으면 그대로 남아 있어요)</p>
            <ul className="mt-1.5 grid gap-2">
              {editing.legacy.map((note) => (
                <li key={note.id} className="grid gap-1">
                  <span className="break-keep text-ink">{note.content}</span>
                  <label className="inline-flex items-center gap-2 text-caption text-ink2">
                    <input
                      type="checkbox"
                      checked={removeNoteIds.includes(note.id)}
                      onChange={() => toggleLegacy(note.id)}
                    />
                    이 메모도 함께 지우기
                  </label>
                </li>
              ))}
            </ul>
          </div>
        )}
        {draft.length > 0 ? (
          <ul className="flex flex-wrap gap-2" aria-label="등록할 알레르기 목록">
            {draft.map((food) => (
              <li key={food} className="inline-flex h-9 items-center gap-1.5 rounded-full bg-tint pl-3 pr-2 text-footnote font-semibold text-accent-ink">
                <span>{food}</span>
                <button
                  type="button"
                  onClick={() => { setDraft((prev) => prev.filter((x) => x !== food)); setConfirmClear(false); setErr(""); }}
                  aria-label={`${food} 빼기`}
                  className="inline-flex size-6 items-center justify-center rounded-full text-accent-ink active:scale-95"
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="rounded-md bg-g p-3 text-footnote text-ink2">
            {editing && (editing.initial.length > 0 || removeNoteIds.length > 0)
              ? "저장하면 등록된 알레르기가 모두 지워져요."
              : "아직 적은 음식이 없어요. 아래에 입력하고 더해 주세요."}
          </p>
        )}
        <form onSubmit={addItem} className="flex gap-2">
          <input
            type="text"
            value={input}
            onChange={(e) => { setInput(e.target.value); setConfirmClear(false); if (err) setErr(""); }}
            placeholder="음식 이름 (예: 달걀)"
            aria-label="알레르기 음식 이름"
            maxLength={40}
            className="h-11 min-w-0 flex-1 rounded-xl border border-line bg-card px-3 text-callout text-ink outline-none focus:border-accent"
          />
          <Button type="submit" variant="tinted" disabled={!input.trim() || save.isPending}>더하기</Button>
        </form>
        {err && <p role="alert" className="text-footnote font-semibold text-danger">{err}</p>}
        {confirmClear ? (
          <div className="grid gap-2 rounded-md bg-g p-3" role="alert">
            <p className="text-footnote font-semibold text-ink">
              {editing && editing.legacy.length > removeNoteIds.length
                ? "등록된 알레르기 품목을 모두 지울까요? 선택하지 않은 기존 메모는 그대로 남아요."
                : "등록된 알레르기를 모두 지울까요? 지우면 담임 선생님과 급식 안내에서 빠져요."}
            </p>
            <Button variant="danger" loading={save.isPending} onClick={() => commit([], true)}>모두 지우기</Button>
            <Button variant="plain" size="sm" onClick={() => setConfirmClear(false)}>돌아가기</Button>
          </div>
        ) : (
          <>
            <Button loading={save.isPending} onClick={submit}>저장하기</Button>
            <Button variant="plain" size="sm" onClick={() => setEditing(null)}>취소</Button>
          </>
        )}
      </Sheet>
    </>
  );
}

export function MemoryPage({ role = "teacher" }: { role?: Role }) {
  /* 12/24 #740: 보호자의 '선호'에는 상담·연락에 대한 말만 담겨 이름을 풀어 쓴다. 선생님·원장 화면은 그대로 */
  const kindName = (k: MemoryKind) => (role === "parent" && k === "preference" ? "상담과 연락" : KIND_LABEL[k]);
  const q = useMemories();
  const del = useDeleteMemory();
  const confirm = useConfirmMemory();
  const saved = useSavedAnswerStatus();
  const rule = useRuleDecision();
  const toast = useToast();
  const [target, setTarget] = useState<Memory | null>(null);
  /* 기억하지 않기로 한 것과 새 기억으로 바뀐 옛 기억은 보이지 않는다 */
  const items = (q.data ?? []).filter((m) => m.confirm_status !== "discarded" && !isSuperseded(m) && (m.content || m.kind === "rule"));
  /* 한 묶음에 기억이 많으면 처음 몇 개만 펼치고 나머지는 더 보기로 연다 */
  const [more, setMore] = useState<Record<string, boolean>>({});
  const groups = ORDER[role].map((k) => ({ kind: k, rows: items.filter((m) => m.kind === k) })).filter((g) => g.rows.length);
  /* 서버가 아직 이 역할에 기억을 열지 않았으면(403) 오류 대신 준비 중으로 안내한다 */
  const notOpen = q.error instanceof ApiError && q.error.status === 403;
  const failed = (title: string) => toast({ kind: "error", title, sub: "연결을 확인하고 다시 눌러 주세요" });

  const remove = () => {
    if (!target || typeof target.id !== "number") return;
    del.mutate(target.id, {
      onSuccess: () => { setTarget(null); toast({ kind: "ok", title: "기억을 지웠어요" }); },
      onError: (e) => { setTarget(null); if (e instanceof ApiError && e.status === 404) toast({ kind: "error", title: "이미 지워진 기억이에요" }); else failed("지우지 못했어요"); },
    });
  };
  const decide = (m: Memory, decision: "remember" | "discard") =>
    typeof m.id === "number" &&
    confirm.mutate({ id: m.id, decision }, {
      onSuccess: () => {
        const clear = m.structured?.clear_allergy === true;
        toast({ kind: "ok", title: decision === "remember" ? (clear ? "알레르기를 지웠어요" : "기억했어요") : (clear ? "기존 알레르기를 두었어요" : "기억하지 않았어요") });
      },
      onError: (e) => {
        if (e instanceof ApiError && e.status === 409) {
          toast({ kind: "error", title: "그사이 알레르기 정보가 바뀌었어요", sub: "최신 목록에서 확인해 주세요" });
          void q.refetch();
        } else {
          failed("처리하지 못했어요");
        }
      },
    });
  const toggle = (m: Memory) => {
    const next = statusOf(m) === "off" ? "active" : "off";
    saved.mutate({ id: String(m.id), status: next }, { onSuccess: () => toast({ kind: "ok", title: next === "off" ? "껐어요" : "켰어요" }), onError: () => failed("바꾸지 못했어요") });
  };
  const turnRuleOff = (m: Memory) => {
    rule.mutate(
      { ruleId: String(m.id), decision: "off" },
      { onSuccess: () => toast({ kind: "ok", title: "규칙을 껐어요" }), onError: () => failed("규칙을 끄지 못했어요") },
    );
  };

  return (
    <div className={`mx-auto max-w-[680px] px-4 ${role === "parent" ? "pb-28 lg:pb-10" : "pb-10"}`}>
      <ScreenTop audience={role === "parent" ? "parent" : "staff"} back={BACK[role]} title={MEMORY_TITLE} sub={SUB[role]} />
      {notOpen ? (
        <div className="mt-6"><StateView kind="empty" audience={role === "parent" ? "parent" : "staff"} title="준비 중이에요" sub={"열리면 알려 드릴게요"} /></div>
      ) : (
        <QueryState queries={[q]} skeleton={3} errorTitle="기억을 불러오지 못했어요">
          {role === "parent" && <ParentAllergies memories={items} onRefresh={() => q.refetch()} />}
          {groups.length === 0 ? (
            <div className="mt-6">
              <StateView
                kind="empty"
                audience={role === "parent" ? "parent" : "staff"}
                title="아직 기억한 내용이 없어요"
                sub={role === "parent" ? "요청에서 알려 주신 내용은\n확인하신 뒤에만 기억해요" : "카드를 거절하면\n그 이유가 여기에 쌓여요"}
              />
            </div>
          ) : (
            groups.map((g) => (
              <section key={g.kind} className="mt-5" aria-label={kindName(g.kind)}>
                <h2 className="mb-2 px-1 text-footnote font-semibold text-ink2">{kindName(g.kind)} {g.rows.length}</h2>
                <ul className="overflow-hidden rounded-lg bg-card shadow-card [&>li+li]:border-t [&>li+li]:border-sep">
                  {(more[g.kind] ? g.rows : g.rows.slice(0, SHOW)).map((m) => {
                    const pending = m.kind === "care_note" && m.confirm_status === "pending";
                    const category = m.kind === "care_note" ? careCategory(m) : null;
                    const clear = m.structured?.clear_allergy === true;
                    const existing = listOf(m.structured?.existing_items);
                    const removed = listOf(m.structured?.removed);
                    const state = m.kind === "saved_answer" ? SAVED_STATUS[statusOf(m) ?? ""] : m.kind === "rule" ? RULE_STATUS[statusOf(m) ?? ""] : undefined;
                    const head = m.kind === "care_note" ? (m.title ?? `${m.child_name ?? "아이"} 돌봄 메모`) : m.kind === "rule" ? ruleHead(m) : m.kind === "saved_answer" ? m.title : undefined;
                    return (
                      <li key={String(m.id)} className="flex items-start gap-3 px-3 py-3">
                        <span className="min-w-0 flex-1">
                          {category && <b className="block text-caption font-bold text-accent-ink">{category}</b>}
                          {head && <b className="block break-keep text-callout font-semibold">{head}</b>}
                          {!head && m.reason_code && (REASON_LABEL[m.reason_code] ?? m.reason_code) !== m.content && <b className="block text-caption font-bold text-accent-ink">{REASON_LABEL[m.reason_code] ?? m.reason_code}</b>}
                          {m.structured.reason_generated !== true && <span className="block break-keep text-callout text-ink">{m.content}</span>}
                          {pending && category === "알레르기" && existing.length > 0 && (
                            <span className="mt-0.5 block text-caption text-ink2">기존 알레르기: {existing.join(", ")}</span>
                          )}
                          {pending && category === "알레르기" && removed.length > 0 && (
                            <span className="mt-0.5 block text-caption font-semibold text-danger">빠지는 항목: {removed.join(", ")}</span>
                          )}
                          <span className="mt-0.5 flex items-center gap-2 text-caption text-ink2">
                            <time>{when(m.confirmed_at ?? m.created_at)}</time>
                            {pending && <b className="font-bold text-lav">확인 필요</b>}
                            {state && <b className="font-bold">{state}</b>}
                          </span>
                          {pending && (
                            <span className="mt-2 flex gap-2">
                              <button type="button" disabled={confirm.isPending} onClick={() => decide(m, "remember")} className="h-9 rounded-md bg-tint px-3 text-footnote font-semibold text-accent-ink active:scale-[.97] disabled:opacity-50">
                                {allergyConfirmLabel(clear, category === "알레르기" ? removed : [])}
                              </button>
                              <button type="button" disabled={confirm.isPending} onClick={() => decide(m, "discard")} className="h-9 rounded-md bg-fill px-3 text-footnote font-semibold text-ink active:scale-[.97] disabled:opacity-50">
                                {clear ? "그대로 두기" : "기억하지 않기"}
                              </button>
                            </span>
                          )}
                        </span>
                        {isDeletable(m) && !pending && (
                          <button type="button" onClick={() => setTarget(m)} aria-label="이 기억 지우기" className="h-9 shrink-0 rounded-md px-2.5 text-footnote font-semibold text-ink2 active:scale-[.97]">지우기</button>
                        )}
                        {m.kind === "saved_answer" && (
                          <button type="button" disabled={saved.isPending} onClick={() => toggle(m)} className="h-9 shrink-0 rounded-md px-2.5 text-footnote font-semibold text-ink2 active:scale-[.97] disabled:opacity-50">{statusOf(m) === "off" ? "켜기" : "끄기"}</button>
                        )}
                        {m.kind === "rule" && statusOf(m) === "active" && (
                          <button type="button" disabled={rule.isPending} onClick={() => turnRuleOff(m)} className="h-9 shrink-0 rounded-md px-2.5 text-footnote font-semibold text-ink2 active:scale-[.97] disabled:opacity-50">끄기</button>
                        )}
                      </li>
                    );
                  })}
                </ul>
                {g.rows.length > SHOW && (
                  <button type="button" onClick={() => setMore((p) => ({ ...p, [g.kind]: !p[g.kind] }))} className="mt-1.5 inline-flex min-h-9 items-center px-1 text-footnote font-semibold text-accent-ink active:scale-[.97]">
                    {more[g.kind] ? "접기" : `나머지 ${g.rows.length - SHOW}개 더 보기`}
                  </button>
                )}
              </section>
            ))
          )}
        </QueryState>
      )}
      <Sheet open={!!target} onClose={() => setTarget(null)} title="이 기억을 지울까요?">
        <p className="text-footnote text-ink2">지우면 유치온이 더 이상 이 내용을 참고하지 않아요.</p>
        {target && <p className="rounded-md bg-g p-3 text-callout">{target.content}</p>}
        <Button variant="danger" loading={del.isPending} onClick={remove}>지우기</Button>
        <Button variant="plain" size="sm" onClick={() => setTarget(null)}>취소</Button>
      </Sheet>
    </div>
  );
}
