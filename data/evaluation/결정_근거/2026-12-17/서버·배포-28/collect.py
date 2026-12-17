"""[TEST] 기준 판의 설정과 공개 문서 응답의 지문을 남겨요. 실행·배포하지 않아요."""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import urllib.request

parser=argparse.ArgumentParser()
parser.add_argument('--repo',required=True)
parser.add_argument('--out',required=True)
parser.add_argument('--row',type=int,choices=[19,20,25,26,28,29])
args=parser.parse_args()
repo=Path(args.repo)
out=Path(args.out)
PIN='ad2958dfe0059d6ebeb67435fb1b72a22d733840'

def source(path, needles):
    raw=subprocess.check_output(['git','-C',str(repo),'show',f'{PIN}:{path}'])
    lines=raw.decode().splitlines()
    return dict(path=path,sha256=hashlib.sha256(raw).hexdigest(),
                hits=[dict(line=i,text=line) for i,line in enumerate(lines,1) if any(n in line for n in needles)])

cache={}
def web(url,terms):
    if url not in cache:
        request=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0 EvidenceReader/1.0'})
        with urllib.request.urlopen(request,timeout=30) as response:
            raw=response.read()
            cache[url]=dict(url=url,status=response.status,checked_at=datetime.now(timezone.utc).isoformat(),
                            bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),body=raw.decode())
    doc=cache[url]
    checks={term:term.lower() in doc['body'].lower() for term in terms}
    assert all(checks.values()),(url,checks)
    return {**{k:v for k,v in doc.items() if k!='body'},'terms_found':checks}

results={
19:dict(sources=[source('Docs/Step5/T66_배포_아키텍처.md',['새 DB','빈 DB','복구용 Redis','행 수','API_IMAGE'])],
        public=[web('https://docs.docker.com/compose/how-tos/project-name/',['isolate','COMPOSE_PROJECT_NAME']),
                web('https://www.postgresql.org/docs/16/backup-dump.html',['Restoring the Dump','empty database'])],
        restore_drill_run=False,scope='자료로 환경 분리 이유를 대조해요. 세 백업의 복원·중복 수는 재지 않았어요.'),
20:dict(sources=[source('Docs/Step5/T66_배포_아키텍처.md',['2,000','1,600','74.28','임의 가정','인스턴스 이름','2, 출력'])],
        arithmetic=dict(min_calls=40*2*20,input_tokens=1600*1875,output_tokens=1600*500,
                        server=str(Decimal('.06')*730),disk=str(Decimal('.10')*30),
                        backup=str(Decimal('.03')*Decimal('2.8')),
                        model=str(Decimal(3)*2+Decimal('.8')*8),
                        total=str(Decimal('.06')*730+Decimal('.10')*30+Decimal('.03')*Decimal('2.8')+Decimal(3)*2+Decimal('.8')*8+15)),
        load_test_run=False,invoice_available=False,
        scope='사양·선택 모델·평균 토큰이 가정이에요. 산술 확인으로 부하와 예산을 검증하지 않아요.'),
25:dict(sources=[source('compose.yaml',['hf_cache:','hf_cache:/' ])],
        public=[web('https://huggingface.co/docs/huggingface_hub/guides/manage-cache',['cache','unchanged','shared'])],
        download_run=False,scope='공유 캐시의 동작 원리를 확인해요. 실제 전송량과 첫 검색 지연은 재지 않았어요.'),
26:dict(sources=[source('apps/web/capacitor.config.ts',['appId:','webDir:','androidScheme:','allowMixedContent:']),
                 source('apps/web/android/variables.gradle',['minSdkVersion','compileSdkVersion','targetSdkVersion']),
                 source('apps/web/android/app/src/main/AndroidManifest.xml',['allowBackup'])],
        public=[web('https://capacitorjs.com/docs/v8/config',['androidScheme','allowMixedContent','https']),
                web('https://developer.android.com/guide/topics/manifest/application-element',['allowBackup','device-to-device'])],
        available_tools={n:shutil.which(n) is not None for n in ['adb','sdkmanager','emulator']},
        device_test_run=False,scope='설정의 의미와 공개된 준비 결정을 확인해요. 실제 서명 빌드·설치 성공은 확인하지 않았어요.'),
28:dict(sources=[source('apps/api/app/worker.py',['worker_prefetch_multiplier','broker_connection_retry_on_startup','socket_connect_timeout']),
                 source('compose.yaml',['--pool=threads','--concurrency='])],
        public=[web('https://docs.celeryq.dev/en/v5.6.0/userguide/configuration.html',
                    ['worker_prefetch_multiplier','task_acks_late','task_reject_on_worker_lost','message loops'])],
        worker_killed=False,scope='공식 기본값과 재전달 의미를 대조해요. 실제 작업자 중단 유실·중복률은 재지 않았어요.'),
29:dict(sources=[source('apps/api/app/worker.py',['"schedule":','"options":'])],
        public=[web('https://docs.celeryq.dev/en/v5.6.0/userguide/calling.html',['Expiration','REVOKED']),
                web('https://docs.celeryq.dev/en/v5.6.0/userguide/periodic-tasks.html',['overlap','locking'])],
        queue_backlog_run=False,scope='만료와 실행 중 겹침의 범위를 대조해요. 290·55초가 최적인지 확인하지 않았어요.'),
}
assert results[20]['arithmetic']['total']=='74.284'
for n,data in results.items():
    if args.row is not None and n != args.row:
        continue
    directory=out/f'서버·배포-{n}'
    directory.mkdir(parents=True,exist_ok=True)
    (directory/'results.json').write_text(json.dumps(dict(commit=PIN,**data),ensure_ascii=False,indent=2)+'\n')
    print(f'[TEST] 서버·배포-{n}: 출처·설정 기록 저장')
