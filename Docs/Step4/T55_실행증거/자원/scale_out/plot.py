"""한 바퀴 기록(JSON) → 시간 그래프(SVG).  python3 plot.py 기록.json 그림.svg"""
import json,sys
from datetime import datetime,timedelta,timezone
d=json.load(open(sys.argv[1])); a=d["a"]; sk=d["skew"]; W,L,R=1200,70,30
KST=timezone(timedelta(hours=9)); BLUE,ORANGE,INK,SUB,GRID="#257de0","#f47230","#191919","#666666","#e6e6e6"
def cpu(rows):
    r=sorted(rows,key=lambda x:x["t"]); out=[]; i=0
    for j in range(1,len(r)):
        while r[j]["t"]-r[i+1]["t"]>=10 and i+1<j: i+=1
        if r[j]["t"]-r[j-1]["t"]>8: i=j; out.append(None); continue
        t=r[j]["cpu"][0]-r[i]["cpu"][0]
        if t>0: out.append((r[j]["t"]-sk-a,100*(1-(r[j]["cpu"][1]-r[i]["cpu"][1])/t)))
        elif t<0: i=j; out.append(None)
    return out
def when(word):
    for l in d["journal"]:
        if word in l and "→" in l and "stopped → stopped" not in l:
            t=datetime.strptime(l.split()[0],"%Y-%m-%dT%H:%M:%S.%f").replace(tzinfo=KST).timestamp()-sk-a
            if t>0: return t
on,off=when(" start ") or when("start i-"),when("stop i-")
up=[h["t"]-sk-a for h in d["health"] if h["health"] and h["t"]-sk-a>(on or 0)]; up=up[0] if up else None
down=[h["t"]-sk-a for h in d["health"] if not h["health"] and up and h["t"]-sk-a>up]; down=down[-1] if down else None
busy=d["busy_end"]-a; end=max(x["t"] for x in d["s1"])-sk-a; T=max(end,1); X=lambda t:L+(W-L-R)*max(0,min(t,T))/T
o=[]; add=o.append
def text(x,y,s,size=14,fill=INK,anchor="start",w=400): add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" font-weight="{w}" stroke="#fff" stroke-width="4" paint-order="stroke">{s}</text>')
def line(pts,c):
    seg=[]
    for p in pts+[None]:
        if p: seg.append(p)
        elif seg:
            add('<path fill="none" stroke="%s" stroke-width="2" stroke-linejoin="round" d="M%s"/>'%(c,"L".join(f"{x:.1f} {y:.1f}" for x,y in seg))); seg=[]
H=640; A0,A1,B0,B1=150,330,400,520; Y=lambda v:A1-(A1-A0)*v/100
vs=len(o); text(L,34,"바빠지면 서버가 한 대 늘고, 한가해지면 다시 줄어요",22,w=700)
bad=sum(r[2]!=200 for r in d["rows"])+sum(c!=202 for _,c in d["sent"]); n=len(d["rows"])+len(d["sent"])
m=lambda s:f"{int(s//60)}분 {int(s%60)}초" if s>=60 else f"{s:.0f}초"
if up and on: text(L,60,f"켜기로 한 뒤 {m(up-on)} 만에 나눠 받기 시작했어요. 요청 {n:,}건 중 실패 {bad}건",15,SUB)
text(L,A0-22,"CPU 사용률 (%)",14,w=700); add(f'<rect x="{L+130}" y="{A0-33}" width="14" height="4" y2="0" fill="{BLUE}"/>'.replace(' y2="0"',"")); text(L+150,A0-24,"기본 서버",13); add(f'<rect x="{L+230}" y="{A0-33}" width="14" height="4" fill="{ORANGE}"/>'); text(L+250,A0-24,"추가 서버",13)
for v in (0,50,100): add(f'<line x1="{L}" x2="{W-R}" y1="{Y(v)}" y2="{Y(v)}" stroke="{GRID}"/>'); text(L-10,Y(v)+5,str(v),12,SUB,"end")
for v,s in ((70,"켜는 기준 70"),(30,"끄는 기준 30")): add(f'<line x1="{L}" x2="{W-R}" y1="{Y(v)}" y2="{Y(v)}" stroke="{SUB}" stroke-dasharray="4 4" stroke-width="1"/>'); text(W-R,Y(v)-5,s,12,SUB,"end")
for rows,c in ((d["s1"],BLUE),(d["s2"],ORANGE)): line([p and (X(p[0]),Y(min(p[1],100))) for p in cpu(rows)],c)
b={}
for s,ms,code in d["rows"]:
    if code==200 and s>=a: b.setdefault(int((s-a)//10),[]).append(ms)
p95=[((k+.5)*10,sorted(v)[len(v)//2]) for k,v in sorted(b.items()) if (k+.5)*10<T]; top=-(-max(v for _,v in p95)//200)*200; Z=lambda v:B1-(B1-B0)*v/top
text(L,B0-18,"화면 여는 시간 (ms, 중간값)",14,w=700)
for v in (0,top/2,top): add(f'<line x1="{L}" x2="{W-R}" y1="{Z(v)}" y2="{Z(v)}" stroke="{GRID}"/>'); text(L-10,Z(v)+5,f"{v:.0f}",12,SUB,"end")
line([(X(t),Z(v)) for t,v in p95],INK)
def mark(t,s,row,anchor="start"):
    if t is None: return
    o.insert(vs,f'<line x1="{X(t):.1f}" x2="{X(t):.1f}" y1="{78+row*18}" y2="{B1}" stroke="{INK}" stroke-width="1" opacity=".45"/>'); text(X(t)+(5 if anchor=="start" else -5),88+row*18,s,13,anchor=anchor)
mark(on,f"{m(on)}에 켜기" if on else "",1); mark(up,f"{m(up)}부터 나눠 받기" if up else "",0); mark(busy,f"{m(busy)}에 부하 끝",0); mark(off,f"{m(off)}에 끄기" if off else "",0,"end")
if up: add(f'<rect x="{X(up):.1f}" y="548" width="{X(down or T)-X(up):.1f}" height="16" rx="4" fill="{ORANGE}"/>'); add(f'<rect x="{X(on):.1f}" y="548" width="{X(up)-X(on)-2:.1f}" height="16" rx="4" fill="{ORANGE}" opacity=".35"/>')
add(f'<rect x="{L}" y="570" width="{W-L-R}" height="16" rx="4" fill="{BLUE}"/>'); text(L-8,561,"추가",12,SUB,"end"); text(L-8,583,"기본",12,SUB,"end")
for k in range(0,int(T//60)+1,2): text(X(k*60),610,f"{k}분",12,SUB,"middle")
open(sys.argv[2],"w").write(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="Pretendard,NanumSquareRound,Noto Sans KR,sans-serif"><rect width="{W}" height="{H}" fill="#fff"/>'+"".join(o)+"</svg>")
print(dict(on=on,up=up,busy=busy,off=off,down=down,end=T,requests=n,bad=bad))
