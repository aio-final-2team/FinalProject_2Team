import os
import json
from datetime import date
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from types import SimpleNamespace as Obj
from uuid import uuid4
from app.core import signup
from app.core.config import settings
from app.core.errors import ApiError
from app.core.onboarding import virtual_directory
from app.mock import store, onboarding, invites

assert settings.business_verifier==settings.sms_provider=="mock"
rows = []
def account(number):
    a = signup.Account(uuid4(),f"0100000{number:04d}","가상")
    store.state().accounts[a.id] = a
    return a

def trial(role, valid, call, approver=None):
    t = perf_counter_ns()
    status = "accepted"
    try:
        result = call()
    except ApiError as exc:
        status, result = exc.code, None
    elapsed = (perf_counter_ns()-t)//1000
    expected = {"director":"BUSINESS_NOT_VERIFIED","teacher":"INVITE_PHONE_MISMATCH","parent":"BIRTH_DATE_MISMATCH"}
    assert status==("accepted" if valid else expected[role]), status
    rows.append(dict(role=role,valid=valid,status=status,approver=approver,elapsed_us=elapsed))
    return result

for i,row in enumerate([r for r in virtual_directory() if not r["organization_id"]][:10]):
    store._state = s = store._State()
    s.org_directory[row["id"]] = row
    director = account(1)
    data = Obj(directory_id=row["id"],business_no=row["business_no"],opened_on=date.fromisoformat(row["opened_on"]),
               representative_name="불일치")
    trial("director",False,lambda:onboarding.open_director(director,data))
    data.representative_name = row["representative_name"]
    owner = s.users[trial("director",True,lambda:onboarding.open_director(director,data))]
    room = store.Classroom(uuid4(),owner.org_id,"가상반")
    s.classrooms[room.id] = room
    child = store.Child(uuid4(),owner.org_id,room.id,"가상",[],date(2021,1,1))
    s.children[child.id] = child
    def invite(kind,phone,child_id=None):
        body = Obj(kind=kind,phone=phone,child_id=child_id,relation="mother" if child_id else None)
        body.model_dump = lambda:{k:v for k,v in vars(body).items() if k!="model_dump"}
        return Obj(code=invites.create(owner,body)[1],child_birth_date=None)
    teacher, other, parent = account(2), account(3), account(4)
    join = invite("teacher",teacher.phone)
    trial("teacher",False,lambda:invites.join(other,join))
    uid,_ = trial("teacher",True,lambda:invites.join(teacher,join))
    assert s.users[uid].role=="teacher"
    approver = owner
    if i<5:
        onboarding.assign_staff(owner,room.id,uid,True)
        approver = s.users[uid]
    join = invite("guardian",parent.phone,child.id)
    join.child_birth_date = date(2021,1,2)
    trial("parent",False,lambda:invites.join(parent,join))
    join.child_birth_date = child.birth_date
    def approve():
        _,req = invites.join(parent,join)
        assert req["status"]=="pending" and not child.guardian_ids
        answer = invites.decide(approver,req["id"],True)
        assert answer["status"]=="approved" and s.users[child.guardian_ids[0]].account_id==parent.id
    trial("parent",True,approve,approver.role)
assert len(rows)==60
summary = {role:[median(t["elapsed_us"] for t in rows if t["role"]==role and t["valid"]==v)
                 for v in (True,False)] for role in ("director","teacher","parent")}
(Path(os.environ.get("EVIDENCE_OUTPUT_DIR", Path(__file__).parent)) / "results.json").write_text(json.dumps(dict(summary=summary,rows=rows),indent=2)+"\n")
print("[TEST]",summary)
