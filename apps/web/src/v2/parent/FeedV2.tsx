/* 학부모 v2 · 피드(P11) 대략판. 스토리 줄(우리 아이 → 앨범) · 별빛반/원 · 게시물 카드.
   게시물 응답에 올린 사람 이름·좋아요·댓글이 없어 팀 화면과 같은 이름표(나·우리 반 보호자·원 소식)를 쓴다.
   올리기는 아직 팀 화면(/parent/old/feed)으로 연결. 사진은 원본 비율 그대로. */
import { useState } from "react";
import { Link } from "react-router";
import { useSession } from "@/app/session";
import { usePosts, type Post } from "@/api/feed";
import { AuthPhoto } from "@/components/AuthPhoto";
import { useAlbum } from "@/api/feed";
import { noMd } from "@/domain/notes";
import { Av, Ic } from "./ParentV2Layout";
import { useChild, when } from "./data";

export default function FeedV2() {
  const { user } = useSession();
  const { kids, child } = useChild();
  const [lane, setLane] = useState<"class" | "org">("class");
  const target = lane === "class" ? (child ? { kind: "class" as const, id: child.classroom_id } : undefined) : user ? { kind: "org" as const, id: user.org_id } : undefined;
  const posts = usePosts(target);
  const room = user?.classrooms?.find((c) => c.id === child?.classroom_id)?.name ?? "우리 반";

  return (
    <>
      <header className="top" style={{ flexDirection: "column", alignItems: "stretch", gap: 10 }}>
        <div className="between"><h1 className="ttl">피드</h1><Link className="iconbtn" to="/parent/old/feed" aria-label="게시물 올리기">{Ic.plus}</Link></div>
        <div className="stories">
          {kids.map((k) => <Story key={k.id} id={k.id} classroom={k.classroom_id} name={k.display_name} />)}
          <button type="button" className="story" onClick={() => setLane("class")} style={{ border: 0, background: "none", padding: 0 }}><span className={`ring${lane === "class" ? "" : " seen"}`}><span className="photo" style={{ display: "grid", placeItems: "center", fontWeight: 800, color: "var(--ink2)" }}>반</span></span>{room}</button>
          <button type="button" className="story" onClick={() => setLane("org")} style={{ border: 0, background: "none", padding: 0 }}><span className={`ring${lane === "org" ? "" : " seen"}`}><span className="photo c" style={{ display: "grid", placeItems: "center", fontWeight: 800, color: "var(--ink2)" }}>원</span></span>원 소식</button>
        </div>
        <div className="seg" role="group" aria-label="피드 보기">
          <button type="button" className={lane === "class" ? "on" : ""} aria-pressed={lane === "class"} onClick={() => setLane("class")}>{room}</button>
          <button type="button" className={lane === "org" ? "on" : ""} aria-pressed={lane === "org"} onClick={() => setLane("org")}>원</button>
        </div>
      </header>
      <main className="body">
        {lane === "class" && <p className="small" style={{ margin: "0 4px" }}>우리 반 보호자끼리 보는 칸이에요. 원에 할 말은 요청으로 보내 주세요.</p>}
        {posts.isPending ? <div className="skel" style={{ height: 300 }} /> : posts.isError ? (
          <div className="card"><h3>소식을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => posts.refetch()}>다시 불러오기</button></div>
        ) : !(posts.data ?? []).length ? (
          <div className="card"><h3>아직 올라온 소식이 없어요</h3></div>
        ) : (posts.data ?? []).map((p) => <PostV2 key={p.id} p={p} mine={p.author_id === user?.id} room={room} />)}
      </main>
    </>
  );
}

function Story({ id, classroom, name }: { id: string; classroom: string; name: string }) {
  const album = useAlbum({ kind: "class", id: classroom }, id);
  const first = album.data?.[0];
  return (
    <Link className="story" to="/parent/album">
      <span className="ring">{first ? <AuthPhoto photo={first} alt="" className="photo" /> : <span className="photo b" style={{ display: "block" }} />}</span>
      {name}
    </Link>
  );
}

function PostV2({ p, mine, room }: { p: Post; mine: boolean; room: string }) {
  const [i, setI] = useState(0);
  const who = mine ? "나" : p.lane === "class" ? "우리 반 보호자" : "원 소식";
  const photo = p.photos[i];
  return (
    <article className="post">
      <div className="ph">
        <Av size="sm" tone="c3" name={who} />
        <div style={{ flex: 1 }}><p style={{ margin: 0, padding: 0, fontWeight: 700 }}>{who}</p><p className="small" style={{ margin: 0, padding: 0 }}>{p.lane === "class" ? room : "원"} · {when(p.created_at)}</p></div>
        {p.photos.length > 1 && <span className="small">{i + 1}/{p.photos.length}</span>}
      </div>
      {photo && (
        <button type="button" onClick={() => setI((v) => (v + 1) % p.photos.length)} aria-label={p.photos.length > 1 ? "다음 사진" : "사진"} style={{ border: 0, padding: 0, background: "none", display: "block", width: "100%" }}>
          <AuthPhoto photo={photo} alt="올린 사진" className="photo full flat" fit="contain" />
        </button>
      )}
      {p.photos.length > 1 && (
        <div className="row" style={{ gap: 4, justifyContent: "center", padding: "8px 0 0" }} aria-hidden>
          {p.photos.map((_, k) => <span key={k} style={{ width: 6, height: 6, borderRadius: 3, background: k === i ? "var(--now)" : "var(--line)" }} />)}
        </div>
      )}
      {p.body && <p style={{ padding: "10px 16px 16px", margin: 0 }}>{noMd(p.body)}</p>}
    </article>
  );
}
