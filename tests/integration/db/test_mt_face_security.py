"""[TEST] 보호자 탈퇴 뒤 등록분을 지우고 교사 갤러리를 보존해요."""
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.mock import seed
from tests.integration.db.test_mt_face_enrollment import (
    auth, client as client, enrolled, gallery, upload,
)

def account_for_parent():
    account = backend.accounts.create_account('01099005701', '[TEST] guardian', None, '[TEST] social570')
    with transaction() as conn:
        conn.execute(text('UPDATE users SET account_id=:account WHERE id=:user'), {'account': account.id, 'user': seed.PARENT})
    return account

def link_second_parent():
    with transaction() as conn:
        conn.execute(text("INSERT INTO child_guardians(org_id,child_id,user_id,relation)\n            VALUES (:org,:child,:user,'other')"), {'org': seed.ORG, 'child': seed.CHILD, 'user': seed.PARENT_OTHER})

def test_account_withdrawal_erases_departing_guardian_enrollment(client):
    account_for_parent()
    link_second_parent()
    teachers = {r.id for r in gallery()}
    assert upload(client).status_code == 202 and len(enrolled()) == 5
    response = client.delete('/api/v1/me', headers=auth())
    assert response.status_code == 204
    with transaction() as conn:
        links = conn.scalar(text('SELECT count(*) FROM child_guardians WHERE child_id=:child'), {'child': seed.CHILD})
        consents = conn.scalar(text("SELECT count(*) FROM user_consents WHERE user_id=:user AND item='child_face'"), {'user': seed.PARENT})
    print(f'[TEST] R1 withdrawal=204 links={links} departing_face_consent={consents} enrollment_remaining={len(enrolled())}')
    assert teachers <= {r.id for r in gallery()}
    assert not enrolled()
