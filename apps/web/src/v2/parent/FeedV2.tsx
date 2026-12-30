/* 학부모 v2 · 피드. 12/22 성주: 제목은 '피드', 오른쪽 위에 글쓰기·아이 앨범 아이콘(앨범 카드·글쓰기 버튼·칸 안내는 뺌).
   칸: 우리 반 · 원 소식 · 동네(선택 기능). 올라온 글은 둥근 테두리 카드(인스타 피드형).
   공감·댓글은 우리 반 글과 동네 글에(12/24 #740). 원 소식은 시간과 사진 수만. 사진은 원본 비율 그대로. */
import { useEffect, useMemo, useRef, useState, type UIEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "@/api/client";
import { isOwnPost, useAlbum, useDeletePost, usePosts, type Photo, type Post } from "@/api/feed";
import { useSession } from "@/app/session";
import { AuthPhoto } from "@/components/AuthPhoto";
import { useSheetBack } from "@/components/useSheetBack";
import { useToast } from "@/components/Toast";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { nameI, noMd } from "@/domain/notes";
import { NeighborhoodActions } from "@/features/feed/NeighborhoodFeed";
import { ComposeV2 } from "./ComposeV2";
import { MeetupsV2 } from "./MeetupsV2";
import PhotoZoom from "./PhotoZoom";
import { PostActions } from "./PostActions";
import { Ic } from "./ParentV2Layout";
import { isTodayKST } from "../live/when";
import { useChild, when } from "./data";
import { BState } from "./BState";
import { KidPick } from "./KidPick";
import { TabRow } from "./TabRow";

type FeedTab = "class" | "meetup" | "org" | "neighborhood";
/* 12/22 성주: 놓친 이야기는 뺌, 반 모임은 글 목록 위 접기 대신 따로 칸. 반 모임·동네는 팀 화면처럼 선택 기능이 켜졌을 때만 */
const FEED_TABS: { key: FeedTab; label: string }[] = [{ key: "class", label: "우리 반" }, ...(SHOW_OPTIONAL_FEATURES ? [{ key: "meetup" as const, label: "반 모임" }] : []), { key: "org", label: "원 소식" }, ...(SHOW_OPTIONAL_FEATURES ? [{ key: "neighborhood" as const, label: "동네" }] : [])];

type HoodPost = { id: string; body: string; author_label: string; created_at: string; photos: Photo[]; like_count: number; liked_by_me: boolean; comment_count: number };
/* 팀 서버 두 응답(반·원 글, 동네 글)을 같은 모양으로 */
/* 글쓴이 이름(예: 하늘이 보호자)과 좋아요·댓글 수는 서버가 준다. 이름은 #752 뒤로 온다 */
type ClassPost = Post & { author_label?: string | null; like_count?: number; liked_by_me?: boolean; comment_count?: number };
type Row = { town?: boolean; liked?: boolean; id: string; mine?: boolean; who: string; place: string; at: string; body: string; photos: Photo[]; like?: number; comment?: number; hood?: HoodPost };

export default function FeedV2() {
  const { user } = useSession();
  const { child, kids } = useChild();
  const [params, setParams] = useSearchParams();
  const postId = params.get("post");
  const notice = useQuery({ queryKey: ["feed", "post", postId], enabled: !!postId, retry: (count, error) => !(error instanceof ApiError && [403, 404].includes(error.status)) && count < 3, queryFn: () => api<{ post: ClassPost }>(`/api/v1/posts/${postId}`).then((r) => [r.post]) });
  const lost = !!postId && notice.error instanceof ApiError && [403, 404].includes(notice.error.status);
  /* 댓글 알림은 글 번호만 준다. 우리 원 글이면 그 글의 칸, 못 여는 글이면 이웃 원의 동네 글인지 찾아본다 */
  const tab: FeedTab = params.get("meetup") ? "meetup" : FEED_TABS.find((t) => t.key === params.get("tab"))?.key ?? (notice.data?.[0].lane === "org" ? "org" : lost && SHOW_OPTIONAL_FEATURES ? "neighborhood" : "class");
  const classLane = child ? { kind: "class" as const, id: child.classroom_id } : undefined;
  const [seenRooms, setSeenRooms] = useState<string[]>([]);
  const rooms = classLane && !seenRooms.includes(classLane.id) ? [...seenRooms, classLane.id] : seenRooms;
  if (tab === "meetup" && rooms !== seenRooms) setSeenRooms(rooms);
  const orgLane = user ? { kind: "org" as const, id: user.org_id } : undefined;
  const posts = usePosts(tab === "class" ? classLane : tab === "org" ? orgLane : undefined);
  const shown = postId ? notice : posts;
  /* 12/24 #740 새 글이 1분 넘게 안 뜨던 것: 피드를 보는 동안 30초마다, 창으로 돌아올 때 다시 읽는다(읽기만, AI 호출 없음) */
  const qc = useQueryClient();
  useEffect(() => {
    const again = () => { if (document.visibilityState === "visible") qc.invalidateQueries({ queryKey: ["feed", "posts"] }); };
    const t = setInterval(again, 30_000);
    document.addEventListener("visibilitychange", again);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", again); };
  }, [qc]);
  const hood = useQuery({ queryKey: ["feed", "neighborhood", 1], queryFn: () => api<{ items: HoodPost[]; total: number }>("/api/v1/feed/neighborhood?page=1&size=20"), enabled: tab === "neighborhood" });
  const album = useAlbum(classLane, child?.id);
  const [compose, setCompose] = useState(false);
  const room = child?.classroom_name ?? "우리 반";
  const name = child ? nameI(child.display_name) : "우리 아이";
  const myPhotos = (album.data ?? []).filter((p) => !p.media_type || p.media_type.startsWith("image/"));
  const today = myPhotos.filter((p) => isTodayKST(p.created_at)).length;

  const rows: Row[] = useMemo(() => tab === "neighborhood"
    ? (hood.data?.items ?? []).filter((h) => !postId || h.id === postId).map((h) => ({ id: h.id, who: h.author_label, place: "동네", at: h.created_at, body: h.body, photos: h.photos, like: h.like_count, comment: h.comment_count, hood: h }))
    : (shown.data ?? []).map((p: ClassPost) => ({ id: p.id, town: SHOW_OPTIONAL_FEATURES && !!p.share_neighborhood, mine: isOwnPost(p, user?.id), who: isOwnPost(p, user?.id) ? "나" : p.lane === "class" ? p.author_label || "우리 반 보호자" : "원 소식", like: p.like_count, liked: p.liked_by_me, comment: p.comment_count, place: p.lane === "class" ? kids.find((k) => k.classroom_id === p.classroom_id)?.classroom_name ?? room : "원", at: p.created_at, body: p.body, photos: p.photos })),
  [tab, hood.data, shown.data, user?.id, room, postId]);
  const gone = lost && !rows.length;
  const q = tab === "neighborhood" ? hood : shown;
  /* 보고 있는 동안 새로 온 글만 위에서 들어온다. 칸을 처음 열 때 있던 글은 그대로 */
  const seen = useRef<{ tab: string; ids: Set<string> } | null>(null);
  const seenKey = `${tab}|${tab === "class" ? classLane?.id : ""}`;
  const isNew = (id: string) => seen.current?.tab === seenKey && !seen.current.ids.has(id);
  useEffect(() => {
    if (!rows.length) return;
    const t = window.setTimeout(() => { seen.current = { tab: seenKey, ids: new Set(rows.map((r) => r.id)) }; }, 600);
    return () => window.clearTimeout(t);
  }, [seenKey, rows]);

  return (
    <>
      <header className="top">
        <h1 className="ttl">피드</h1>
        <div className="row" style={{ display: "flex", gap: 8 }}>
          {tab === "class" && (
            <button type="button" className="iconbtn" aria-label={`${room}에 글쓰기`} onClick={() => setCompose(true)} disabled={!classLane}>{Pen}</button>
          )}
          <Link className="iconbtn" to="/parent/child" aria-label={`${name} 사진${today ? `, 오늘 새 사진 ${today}장` : ""}`}>{Ic.feed}{today > 0 && <span className="dot" />}</Link>
        </div>
      </header>
      <main className="body">
        {/* 우리 반 소식·모임은 고른 아이의 반 것이다. 형제가 같은 반이면 바꿔도 같아서 두지 않는다 */}
        {(tab === "class" || tab === "meetup") && new Set(kids.map((k) => k.classroom_id)).size > 1 && <KidPick />}
        {/* 위의 아이 버튼과 헷갈리지 않게 이 줄은 밑줄만(12/25). 요청 탭의 종류 줄과 같은 모양 */}
        <TabRow look="under" label="소식 고르기" picked={tab}>
          {FEED_TABS.map((t) => <button key={t.key} type="button" role="tab" aria-selected={tab === t.key} className={tab === t.key ? "on" : ""} onClick={() => setParams({ tab: t.key }, { replace: true })}>{t.label}</button>)}
        </TabRow>

        {tab === "meetup" ? (
          /* 형제 반을 오가도 쓰던 모임 글이 지워지지 않게, 연 반은 가려만 둔다 */
          rooms.map((id) => <div key={id} hidden={id !== classLane?.id}><MeetupsV2 classroomId={id} viewerId={user?.id} targetId={id === classLane?.id ? params.get("meetup") : null} /></div>)
        ) : q.isPending ? <div className="skel" style={{ height: 240 }} /> : q.isError || gone ? (
          <BState face="sorry"><h3>{gone ? "내려간 글이에요" : "소식을 불러오지 못했어요"}</h3>{!gone && <button type="button" className="btn ghost" onClick={() => q.refetch()}>다시 불러오기</button>}</BState>
        ) : !rows.length ? (
          <BState face="guide"><h3>{tab === "org" ? "아직 원 소식이 없어요" : tab === "neighborhood" ? "아직 동네에 공유된 글이 없어요" : "아직 우리 반 이야기가 없어요"}</h3><p className="muted">새 글이 올라오면 여기에 보여요.</p></BState>
        ) : (
          <div className="ifeed">{rows.map((r) => tab === "org" ? <OrgPost key={r.id} row={r} start={!!postId} /> : <InstaPost key={r.id} row={r} fresh={isNew(r.id)} start={!!postId} />)}</div>
        )}
        {postId && <Link to={`/parent/feed?tab=${tab}`} className="btn ghost" style={{ marginTop: 12 }}>{tab === "org" ? "원 소식" : `${FEED_TABS.find((t) => t.key === tab)?.label} 글`} 모두 보기</Link>}
      </main>

      {compose && (
        <ComposeV2 lane={classLane} laneLabel={`${room} 소식`} kids={kids} onClose={() => setCompose(false)} />
      )}
    </>
  );
}

/** 인스타 피드형 글: 머리(누가·어디·언제) → 화면 폭 사진(원본 비율, 여러 장은 옆으로 넘김) → 본문 두 줄과 더 보기.
    동네 글은 팀 화면의 공감·댓글을 그대로 붙인다 */
/* 12/23 원 소식(벤치마킹: 키즈노트 공지·ClassDojo 스토리): 원 이름은 머리에 한 번, 글을 먼저, 사진은 모아 보기(1장 원본 비율, 2장 반반, 3장 이상 큰 1 + 작은 2, 남은 수 +N). 누르면 크게 넘겨 본다 */
/* 12/23 성주님 설계대로 학부모 원 소식에는 댓글을 안 보인다. 보이려면 true로 바꾼다 */
const ORG_COMMENTS = false;
function OrgPost({ row, start }: { row: Row; start?: boolean }) {
  const [view, setView] = useState<number | null>(null);
  const [more, setMore] = useState(false);
  const text = noMd(row.body).trim();
  const long = text.length > 120 || text.split("\n").length > 3;
  const ph = row.photos;
  const shown = ph.slice(0, 3);
  return (
    <article className="ipost opost">
      <div className="ipost-h">
        <span className="av sm c3" aria-hidden>{row.mine ? "나" : "원"}</span>
        <div className="grow"><b>{row.who}</b><span>{when(row.at)}{row.town && " · 원 전체와 동네"}</span></div>
      </div>
      {text && <p className={`opost-t${more || !long ? "" : " clamp"}`}>{text}</p>}
      {text && long && !more && <button type="button" className="ipost-more" onClick={() => setMore(true)}>더 보기</button>}
      {ph.length > 0 && (
        <div className={`opost-g n${Math.min(ph.length, 3)}`} aria-label={`사진 ${ph.length}장`}>
          {shown.map((p, k) => (
            <button key={p.id} type="button" className="opost-c" onClick={() => setView(k)} aria-label={`사진 ${k + 1} 크게 보기`}>
              <AuthPhoto photo={p} alt="" className="photo" fit="cover" />
              {k === 2 && ph.length > 3 && <span className="opost-more">+{ph.length - 3}</span>}
            </button>
          ))}
        </div>
      )}
      {ORG_COMMENTS && <PostActions postId={row.id} town={row.town} like={row.like ?? 0} liked={!!row.liked} comment={row.comment ?? 0} start={start} />}
      {view !== null && <PhotoZoom photos={ph} start={view} onClose={() => setView(null)} />}
    </article>
  );
}

function InstaPost({ row, fresh, start }: { row: Row; fresh?: boolean; start?: boolean }) {
  const [i, setI] = useState(0);
  const [more, setMore] = useState(false);
  const [menu, setMenu] = useState(false);
  const [ask, setAsk] = useState(false);
  const [delErr, setDelErr] = useState(false);
  const del = useDeletePost();
  const toast = useToast();
  /* 글 메뉴를 연 채 폰 뒤로 가기는 메뉴만 닫는다(#732 4번, 12/24 QA) */
  useSheetBack(menu, () => { setMenu(false); setAsk(false); });
  /* 사진을 내려받기 전에도 카드 높이를 고정해 아래 글이 밀리지 않게 한다. 원본은 contain으로 모두 보여 준다. */
  const text = noMd(row.body).trim();
  const long = text.length > 70 || text.includes("\n");
  const onScroll = (e: UIEvent<HTMLDivElement>) => { const el = e.currentTarget; setI(Math.round(el.scrollLeft / el.clientWidth)); };
  /* 12/23 성주: 웹에서는 옆으로 밀 수 없어 사진을 다 못 봤다 → 좌우 버튼·점 눌러 넘기기, 사진 누르면 크게 보기 */
  const strip = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<number | null>(null);
  const go = (k: number) => { const el = strip.current; if (el) el.scrollTo({ left: k * el.clientWidth, behavior: "smooth" }); };
  return (
    <article className={`ipost${fresh ? " comein" : ""}`}>
      <div className="ipost-h">
        <span className="av sm c3" aria-hidden>{row.who.slice(0, 1)}</span>
        <div className="grow"><b>{row.who}</b><span>{row.place} · {when(row.at)}</span></div>
        {row.photos.length > 1 && <span className="ipost-n">{i + 1}/{row.photos.length}</span>}
        {row.mine && <button type="button" className="ipost-menu" aria-label="글 메뉴" aria-expanded={menu} onClick={() => { setMenu(!menu); setAsk(false); }}>···</button>}
      </div>
      {/* #681 태웅님 8번: 내가 올린 글은 지울 수 있다(DELETE posts/{id}). 지우기 전에 한 번 묻는다 */}
      {menu && (
        <div className="ipost-del" role="group" aria-label="글 지우기">
          {ask ? (
            <>
              <p>이 글을 지울까요? 다른 보호자 화면에서도 사라져요.</p>
              <div className="row2">
                <button type="button" className="btn ghost" onClick={() => { setAsk(false); setMenu(false); }}>취소</button>
                <button type="button" className="btn danger" disabled={del.isPending} onClick={() => { setDelErr(false); del.mutate(row.id, { onSuccess: () => toast({ kind: "ok", title: "글을 지웠어요" }), onError: () => setDelErr(true) }); }}>{del.isPending ? "지우는 중" : "지우기"}</button>
              </div>
              {delErr && <p className="err" role="alert">지우지 못했어요. 다시 눌러 주세요.</p>}
            </>
          ) : <button type="button" className="btn ghost" onClick={() => { setAsk(true); setDelErr(false); }}>글 지우기</button>}
        </div>
      )}
      {row.photos.length > 0 && (
        <>
          <div className="ipost-wrap">
            <div className="ipost-ph" ref={strip} onScroll={onScroll} aria-label={`사진 ${row.photos.length}장`}>
              {row.photos.map((p, k) => <button key={p.id} type="button" className="ipost-slot" onClick={() => setView(k)} aria-label={`사진 ${k + 1} 크게 보기`}><AuthPhoto photo={p} alt={`올린 사진 ${k + 1}`} className="ipost-img" fit="contain" /></button>)}
            </div>
            {i > 0 && <button type="button" className="ipost-nav l" aria-label="이전 사진" onClick={() => go(i - 1)}>{Ic.prev}</button>}
            {i < row.photos.length - 1 && <button type="button" className="ipost-nav r" aria-label="다음 사진" onClick={() => go(i + 1)}>{Ic.next}</button>}
          </div>
          {row.photos.length > 1 && <div className="ipost-dots" role="group" aria-label="사진 고르기">{row.photos.map((_, k) => <button key={k} type="button" className={k === i ? "on" : ""} aria-label={`${k + 1}번째 사진`} aria-current={k === i} onClick={() => go(k)} />)}</div>}
          {view !== null && <PhotoZoom photos={row.photos} start={view} onClose={() => setView(null)} />}
        </>
      )}
      {row.hood && <div className="teamfit ipost-act"><NeighborhoodActions post={row.hood} page={1} start={start} /></div>}
      {text && (
        <p className={`ipost-c${more || !long ? "" : " clamp"}`}>{text}</p>
      )}
      {text && long && !more && <button type="button" className="ipost-more" onClick={() => setMore(true)}>더 보기</button>}
      {!row.hood && row.like !== undefined && <PostActions postId={row.id} like={row.like} liked={!!row.liked} comment={row.comment ?? 0} start={start} />}
    </article>
  );
}

const Pen = <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20h9" /><path d="M16.38 3.62a1 1 0 0 1 3 3L7.37 18.64a2 2 0 0 1-.86.5l-2.87.84a.5.5 0 0 1-.62-.62l.84-2.87a2 2 0 0 1 .5-.86z" /></svg>;
