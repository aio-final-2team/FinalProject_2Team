"""배포 기록(JSON) → 1초마다 답이 왔는지 그린 그림(SVG).  python3 plot.py 그림.svg"""
import json,sys
from pathlib import Path
R=Path(__file__).resolve().parent/"runs"; T=90; W,L=1200,250; X=lambda t:L+(W-L-30)*t/T
ROWS=[("API 하나","코드만 바꿀 때","one-1"),("API 둘, 하나씩","코드만 바꿀 때","two-1"),("API 둘, 하나씩","DB에 열을 더할 때","mig-roll-1"),("API 둘, 하나씩","새 판이 안 뜰 때","broken-1")]
o=[]
def text(x,y,s,size=14,fill="#191919",w=400,anchor="start"): o.append(f'<text x="{x:.1f}" y="{y}" font-size="{size}" fill="{fill}" font-weight="{w}" text-anchor="{anchor}">{s}</text>')
text(30,38,"배포하는 동안 1초마다 답이 왔는지",22,w=700)
for x,c,s in ((30,"#2f9e6e","모두 답했어요"),(170,"#d64545","실패가 있어요")): o.append(f'<rect x="{x}" y="58" width="14" height="14" rx="3" fill="{c}"/>'); text(x+20,70,s,13,"#555")
y=100
for title,sub,name in ROWS:
    d=json.load(open(R/f"{name}.json")); bad=sum(r[2]!=200 for r in d["rows"]); last=int(max(r[0] for r in d["rows"])-d["start"]); red=set(); gap=[r for r in d["rows"] if r[2]!=200]
    for s,_,code,took in d["rows"]:
        if code!=200: red|=set(range(int(s-d["start"]),int(s-d["start"]+took)+1))
    text(30,y+20,title,15,w=700); text(30,y+40,sub,13,"#555")
    for t in range(min(last,T-1)+1): o.append(f'<rect x="{X(t)+.7:.1f}" y="{y}" width="{X(1)-X(0)-1.4:.1f}" height="28" rx="2" fill="{"#d64545" if t in red else "#2f9e6e"}"/>')
    text(L,y+46,f"{len(d['rows']):,}건 중 실패 {bad}건"+(f", 약 {max(r[0]+r[3] for r in gap)-gap[0][0]:.0f}초 동안" if gap else ""),13,"#191919"); y+=80
for t in range(0,T+1,15): text(X(t),y+4,f"{t}초",12,"#555",anchor="middle")
Path(sys.argv[1]).write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {y+20}" font-family="Pretendard, Apple SD Gothic Neo, Noto Sans KR, sans-serif"><rect width="100%" height="100%" fill="#fff"/>'+"".join(o)+"</svg>")
