"""[TEST] 390px 실제 화면의 정정 초안 앞뒤. API는 가짜이며 외부 요청은 차단한다."""
import json, subprocess, sys
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

root = Path('/root/tmp/yc-a46-l2b')
folder = root/'Docs/QA/assets/화면/2026-12-29_L2b'
folder.mkdir(parents=True, exist_ok=True)
base = 'http://127.0.0.1:54158'
user = dict(id='u', role='director', org_id='o', display_name='[TEST] 원장',classroom_ids=['room'],consents_complete=True)
for label, code in [('before',Path('/root/tmp/yc-l2b2-old')),('after',root)]:
    draft = ('행사 자료의 날짜와 요일이 맞지 않아 원장님 확인 후 정정해 안내드릴게요.' if label=='before' else
             "'재롱잔치' 안내를 바로잡아요. 앞서 안내한 내용: 12월 17일(목) / 맞는 내용: 12월 18일(금)")
    card = dict(id='correction',kind='reply_draft',status='pending',version=1,summary='[TEST] 행사 일정 정정',
                draft=dict(text=draft),assignee=dict(id='u',display_name='[TEST] 원장',role='director'),check_result=None,check_attempts=0)
    detail = dict(card=card,request=None,evidence=[],warnings=[],parent_choices=[],director_instruction=None,timeline=[])
    listed = dict(id='correction',kind='reply_draft',status='pending',status_label='확인 필요',version=1,request_id=None,request_type=None,
        title='[TEST] 행사 일정 정정',urgency=None,risk_level=None,risk_category=None,is_urgent=False,repeat_count=None,check=None,
        parent_choice_count=None,classroom=None,assignee=card['assignee'],due_at=None,is_delayed=False,hold_until=None)
    proc = subprocess.Popen(['node','node_modules/vite/bin/vite.js','--host','127.0.0.1','--port','54158','--strictPort'],
            cwd=code/'apps/web', stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    try:
        for line in proc.stdout:
            if 'Local' in line: break
            if 'Error' in line: raise RuntimeError(line)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True)
            page=browser.new_page(viewport=dict(width=390,height=844),locale='ko-KR',timezone_id='Asia/Seoul')
            page.add_init_script("sessionStorage.setItem('yuchion.token','[TEST]');sessionStorage.setItem('yuchion.user',JSON.stringify("+json.dumps(user)+"));")
            errors=[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            def handle(route):
                if not route.request.url.startswith(base+'/'):return route.abort()
                path=urlsplit(route.request.url).path
                if not path.startswith('/api/'):return route.continue_()
                data=dict(items=[],total=0,page=1,size=100)
                if path.endswith('/stream'):return route.abort()
                if path.endswith('/me'):data=dict(user=user,children=[])
                if path.endswith('/cards'):data.update(items=[listed],total=1,counts=dict(needs_review=1,uncertain=0,unassigned=0,on_hold=0,in_progress=0,done=0),type_counts={})
                if path.endswith('/cards/correction'):data=detail
                route.fulfill(json=data)
            page.route('**/*',handle)
            page.goto(base+'/director/inbox/correction',wait_until='networkidle',timeout=30000)
            page.get_by_text(draft, exact=True).wait_for(timeout=10000)
            assert not errors,errors
            page.evaluate('document.fonts.ready')
            page.screenshot(path=str(folder/f'correction-{label}-390.png'),animations='disabled')
            print('[TEST]',label,'390px screenshot saved; draft displayed; page errors=0')
            browser.close()
    finally:
        proc.terminate()
        proc.wait(10)
