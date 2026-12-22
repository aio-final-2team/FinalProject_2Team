import json
from unittest.mock import patch
from app.modules.requests import supervisor as s

assert s.RISK_REASON_MAX == 80
rows = []
for reason in ("사실 확인 필요","인계자 불명확","보호자 의견 상충","발생 시각 불명","기록 대조 필요"):
    for n in (0,2,4,6,8,10):
        sentence = ("당일 기록과 전달 내용을 함께 살펴주세요.  \n"*n +
                    reason+"  \n"+"추가로 당시 상황을 확인해 주세요. "*10)
        proposal = dict(risk_level="uncertain", risk_reason=sentence)
        row = dict(reason=reason,repeats=n,start=" ".join(sentence.split()).index(reason)+1)
        for limit in (80,160):
            with patch.object(s,"RISK_REASON_MAX",limit):
                result = s.validate_proposal("inquiry","[TEST] 확인 요청",proposal)["risk_reason"]
            row[str(limit)] = dict(length=len(result),missing=reason not in result)
        rows.append(row)
print(json.dumps(dict(missing={k:sum(r[k]["missing"] for r in rows) for k in ("80","160")},cases=rows),ensure_ascii=False,indent=2))
