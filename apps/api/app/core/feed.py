"""[제안] T54: 칸 권한을 먼저 검사하고, 아이 사진은 같은 반 안에서 보여 줘요."""

from app.core import config
from app.core.errors import ApiError
from app.core.media import same_file_key
from agents.photos.quality import BLUR_THRESHOLD

# 지운 글·댓글 자리에 남기는 글이에요. 내용은 지우고 누가 언제 지웠는지만 남겨요.
ERASED = "(지운 글)"
# 답글이 남아 있는 댓글을 지우면 그 자리에 이 말만 보여요. 옛 앱도 본문으로 봐요.
GONE_COMMENT = "지운 댓글이에요"


def lane_access(user, lane, target_id, classrooms, children, deny):
    if lane == "org":
        if target_id != user.org_id:
            deny(404)
        # 원 칸도 보호자는 지금 연결된 아이가 있어야 연다. 퇴소 등으로 연결이 끝나면 다른 반 보호자처럼 막는다.
        if user.role == "parent" and not any(user.id in c["guardian_ids"] for c in children.values()):
            deny(403)
    else:
        if target_id not in classrooms:
            deny(404)
        if user.role != "parent" or not any(
            c["classroom_id"] == target_id and user.id in c["guardian_ids"] for c in children.values()
        ):
            deny(403)


def tags_in_scope(lane, target_id, tags, children):
    for child_id in tags:
        child = children.get(child_id)
        if child is None or (lane == "class" and child["classroom_id"] != target_id):
            raise ApiError(422, "VALIDATION_FAILED", child_id=str(child_id))


def shareable(post, photo, children):
    """동네 공개로 더 넓게 보여도 되는 사진인지 봐요. 표시된 아이마다 글쓴이의 자녀이거나 보호자가 동네 공개에 동의했어야 해요."""
    return all(child_id in children and (post["author_id"] in children[child_id]["guardian_ids"]
                                         or children[child_id].get("neighborhood_ok"))
               for child_id in photo["child_ids"])


def visible(user, post, photo, children):
    if post["author_id"] == user.id:  # 올린 사람은 이미 원본을 가진 사람이라 자기 글 사진은 늘 봐요.
        return True
    # 선택 기능을 끄면 동네 공개도 꺼진 것으로 봐요. 동의가 없는 아이가 표시된 사진은 평소 범위로만 보여요.
    if post.get("share_neighborhood") and config.settings.optional_features and shareable(post, photo, children):
        return True
    if user.role in ("teacher", "director"):
        return post["lane"] == "org"
    classrooms = {c["classroom_id"] for c in children.values() if user.id in c["guardian_ids"]}
    return all(child_id in children and children[child_id]["classroom_id"] in classrooms
               for child_id in photo["child_ids"])


def photo_view(photo):
    # 내부 저장 경로·숨은 사진의 태그/건수는 응답에 넣지 않아요.
    return {key: photo[key] for key in ("id", "post_id", "media_type", "size_bytes", "created_at")} | {
        "file_url": f"/api/v1/photos/{photo['id']}/file",
        "blurry": photo.get("blur_score") is not None and photo["blur_score"] < BLUR_THRESHOLD,
        "similar_photo_ids": photo.get("similar_photo_ids", []),
        "same_file_key": same_file_key(photo)}


def with_i(name):
    """받침 있는 이름 뒤에 '이'를 붙여요(하늘 → 하늘이, 바다 → 바다)."""
    code = ord(name[-1]) - 0xAC00 if name else -1
    return name + "이" if 0 <= code < 11172 and code % 28 else name


def class_author(post, children):
    """우리 반 글의 글쓴이를 "하늘이 보호자"처럼 그 반 아이 이름으로만 보여요. 반 모임 참석자 명단과 같은 범위예요."""
    if post["lane"] != "class":
        return None
    kids = sorted(c["display_name"] for c in children.values()
                  if c["classroom_id"] == post["classroom_id"] and post["author_id"] in c["guardian_ids"])
    return "·".join(map(with_i, kids)) + " 보호자" if kids else "우리 반 보호자"


def post_view(user, post, photos, children):
    allowed = {p["id"] for p in photos if visible(user, post, p, children)}
    return {key: post[key] for key in ("id", "lane", "classroom_id", "author_id", "body", "status", "created_at")} | {
        "author_label": class_author(post, children), "share_neighborhood": post.get("share_neighborhood", False),
        "photos": [photo_view({**p, "similar_photo_ids": [i for i in p.get("similar_photo_ids", []) if i in allowed]})
                   for p in photos if p["id"] in allowed]}


def neighborhood_view(post, org_name, photos):
    return {key: post[key] for key in ("id", "body", "created_at")} | {
        "author_label": f"{org_name} 학부모", "photos": [photo_view(p) for p in photos]}


def check_sharing(user, post, author_role, deny):
    if user.role != "parent" or author_role != "parent" or post["lane"] != "org":
        raise ApiError(422, "VALIDATION_FAILED", field="share_neighborhood")
    if post["author_id"] != user.id:
        deny(403)


def can_delete_comment(user, post, comment):
    return comment["author_id"] == user.id or (user.role == "director" and post["org_id"] == user.org_id)


def comment_author(user, post, comment, name, org_name, role):
    """동네에 걸린 글의 댓글은 이름 대신 원 이름으로만 보여요. 보호자 이름엔 아이 이름이 들어 있어요."""
    if comment["org_id"] == user.org_id and not post.get("share_neighborhood") and post["org_id"] == user.org_id:
        return name
    if comment["author_id"] == user.id:
        return "나"
    return f"{org_name} " + {"teacher": "선생님", "director": "원장님"}.get(role, "학부모")


def comment_view(user, post, comment, author, target=None):
    """author·target은 쓴 사람과 답을 받은 사람이에요(author_id·org_id·name·org_name·role)."""
    label = lambda who: comment_author(user, post, who, who["name"], who["org_name"], who["role"])
    gone = comment["deleted_at"] is not None
    return {key: comment[key] for key in ("id", "post_id", "created_at", "parent_id", "like_count", "liked_by_me")} | {
        "body": GONE_COMMENT if gone else comment["body"], "author_label": "" if gone else label(author),
        "reply_to_label": label(target) if target else None, "deleted": gone,
        "can_delete": not gone and can_delete_comment(user, post, comment)}


def comment_notices(user, post, comment, answered):
    """새 댓글을 알릴 사람과 앱 안 한 줄이에요. 한 사람에게 한 번만, 지운 댓글의 주인과 나는 빼요."""
    people = {post["author_id"]: (post["org_id"], None)}
    for row in answered:
        # 동네 공개를 끈 글은 다른 원 사람이 더 못 열어요.
        if not row["deleted_at"] and (row["org_id"] == post["org_id"] or post.get("share_neighborhood")):
            people[row["author_id"]] = (row["org_id"], "내 댓글에 답글이 달렸어요")
    return [(uid, org, body, f"feed_comment:{comment['id']}:{uid}") for uid, (org, body) in people.items() if uid != user.id]


def page(items, page, size, sort):
    items.sort(key=lambda row: (row["created_at"], row["id"]), reverse=sort.startswith("-"))
    return {"items": items[(page-1)*size:page*size], "total": len(items), "page": page, "size": size}
