"""호스트 복원 사전 검사와 DB 재적용에서 공유하는 표준 라이브러리 전용 검증."""

import json
import sys
from datetime import datetime
from uuid import UUID

FEED_ACTIONS = ("feed_post_deleted", "feed_post_hidden", "photo_scope_changed", "feed_comment_deleted")


def validate(data):
    """기존 무버전 자료는 v1로 읽고, 적용에 필요한 값은 변경 전에 전부 검사한다."""
    def require(condition):
        if not condition:
            raise ValueError("재적용 자료의 버전·필수 항목·자료형을 확인해 주세요.")

    def identifier(value):
        require(isinstance(value, (str, UUID)))
        UUID(str(value))

    def timestamp(value):
        require(isinstance(value, (str, datetime)))
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
        require(parsed.utcoffset() is not None)

    try:
        require(isinstance(data, dict))
        require(type(data.get("version", 1)) is int and data.get("version", 1) == 1)
        for key in ("since", "exported_at"):
            timestamp(data[key])
        specs = {
            "posts_deleted": ("id org_id", "deleted_at"), "posts_hidden": ("id org_id", ""),
            "memories_deleted": ("id org_id", "deleted_at"), "withdrawn_children": ("child_id org_id", ""),
            "comments_deleted": ("id org_id", "deleted_at"), "records_deleted": ("id org_id", "deleted_at"),
            "accounts_withdrawn": ("id", "deleted_at"), "orgs_purged": ("org_id", "purged_at"),
            "events": ("org_id", "created_at"),
        }
        optional = {"comments_deleted", "records_deleted", "accounts_withdrawn", "orgs_purged"}
        for name, (ids, times) in specs.items():
            items = data.get(name, []) if name in optional else data[name]
            require(isinstance(items, list))
            for item in items:
                require(isinstance(item, dict))
                for key in ids.split():
                    if name == "memories_deleted" and key == "id":
                        require(type(item[key]) is int and 0 < item[key] < 2**63)
                    else:
                        identifier(item[key])
                for key in times.split():
                    timestamp(item[key])
                if name == "withdrawn_children" and "at" in item:
                    timestamp(item["at"])
                if name == "orgs_purged":
                    require(isinstance(item["counts"], dict))
                    require(all(isinstance(k, str) and type(v) is int and v >= 0
                                for k, v in item["counts"].items()))
                if name == "events":
                    require(item["actor_type"] in ("user", "agent", "system"))
                    if item["actor_id"] is not None:
                        identifier(item["actor_id"])
                    require(item["agent_name"] is None or isinstance(item["agent_name"], str))
                    require(item["action"] in FEED_ACTIONS)
                    require(isinstance(item["detail"], dict))
                    json.dumps(item["detail"], allow_nan=False)
                    if item["action"] == "photo_scope_changed" and item["detail"].get("withdrawn"):
                        identifier(item["detail"]["child_id"])
        dated_children = {str(e["detail"]["child_id"]) for e in data["events"]
                          if e["action"] == "photo_scope_changed" and e["detail"].get("withdrawn")}
        require(all("at" in child or str(child["child_id"]) in dated_children
                    for child in data["withdrawn_children"]))
    except (KeyError, TypeError, ValueError, OverflowError):
        raise ValueError("재적용 자료의 버전·필수 항목·자료형을 확인해 주세요.") from None
    return data


if __name__ == "__main__":
    try:
        validate(json.load(sys.stdin))
    except (ValueError, TypeError):
        sys.exit("재적용 자료 검증에 실패했어요.")
