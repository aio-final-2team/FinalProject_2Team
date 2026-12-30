import { RELATION_LABEL } from "@/api/account";
import type { PickupGuardian } from "@/api/requests";

/** 등록된 인계자 단추. 이름이 "라온 보호자"처럼 누구인지 모를 때가 있어 관계를 늘 붙인다. 이름과 관계가 모두 같으면 고를 수 없으니 단추를 내지 않는다(이름을 직접 적는다) */
export function guardianChips(list: PickupGuardian[]) {
  const rel = (g: PickupGuardian) => (g.relation ? RELATION_LABEL[g.relation] ?? g.relation : "");
  return list.filter((g) => !list.some((o) => o.id !== g.id && o.display_name === g.display_name && o.relation === g.relation))
    .map((g) => ({ id: g.id, name: g.display_name, rel: rel(g), label: [g.display_name, rel(g)].filter(Boolean).join(" · ") }));
}
