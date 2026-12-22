"""제품 고정 판·공개 자료·날짜가 있는 결정 기록을 모아요."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.request

COMMIT='ad2958dfe0059d6ebeb67435fb1b72a22d733840'
OUT=Path(os.environ['EVIDENCE_OUT'])
REFS={
 4:[('apps/web/src/app/Providers.tsx',12,14),('apps/web/src/api/classPhotos.ts',10,25),('apps/web/src/features/parent/ParentHome.tsx',160,170)],
 5:[('apps/web/src/api/feed.ts',27,57),('apps/web/src/api/client.ts',143,153)],
 6:[('apps/api/app/api/routes/onboarding.py',23,28),('apps/api/app/modules/accounts/onboarding.py',15,23)],
 7:[('apps/api/app/modules/cards/card_views.py',302,332)],
 10:[('apps/api/app/core/missed.py',14,35),('apps/api/app/modules/feed/missed.py',13,54)],
 11:[('Docs/Step5/이용약관_초안.md',1,4),('Docs/Step5/이용약관_초안.md',16,21),('apps/web/src/components/AiNote.tsx',5,20),('apps/web/src/components/AiNote.tsx',54,75),('apps/web/src/domain/consent.ts',7,16)],
 12:[('apps/web/src/features/parent/ParentFeaturePages.tsx',31,42),('apps/web/src/features/parent/ParentFeaturePages.tsx',98,102),('Docs/Feedback/sungju/학부모_홈_상담_통학버스_연결.md',3,20)],
 13:[('apps/web/src/features/records/store.ts',37,40),('apps/web/src/features/records/store.ts',66,72),('apps/web/src/features/records/RecordSheet.tsx',105,114),('apps/api/app/api/schemas/daily_records.py',14,17)],
 15:[('apps/web/src/features/inbox/CardDetail.tsx',190,201)],
 16:[('apps/api/app/api/routes/agent_reviews.py',12,32),('apps/api/app/modules/orchestration/review_actions.py',158,181)]}

def git(*args):
    return subprocess.check_output(['git',*args],text=True)

def record(rev,filename,start,end):
    raw=git('show',f'{rev}:{filename}')
    return dict(commit=rev,path=filename,start=start,end=end,
                lines=raw.splitlines()[start-1:end],sha256=hashlib.sha256(raw.encode()).hexdigest())

for n in map(int,sys.argv[1:]):
    dest=OUT/f'화면-{n}'
    data=dict(commit=COMMIT,checked_date='2026-12-17',excerpts=[record(COMMIT,*r) for r in REFS[n]])
    if n in (4,5):
        sources=[]
        for name in ('guides/important-defaults','reference/useQuery'):
            url=f'https://raw.githubusercontent.com/TanStack/query/v5.76.1/docs/framework/react/{name}.md'
            with urllib.request.urlopen(url,timeout=30) as response:
                raw=response.read()
            filename=name.rsplit('/',1)[1]+'.md'
            (dest/filename).write_bytes(raw)
            sources.append(dict(url=url,checked_date='2026-12-17',snapshot=filename,sha256=hashlib.sha256(raw).hexdigest()))
        data['sources']=sources
        data['version']='5.76.1'
    if n==11:
        data['decisions']=[json.loads(git('show','-s','--format={"commit":"%H","author":"%an","date":"%aI","subject":"%s"}',rev))
                           for rev in ('6e4bec3b','6a6aa706','2de8266b')]
    if n==15:
        data['pr']=json.loads(subprocess.check_output(['gh','pr','view','513','-R','aio-final-2team/FinalProject_2Team',
            '--json','url,state,createdAt,updatedAt,headRefOid,title,body'],text=True))
        data['proposal_commit']='5a8b6020ad1e6a99f0cbe690eef1fa3d3ebee8bb'
        data['proposal_excerpts']=[record(data['proposal_commit'],*r) for r in [
            ('Docs/Feedback/sungju/FB-033-3.md',1,7),('apps/web/src/features/inbox/CardDetail.tsx',194,205),
            ('apps/web/src/app/router.tsx',51,69),('apps/web/src/features/notes/NoteDetail.tsx',54,64)]]
        data['decision']=json.loads(git('show','-s','--format={"commit":"%H","author":"%an","date":"%aI"}',data['proposal_commit']))
    (dest/'sources.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    if n in (4,5,11,15):
        (dest/'results.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    print(f'[TEST] 화면-{n} 출처 수집 완료')
