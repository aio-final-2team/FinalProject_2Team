import { useChild } from "@/v2/parent/data";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "@/api/client";
import { TYPE_LABEL, type RequestSummary } from "@/api/requests";
import { ChildAvatar, type ProfilePhoto } from "@/components/ChildAvatar";
import { Icon } from "@/components/Icon";
import { QueryState } from "@/components/QueryState";
import { ScreenTop } from "@/components/ScreenTop";
import { StateView } from "@/components/StateView";
import { useBackTo } from "@/v2/parent/ParentV2Layout";
import { term } from "@/domain/wording";

type Child = { id: string; display_name: string; profile_photo?: ProfilePhoto };
type Me = { children: Child[] };
type RequestListResult = { items: RequestSummary[]; total: number; page: number; size: number };
export type BusState =
  | { running: false }
  | {
      running: true;
      remaining_stop_count: number;
      estimated_arrival_at: string | null;
      last_position_at: string | null;
      status: "awaiting_position" | "running" | "arrived" | "stale";
    };

const timeLabel = (value: string | null) =>
  value
    ? new Date(value).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false })
    : null;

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

export function ParentBusPage() {
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/v1/me") });
  /* 고른 아이는 홈·앨범과 같이 쓴다(12/25) */
  const { child: picked, pick: setSelectedId } = useChild();
  const selected = me.data?.children.find((child) => child.id === picked?.id) ?? me.data?.children[0];
  const bus = useQuery({
    queryKey: ["parent-bus", selected?.id],
    queryFn: () => api<BusState>(`/api/v1/children/${selected!.id}/bus`),
    enabled: !!selected,
    refetchInterval: (query) => query.state.data?.running ? 15_000 : false,
  });
  const back = useBackTo({ to: "/parent/home", label: "홈" });
  const arrived = bus.data?.running && bus.data.status === "arrived";
  const awaitingPosition = bus.data?.running && bus.data.status === "awaiting_position";

  return (
    <div className="mx-auto max-w-[680px] px-4 pb-28 lg:pb-10">
      <ScreenTop audience="parent" back={back} title="통학버스" sub="운행 중일 때 남은 정류장과 도착 예정 시간을 확인해요" />
      <QueryState queries={[me]} skeleton={2} errorTitle="아이 정보를 불러오지 못했어요">
        {(me.data?.children.length ?? 0) > 1 && (
          <div className="mb-4 flex gap-2 overflow-x-auto" role="group" aria-label="아이 선택">
            {me.data!.children.map((child) => (
              <button key={child.id} type="button" aria-pressed={selected?.id === child.id} onClick={() => setSelectedId(child.id)} className={`flex min-h-11 shrink-0 items-center gap-2 rounded-full px-3 text-footnote font-semibold ${selected?.id === child.id ? "bg-brand-fill text-on-brand" : "bg-card text-ink shadow-card"}`}>
                <ChildAvatar name={child.display_name} photo={child.profile_photo} size={28} />
                {child.display_name}
              </button>
            ))}
          </div>
        )}
        {selected && (
          <QueryState queries={[bus]} skeleton={2} errorTitle="버스 운행 정보를 불러오지 못했어요">
            {!bus.data?.running ? (
              <StateView kind="empty" audience="parent" title="지금은 운행 중이 아니에요" sub="버스 운행이 시작되면 남은 정류장과 도착 예정 시간을 보여 드려요" />
            ) : (
              <section className="overflow-hidden rounded-[24px] bg-card shadow-card">
                <div className="bg-brand-fill p-5 text-on-brand">
                  <div className="flex items-center justify-between gap-3">
                    <span className="inline-flex items-center gap-2 text-footnote font-bold"><i className="size-2 rounded-full bg-ok" />{arrived ? "도착" : "운행 중"}</span>
                    <span className="text-footnote font-semibold text-on-brand">{selected.display_name}</span>
                  </div>
                  <h2 className="mt-5 text-title font-bold">{arrived ? "버스가 정류장에 도착했어요" : awaitingPosition ? "버스 위치를 확인하고 있어요" : `도착까지 ${bus.data.remaining_stop_count}개 정류장이 남았어요`}</h2>
                  <p className="mt-1 text-callout text-on-brand">{arrived ? "아이를 맞이해 주세요" : timeLabel(bus.data.estimated_arrival_at) ? `도착 예정 ${timeLabel(bus.data.estimated_arrival_at)}` : "도착 예정 시간을 확인하고 있어요"}</p>
                </div>
                <dl className="grid grid-cols-2 gap-px bg-sep">
                  <div className="bg-card p-4"><dt className="text-footnote text-ink2">남은 정류장</dt><dd className="mt-1 text-title font-bold">{bus.data.remaining_stop_count}곳</dd></div>
                  <div className="bg-card p-4"><dt className="text-footnote text-ink2">마지막 위치</dt><dd className="mt-1 text-title font-bold">{timeLabel(bus.data.last_position_at) ?? "확인 중"}</dd></div>
                </dl>
                {bus.data.status === "stale" && <p className="m-4 rounded-xl bg-[#FFF3E5] p-3 text-footnote text-[#8B541D]">최근 위치가 늦게 들어오고 있어요. 잠시 후 다시 확인해 주세요.</p>}
              </section>
            )}
          </QueryState>
        )}
      </QueryState>
    </div>
  );
}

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
