import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";

/** 원장이 적어 둔 원 대표 전화번호. 아직 없으면 null, 불러오는 중·실패는 undefined. 자료에서 짐작해 채우지 않는다 */
export const useOrgPhone = () => useQuery({ queryKey: ["org-phone"], queryFn: async () => (await api<{ org_phone?: string | null }>("/api/v1/me")).org_phone ?? null, staleTime: 5 * 60_000 });

export function useSaveOrgPhone() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (phone: string | null) => api<{ phone: string | null }>("/api/v1/organization/phone", { method: "PUT", body: JSON.stringify({ phone }) }),
    onSuccess: (r) => qc.setQueryData(["org-phone"], r.phone),
  });
}
