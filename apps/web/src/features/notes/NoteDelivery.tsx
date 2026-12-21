import { useMutation, useQuery } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { Button } from "@/components/Button";
import { useToast } from "@/components/Toast";

type Result = { failed_count: number; pending_count: number; retryable_count: number };

export function NoteDelivery({ inputId, versions }: { inputId: string; versions: (number | undefined)[] }) {
  const path = `/api/v1/daily-notes/drafts/${inputId}/delivery`;
  const toast = useToast();
  const result = useQuery({
    queryKey: ["note-delivery", inputId, versions],
    queryFn: () => api<Result>(path),
    staleTime: 0,
    retry: false,
    refetchInterval: (q) => !q.state.error && q.state.data?.pending_count ? 15_000 : false,
  });
  const resend = useMutation({
    mutationFn: () => api<{ requeued_count: number }>(`${path}/retry`, { method: "POST" }),
    retry: false,
    onSuccess: ({ requeued_count: n }) =>
      toast({ kind: "ok", title: n ? `${n}명에게 알림을 다시 보내도록 요청했어요` : "다시 보낼 알림이 없어요" }),
    onError: () => toast({ kind: "error", title: "다시 보내기 요청을 확인하지 못했어요", sub: "발송 결과를 다시 확인해 주세요." }),
    onSettled: async () => { await result.refetch(); },
  });

  if (result.error instanceof ApiError && result.error.status === 404) return null;
  if (result.isError) return (
    <div role="alert" className="mt-3 flex flex-wrap items-center justify-between gap-2 px-1 text-footnote text-ink2">
      앱 알림 발송 결과를 불러오지 못했어요
      <Button type="button" variant="plain" loading={result.isFetching} onClick={() => result.refetch()}>새로고침</Button>
    </div>
  );
  if (!result.data) return null;
  const { failed_count: failed, retryable_count: available, pending_count: pending } = result.data;
  if (!failed && !pending) return null;
  return (
    <section aria-label="앱 알림 발송 결과" className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-[22px] bg-card p-4 shadow-card">
      <div role="status" className="grid gap-1 text-footnote text-ink2">
        {failed > 0 && <b className="text-callout text-danger">앱 알림이 안 간 보호자 {failed}명</b>}
        {failed > available && <span>비활성 계정 {failed - available}명은 다시 보낼 수 없어요.</span>}
        {pending > 0 && <span>보호자 {pending}명에게 앱 알림을 보내는 중이에요.</span>}
      </div>
      {available > 0 && (
        <Button type="button" variant="tinted" loading={resend.isPending} onClick={() => resend.mutate()}>
          {available < failed ? `${available}명에게 다시 보내기` : "다시 보내기"}
        </Button>
      )}
    </section>
  );
}
