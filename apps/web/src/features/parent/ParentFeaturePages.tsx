import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "@/api/client";
import { TYPE_LABEL, type RequestSummary } from "@/api/requests";
import { Icon } from "@/components/Icon";
import { QueryState } from "@/components/QueryState";
import { ScreenTop } from "@/components/ScreenTop";
import { StateView } from "@/components/StateView";
import { term } from "@/domain/wording";

type RequestListResult = { items: RequestSummary[]; total: number; page: number; size: number };
const fetchAllMyRequests = async () => {
  const size = 100;
  const first = await api<RequestListResult>(`/api/v1/requests?page=1&size=${size}`);
  const lastPage = Math.ceil(first.total / size);
  if (lastPage <= 1) return first;
  const rest = await Promise.all(
    Array.from({ length: lastPage - 1 }, (_, index) =>
      api<RequestListResult>(`/api/v1/requests?page=${index + 2}&size=${size}`),
    ),
  );
  return { ...first, items: [first, ...rest].flatMap((page) => page.items) };
};

export function ParentConsultationsPage() {
  const requests = useQuery({ queryKey: ["my-requests", "all"], queryFn: fetchAllMyRequests });
  const consultations = (requests.data?.items ?? []).filter((request) => request.type === "consultation");

  return (
    <div className="mx-auto max-w-[680px] px-4 pb-28 lg:pb-10">
      <ScreenTop audience="parent" back={{ to: "/parent/home", label: "홈" }} title="상담" sub="상담 요청과 예약 상태를 확인해요" />
      <Link to="/parent/requests/new?type=consultation" className="mb-4 flex min-h-14 items-center justify-center gap-2 rounded-xl bg-brand-fill px-4 text-callout font-semibold text-on-brand active:scale-[.98]">
        <Icon name="plus" className="size-4" />상담 요청하기
      </Link>
      <QueryState queries={[requests]} skeleton={3} errorTitle="상담 목록을 불러오지 못했어요">
        {consultations.length === 0 ? (
          <StateView kind="empty" audience="parent" title="진행 중인 상담이 없어요" sub="상담이 필요하면 원하는 내용과 시간을 선생님께 보내 주세요" />
        ) : (
          <ul className="overflow-hidden rounded-2xl bg-card shadow-card">
            {consultations.map((request) => (
              <li key={request.id} className="[&+&]:border-t [&+&]:border-sep">
                <Link to={`/parent/requests/${request.id}`} className="flex min-h-[76px] items-center gap-3 px-4 py-3 active:bg-fill">
                  <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-tint text-accent-ink"><Icon name="consult" className="size-5" /></span>
                  <span className="min-w-0 flex-1"><b className="block truncate text-callout">{request.title || `${TYPE_LABEL[request.type]} 요청`}</b><span className="mt-0.5 block truncate text-footnote text-ink2">{request.next_action || term(request.status_label)}</span></span>
                  <span className="shrink-0 rounded-full bg-lav-tint px-2.5 py-1 text-caption font-bold text-lav">{term(request.status_label)}</span>
                  <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </QueryState>
    </div>
  );
}
