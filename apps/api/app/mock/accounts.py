"""계정의 메모리 저장소예요. 초기화할 때 함께 비워요."""

from datetime import timedelta
from contextlib import contextmanager
from copy import deepcopy
from uuid import uuid4

from app.core import media, signup, sms
from app.core.constants import CONSENT_VERSION, SIGNUP_PHONE_MESSAGE, SIGNUP_PHONE_WINDOW_SECONDS
from app.core.errors import ApiError
from app.mock import store


def get_account(account_id):
    return store.state().accounts.get(account_id)


def by_phone(phone):
    return next((a for a in store.state().accounts.values() if a.phone == phone and a.is_active), None)


def by_kakao(kakao_id):
    with store._lock:
        return next((a for a in store.state().accounts.values() if a.kakao_id == kakao_id and a.is_active), None)


def link_kakao(account_id, kakao_id):
    with store._lock:
        account = signup.active_account(get_account(account_id))
        owner = by_kakao(kakao_id)
        if owner and owner.id != account_id:
            raise ApiError(409, "KAKAO_TAKEN", "이미 다른 계정에 연결한 카카오예요.")
        account.kakao_id = kakao_id


def unlink_kakao(account_id):
    with store._lock:
        account = get_account(account_id)
        signup.check_unlink(account)
        account.kakao_id = None


@contextmanager
def _withdrawal():
    with store._lock:
        state = store.state()
        before = deepcopy(vars(state))
        try:
            yield state
        except Exception:
            state.__dict__.clear()
            state.__dict__.update(before)
            raise


def _delete_content(member):
    from agents.photos.org_model import forget
    from app.mock.feed import erase_comment, soft_delete
    state = store.state()
    posts = {p["id"] for p in state.feed_posts.values() if p["author_id"] == member.id}
    names = []
    for post_id in posts:
        if not state.feed_posts[post_id]["deleted_at"]:
            names.extend(soft_delete(member, post_id, reason="withdrawn"))
    # 예전에 지운 글에 사진이 남아 있으면 같이 지워요.
    photos = [state.feed_photos.pop(key) for key, p in list(state.feed_photos.items()) if p["post_id"] in posts]
    photo_ids = {p["id"] for p in photos}
    faces = {key for key, f in state.class_photo_faces.items() if f.get("feed_photo_id") in photo_ids}
    state.class_photo_faces = {key: f for key, f in state.class_photo_faces.items() if key not in faces}
    state.face_gallery = {key: g for key, g in state.face_gallery.items() if g["source_face_id"] not in faces}
    if photos or names:
        forget(member.org_id)
    # 남이 답글을 단 댓글은 내용만 지우고 자리를 남겨요.
    answered = {c["parent_id"] for c in state.feed_comments.values() if not c["deleted_at"] and c["author_id"] != member.id}
    for comment in [c for c in state.feed_comments.values() if c["author_id"] == member.id]:
        erase_comment(comment)
        if comment["id"] not in answered:
            del state.feed_comments[comment["id"]]
    for comment in state.feed_comments.values():
        for key in ("parent_id", "reply_to_id"):
            if comment[key] not in state.feed_comments:
                comment[key] = None
    state.feed_comment_likes = {key: v for key, v in state.feed_comment_likes.items() if v["user_id"] != member.id}
    state.feed_likes = {key: v for key, v in state.feed_likes.items() if v["user_id"] != member.id}
    videos = [state.growth_videos.pop(key) for key, v in list(state.growth_videos.items()) if v["requester_id"] == member.id]
    return names + [p["storage_path"] for p in photos + videos]


def withdraw(account_id, password=None):
    from app.mock.class_photos import clear_faces
    names = []
    with _withdrawal() as state:
        account = signup.active_account(get_account(account_id))
        members = [u for u in state.users.values() if u.account_id == account_id]
        last = any(u.is_active and u.role == "director" and not any(
            other.org_id == u.org_id and other.role == "director" and other.is_active and other.account_id != account_id
            for other in state.users.values()) for u in members)
        signup.check_withdrawal(account, password, last)
        for member in members:
            names.extend(_delete_content(member))
        ids = {u.id for u in members}
        # 기억해 둔 정보(말투·돌봄 메모·거절 이유)와 내 응대 규칙도 탈퇴와 함께 지워요. 규칙 제안 카드에 적힌 규칙 글도 비워요.
        for memory in state.memories.values():
            if memory.owner_id in ids and memory.deleted_at is None:
                memory.deleted_at, memory.content, memory.structured = signup.now(), "", {}
        for card in state.cards.values():
            if card.kind == "rule_proposal" and card.assignee_id in ids:
                card.draft = {"summary": ""}
        state.rules = {key: rule for key, rule in state.rules.items() if rule.owner_id not in ids}
        affected = [c for c in state.children.values() if ids.intersection(c.guardian_ids)]
        state.consents = {k: at for k, at in state.consents.items() if k[1] not in ids}
        state.guardian_relations = {k: v for k, v in state.guardian_relations.items() if k[1] not in ids}
        state.join_requests = {k: r for k, r in state.join_requests.items() if r["account_id"] != account_id}
        for invite in state.invites.values():
            if (invite["phone"] == account.phone or invite["created_by"] in ids) and not invite["used_at"]:
                invite["revoked_at"] = invite["revoked_at"] or signup.now()
        state.refresh_tokens = {k: r for k, r in state.refresh_tokens.items()
                                if r["account_id"] != account_id and r["user_id"] not in ids}
        state.push_devices = {k: r for k, r in state.push_devices.items() if r["user_id"] not in ids}
        for member in members:
            member.is_active, member.token_version = False, member.token_version + 1
            state.membership_used_at.pop(member.id, None)
            store.add_event(None, "member_withdrawn", org_id=member.org_id, actor_type="user", actor_id=member.id)
        for child in affected:
            child.guardian_ids = [uid for uid in child.guardian_ids if uid not in ids]
            if not any((u := state.users.get(uid)) and u.is_active and u.role == "parent"
                       and (child.org_id, uid, "child_face", CONSENT_VERSION) in state.consents for uid in child.guardian_ids):
                clear_faces(child.id)
        state.phone_verifications = {k: r for k, r in state.phone_verifications.items() if r.phone != account.phone}
        account.phone = account.password_hash = account.kakao_id = account.phone_verified_at = None
        account.display_name, account.is_active, account.deleted_at = "탈퇴한 사용자", False, signup.now()
        account.token_version += 1
        account.join_failures = []
    media.remove_files(names)


def start_phone(phone):
    with store._lock:
        rows = [r for r in store.state().phone_verifications.values() if r.phone == phone]
        since = signup.now() - timedelta(seconds=SIGNUP_PHONE_WINDOW_SECONDS)
        row, code = signup.phone_challenge(phone, sum(r.created_at > since for r in rows))
        sms.send(phone, SIGNUP_PHONE_MESSAGE.format(code=code))
        for old in rows:
            old.expires_at = min(old.expires_at, row.created_at)
        store.state().phone_verifications[row.id] = row
        return code


def verify_phone(phone, code):
    with store._lock:
        row = max((r for r in store.state().phone_verifications.values()
                   if r.phone == phone and r.verified_at is None), key=lambda r: r.created_at, default=None)
        error = signup.check_phone_code(row, code)
    if error:
        raise error


def create_account(phone, display_name, password_hash, kakao_id):
    with store._lock:
        rows = list(store.state().accounts.values())
        if any(a.phone == phone and a.is_active for a in rows):
            raise ApiError(409, "PHONE_TAKEN", "이미 가입한 번호예요. 로그인해 주세요.")
        if kakao_id and any(a.kakao_id == kakao_id and a.is_active for a in rows):
            raise ApiError(409, "KAKAO_TAKEN", "이미 다른 계정에 연결한 카카오예요.")
        for old in rows:
            if not old.is_active:
                if old.phone == phone:
                    old.phone = None
                if kakao_id and old.kakao_id == kakao_id:
                    old.kakao_id = None
        account = signup.Account(uuid4(), phone, display_name, password_hash, kakao_id,
                                 phone_verified_at=signup.now(), created_at=signup.now())
        store.state().accounts[account.id] = account
        return account


def pending_invites(phone):
    with store._lock:
        return sum(r["phone"] == phone and r["expires_at"] > signup.now()
                   and r.get("used_at") is None and r.get("revoked_at") is None
                   for r in store.state().invites.values())


def memberships(account_id, *, user_id=None):
    with store._lock:
        members = [u for u in store.state().users.values() if u.is_active
                   and (u.account_id == account_id if account_id else u.id == user_id)]
        used = store.state().membership_used_at
        members.sort(key=lambda u: (-used[u.id].timestamp() if u.id in used else float("inf"), str(u.id)))
        return [{"user_id": u.id, "org_id": u.org_id, "org_name": store.state().organizations[u.org_id]["name"],
                 "role": u.role} for u in members]


def select_membership(account_id, user_id):
    with store._lock:
        member = store.get_user(user_id)
        if member is None or not member.is_active or member.account_id != account_id:
            raise ApiError(404, "NOT_FOUND")
        store.state().membership_used_at[user_id] = signup.now()
