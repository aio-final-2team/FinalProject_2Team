"""서비스를 그만둔 원 하나를 정리해요. --apply 없이 실행하면 지울 줄 수와 파일 수만 보여 줘요."""

from app.core.startup_errors import uuid_argument

import argparse
import json
import logging
from datetime import datetime, timezone

from sqlalchemy import text

from agents.photos.org_model import forget
from app.core.db import location_count, transaction
from app.core.pii_fields import index_value, read_value
from app.maintenance.withdraw_child import remove_files
from app.modules.photos.class_photos import lock_org
from db.seeds.qa_orgs import DELETE_ORDER, remove_signup_orphans, signup_accounts

log = logging.getLogger(__name__)


def delete_in(connection, org_id, accounts):
    key = {"org": org_id}
    connection.execute(text("UPDATE class_meetups SET status='open',fixed_slot_id=NULL WHERE org_id=:org"), key)
    counts = {table: location_count(connection, org_id, delete=True) if table == "bus_positions" else
              connection.execute(text(f"DELETE FROM {table} WHERE org_id=:org"), key).rowcount
              for table in DELETE_ORDER}
    remove_signup_orphans(connection, accounts)
    connection.execute(text("DELETE FROM organizations WHERE id=:org"), key)
    return counts


def purge(org_id, apply=False):
    key = {"org": org_id}
    with transaction() as connection:
        if apply:
            lock_org(connection, org_id)
        if not connection.scalar(text("SELECT id FROM organizations WHERE id=:org" +
                                      (" FOR UPDATE" if apply else "")), key):
            return None
        accounts = signup_accounts(connection, org_id)
        # 다른 원에서 쓰는 경로는 남겨요. 업로드한 문서는 원본 파일 없이 조각만 DB에 있어요.
        names = list(connection.scalars(text("""
            WITH files AS (
                SELECT org_id,storage_path AS path FROM feed_photos
                UNION ALL SELECT org_id,storage_path FROM class_photos
                UNION ALL SELECT org_id,storage_path FROM meal_photos
                UNION ALL SELECT org_id,profile_photo_path FROM children
                UNION ALL SELECT org_id,storage_path FROM growth_videos
                UNION ALL SELECT org_id,audio_path FROM consultation_notes
            )
            SELECT path FROM files WHERE org_id=:org AND path IS NOT NULL
            EXCEPT SELECT path FROM files WHERE org_id<>:org
        """), key))
        # 공용 계정과 인증 기록은 미리보기에서도 빼요.
        orphan_phones = connection.scalars(text("""SELECT a.phone
            FROM accounts a WHERE a.id=ANY(:accounts)
            AND NOT EXISTS(SELECT 1 FROM users WHERE account_id=a.id AND org_id<>:org)
            AND NOT EXISTS(SELECT 1 FROM join_requests WHERE account_id=a.id AND org_id<>:org)
            AND NOT EXISTS(SELECT 1 FROM invites WHERE used_by_account=a.id AND org_id<>:org)
        """), {**key, "accounts": accounts}).all()
        phone_indices = [index_value(read_value(phone, "accounts.phone"), "phone_verifications.phone")
                         for phone in orphan_phones if phone is not None]
        exclusive = (len(orphan_phones), connection.scalar(text(
            "SELECT count(*) FROM phone_verifications WHERE phone_index=ANY(:phones)"), {"phones": phone_indices}))
        if apply:
            counts = delete_in(connection, org_id, accounts)
        else:
            counts = {table: location_count(connection, org_id) if table == "bus_positions" else
                      connection.scalar(text(f"SELECT count(*) FROM {table} WHERE org_id=:org"), key)
                      for table in DELETE_ORDER}
        counts.update(organizations=1, accounts=exclusive[0], phone_verifications=exclusive[1])
        if apply:
            connection.execute(text("INSERT INTO purged_orgs(org_id,counts) VALUES (:org,CAST(:counts AS jsonb))"),
                               {**key, "counts": json.dumps(counts)})
    result = {"org_id": str(org_id), "counts": counts, "files": len(names)}
    if apply:
        forget(org_id)
        remove_files(names)
        result["at"] = datetime.now(timezone.utc).isoformat()
        log.info("원 삭제 %s", json.dumps(result))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("org_id", type=uuid_argument)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    result = purge(args.org_id, args.apply)
    if result is None:
        parser.error("해당 원이 없어요.")
    print(json.dumps({"targets": 1, "counts": result["counts"], "files": result["files"],
        **({"at": result["at"]} if "at" in result else {})}))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
