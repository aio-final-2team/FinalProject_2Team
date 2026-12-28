import { RELATION_LABEL } from "@/api/account";
import type { PickupGuardian } from "@/api/requests";

/** 등록된 인계자 단추. 이름이 같은 분이 있으면 관계를 붙이고, 관계까지 같으면 고를 수 없으니 단추를 내지 않는다(이름을 직접 적는다) */
export function guardianChips(list: PickupGuardian[]) {
  const twins = (g: PickupGuardian) => list.filter((o) => o.id !== g.id && o.display_name === g.display_name);
  return list.filter((g) => !twins(g).some((o) => o.relation === g.relation))
    .map((g) => ({ id: g.id, name: g.display_name, label: twins(g).length && g.relation ? `${g.display_name} · ${RELATION_LABEL[g.relation]}` : g.display_name }));
}
