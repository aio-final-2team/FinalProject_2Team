import { useRuleDecision, type Memory } from "@/api/memory";
import { useToast } from "@/components/Toast";
import { inUse } from "@/domain/memoryUse";
import { Fail } from "./OnState";

/** 켜고 끄는 스위치(12/29 성주). 누르는 자리는 44px, 켜짐은 파랑, 꺼짐은 테두리만 */
export function Switch({ on, label, disabled, onChange }: { on: boolean; label: string; disabled?: boolean; onChange: () => void }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled} onClick={onChange}
      style={{ flex: "none", minWidth: 52, minHeight: 44, padding: 0, border: 0, background: "none", display: "grid", placeItems: "center", opacity: disabled ? 0.5 : 1 }}>
      <span aria-hidden="true" style={{ boxSizing: "border-box", width: 48, height: 28, padding: 2, borderRadius: 14, display: "block", border: `2px solid ${on ? "var(--blue)" : "var(--ink3)"}`, background: on ? "var(--blue)" : "transparent", transition: "background .16s ease" }}>
        <span style={{ display: "block", width: 20, height: 20, borderRadius: 10, background: on ? "#fff" : "var(--ink3)", transform: `translateX(${on ? 20 : 0}px)`, transition: "transform .16s ease" }} />
      </span>
    </button>
  );
}

/** 규칙 스위치. 지금 서버는 끄기만 받고 끈 규칙을 다시 켜면 409라, 꺼진 뒤에는 누를 수 없다(다시 켜기는 서버에 요청) */
export function RuleSwitch({ m, label }: { m: Memory; label: string }) {
  const rule = useRuleDecision();
  const toast = useToast();
  const on = inUse(m);
  return (
    <>
      <Switch on={on} label={label} disabled={!on || rule.isPending} onChange={() => rule.mutate({ ruleId: String(m.id), decision: "off" }, { onSuccess: () => toast({ kind: "ok", title: "규칙을 껐어요" }) })} />
      {rule.isError && <Fail>규칙을 끄지 못했어요. 다시 눌러 주세요.</Fail>}
    </>
  );
}
