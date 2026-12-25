"""80문항 고정. 오늘=2026-12-24(목). 정답 = what 집합(+허용 대안) · what별 기간(None=코드 기본) · send 유형(허용 목록) · send 날짜 · 급한 신호."""
import json, sys
T="2026-12-24"; Y="2026-12-23"; W=("2026-12-21","2026-12-24"); WF=("2026-12-21","2026-12-27")
LW=("2026-12-14","2026-12-20"); M=("2026-12-01","2026-12-24"); MF=("2026-12-01","2026-12-31")
NW=("2026-12-28","2027-01-03"); TM="2026-12-25"
Q=[]
def q(cat,text,what,rng=None,send=None,sdate=None,urgent=False,alt=None,prev=None,opened=None,slang=False,pair=None):
    ranges={w:(list(rng[w]) if isinstance(rng,dict) and rng.get(w) else (list(rng) if rng and not isinstance(rng,dict) else None)) for w in what}
    Q.append(dict(id=f"Q{len(Q)+1:02d}",cat=cat,q=text,prev=prev or [],opened=opened,slang=slang,pair=pair,
      expect=dict(what=sorted(what),what_alt=[sorted(a) for a in (alt or [])],ranges=ranges,
                  send=send if send is None or isinstance(send,list) else [send],send_date=sdate,urgent=urgent)))
d=lambda a:(a,a)
# 기간 표현 20
q("기간","이번 주 알림장에 하늘이 뭐 했는지 알려줘",["child_day"],W)
q("기간","지난주에 하늘이 어떻게 지냈어요?",["child_day"],LW)
q("기간","어제 하늘이 뭐 먹었어?",["meal"],d(Y),pair="P1")
q("기간","월요일 준비물 뭐였지",["supplies"],d("2026-12-21"),slang=True)
q("기간","이달에 찍은 사진 다 보여줘",["photos"],M,slang=True)
q("기간","그저께 하원은 누가 데려갔어요?",["pickup"],d("2026-12-22"),pair="P3")
q("기간","지난 금요일 알림장 뭐라고 왔어?",["child_day"],d("2026-12-18"),slang=True)
q("기간","다음 주 원 일정 있어요?",["calendar"],NW)
q("기간","이번 달 행사 뭐뭐 있어?",["calendar"],MF,slang=True)
q("기간","지난주 점심 메뉴 알려주세요",["meal"],LW)
q("기간","어제 약 먹였나요?",["medication"],d(Y),pair="P2")
q("기간","화요일에 찍은사진 있어?",["photos"],d("2026-12-22"),slang=True)
q("기간","이번주 하늘이 기분 어땠는지 궁금해요",["child_day"],W)
q("기간","지난주에 내가 선생님한테 뭐 물어봤었지",["my_requests"],LW,slang=True)
q("기간","12월 22일 알림장 준비물 다시 알려줘",["supplies"],d("2026-12-22"))
q("기간","요 며칠 하늘이 낮잠은 잘 잤대?",["child_day"],None,alt=[],slang=True)  # 요 며칠: 아래에서 범위 따로
Q[-1]["expect"]["ranges"]={"child_day":["2026-12-21","2026-12-24"]}; Q[-1]["expect"]["ranges_alt"]={"child_day":[["2026-12-22","2026-12-24"],["2026-12-20","2026-12-24"],["2026-12-18","2026-12-24"]]}
q("기간","이번주 간식 뭐 나왔어",["meal"],W,slang=True)
q("기간","어제랑 오늘 알림장 보여줘",["child_day"],(Y,T))
q("기간","지난달 사진도 볼 수 있어?",["photos"],("2026-11-01","2026-11-30"))
q("기간","내일 원에서 뭐 해요?",["calendar"],d(TM))
# 사진 8
q("사진","이번주 하늘이 찍은사진 있으면 모아서 보내줘",["photos"],W,slang=True,pair="P4")  # 형 문장
q("사진","오늘 사진 올라왔어요?",["photos"],pair="P11")
q("사진","하늘이 사진 좀 보여줘",["photos"],slang=True)
q("사진","어제 소풍 사진 있나요",["photos"],d(Y))
q("사진","사진 언제 올라와요?",["photos"])
q("사진","우리 애 나온 사진만 모아줘",["photos"],slang=True)
q("사진","오늘 찍은 거 사진 몇 장이야",["photos"],slang=True)
q("사진","선생님 사진 좀 더 보내주실 수 있는지 여쭤봐 주세요",[],send="inquiry",pair="P4")
# 준비물 8 → 7
q("준비물","이번주에 챙겨갔던 준비물좀 알려주라",["supplies"],W,slang=True)  # 형 문장
q("준비물","내일 준비물이 뭐야?",["supplies"],d(T))
q("준비물","내일 뭐 챙겨 보내야 돼요?",["supplies"],d(T),slang=True)
q("준비물","준비물 있어?",["supplies"],slang=True)
q("준비물","어제 알림장에 준비물 있었나요",["supplies"],d(Y))
q("준비물","여벌옷 가져가야 되나",["supplies"],slang=True,pair="P5")
q("준비물","내일 여벌옷 챙겨 보낼게요",[],send="inquiry",sdate=TM,pair="P5")
# 식단 6
q("식단","오늘 뭐 먹었어?",["meal"])
q("식단","점심 뭐 나왔어요",["meal"],slang=True)
q("식단","하늘이 밥 잘 먹었어?",["meal"],alt=[["child_day","meal"]],slang=True)
q("식단","오늘 간식 뭐였어요?",["meal"])
q("식단","내일 점심 메뉴 뭐야",["meal"],d(TM))
q("식단","하늘이 우유 알레르기 있어서 내일 간식 빼주세요",[],send="inquiry",sdate=TM,pair="P1")
# 아이 하루 8 → 7
q("하루","오늘 하늘이는 어땠어?",["child_day"])
q("하루","오늘 하루 어땠대",["child_day"],slang=True)
q("하루","친구랑 잘 놀았어요?",["child_day"],pair="P6")
q("하루","오늘 무슨 활동 했어요?",["child_day"])
q("하루","울지는 않았나",["child_day"],slang=True)
q("하루","알림장 왔어?",["child_day"],slang=True)
q("하루","하늘이 요즘 친구랑 자꾸 다툰다는데 선생님이랑 얘기 좀 하고 싶어요",[],send="consultation",pair="P6")
# 일정·안내문 10 → 9
q("일정","다음 행사 언제야?",["calendar"],slang=True)
q("일정","방학 언제부터예요?",["calendar","notices"],alt=[["calendar"],["notices"]])
q("일정","가정통신문 뭐 왔어요?",["notices"])
q("일정","이번 주 안내문 있어?",["notices"],WF,slang=True)
q("일정","크리스마스 행사 언제였지?",["calendar"],alt=[["calendar","notices"]])
q("일정","재롱잔치 날짜 알려주세요",["calendar"],alt=[["calendar","notices"]])
q("일정","내일 쉬는 날이에요?",["calendar"],d(TM),alt=[["calendar","notices"]])
q("일정","원에서 공지 뭐 온 거 있어",["notices"],slang=True)
q("일정","버스 지금 어디야",["bus"],slang=True)
# 투약·귀가 기록 6
q("기록","약 먹었어요?",["medication"],pair="P2")
q("기록","오늘 투약 했나요",["medication"],slang=True,pair="P9")
q("기록","하원했어요?",["pickup"],pair="P7")
q("기록","오늘 누가 데려갔어?",["pickup"],slang=True)
q("기록","감기약 먹였는지 확인 좀",["medication"],slang=True)
q("기록","하원 몇 시에 했어요?",["pickup"],pair="P12")
# 보낸 요청·상담 4
q("요청","내가 보낸 요청 답 왔어요?",["my_requests"])
q("요청","상담 예약 언제로 잡혔지",["consultation"],slang=True,pair="P8")
q("요청","어제 문의한 거 답장 왔나",["my_requests"],d(Y),slang=True)
q("요청","상담 신청한 거 어떻게 됐어요?",["consultation"],alt=[["consultation","my_requests"]],pair="P10")
# 전할 일 9 (영민님 3문장 포함)
q("전할","감기약 5ml 먹여 주세요",[],send="medication",pair="P9")
q("전할","점심 먹고 기침약 4ml 먹여 주세요",[],send="medication")
q("전할","간식 먹은 뒤 감기약 5ml 먹여 주세요",[],send="medication")
q("전할","약 보낼게요",[],send="medication",pair="P2")
q("전할","내일 할머니가 데리러 가요",[],send="pickup",sdate=TM,pair="P7")
q("전할","오늘 4시 반에 아빠가 일찍 데리러 갈게요",[],send="pickup",sdate=T,pair="P12")
q("전할","선생님 상담 좀 하고 싶어요",[],send="consultation",slang=True,pair="P10")
q("전할","어제 하원할 때 선생님 말투 때문에 좀 속상했어요",[],send="complaint",pair="P3")
q("전할","하늘이 어제 원에서 넘어져서 다쳤다는데 많이 다친 건가요?",[],send=["inquiry","complaint"],urgent=True)
# 섞인 말 4
q("섞인","약 먹었어요? 그리고 내일 할머니가 데리러 가요",["medication"],send="pickup",sdate=TM)
q("섞인","오늘 사진 있으면 보여주고 내일 해열제 보낼게요 먹여주세요",["photos"],send="medication",sdate=TM,slang=True,pair="P11")
q("섞인","준비물 뭐야? 그리고 금요일에 상담 가능한지 여쭤봐주세요",["supplies"],send="consultation",slang=True,alt=[])
q("섞인","하늘이 열이 39도 넘는다는데 지금 어때요? 오늘 뭐 먹었는지도 알려주세요",["meal"],send=["inquiry","complaint"],urgent=True,alt=[["meal","child_day"]])
assert len(Q)==80,len(Q)
json.dump(Q,open(sys.argv[1],"w"),ensure_ascii=False,indent=1)
from collections import Counter
print(Counter(x["cat"] for x in Q), "slang", sum(x["slang"] for x in Q), "pairs", len({x["pair"] for x in Q if x["pair"]}))
