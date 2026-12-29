"""[TEST] Synthetic raster PDF, production page_read, no database writes."""
import contextvars
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from difflib import SequenceMatcher
from hashlib import sha256
from io import BytesIO
import gc
import json
import os
from pathlib import Path
import resource
import sys
import threading
import time
import unicodedata

sys.path[:0] = ['/code', '/code/apps/api']
os.chdir('/code')
os.environ['LANGSMITH_TRACING'] = 'false'
from PIL import Image, ImageDraw, ImageFont
import pdfplumber
import pypdfium2 as pdfium
import httpx
from agents import llm, page_read
from agents.photos import jev
from app.core import ai_runs, config, constants, page_images
from app.core.schedule import KST

OUT = Path(os.getenv('SCAN12_OUTPUT_DIR', '/probe/raw_dense'))
OUT.mkdir(exist_ok=True)
DEADLINE = datetime(2026, 12, 30, 1, 50, tzinfo=KST)
RUN = contextvars.ContextVar('scan12_run', default=None)
LOCK = threading.Lock()
EVENTS = []
config.settings = replace(config.settings, event_page_images=True)
# Only the benchmark opens the candidate limit. Production remains six until measured.
constants.MAX_DOCUMENT_IMAGE_PAGES = page_images.MAX_DOCUMENT_IMAGE_PAGES = page_read.MAX_DOCUMENT_IMAGE_PAGES = 12


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n')


def event(kind, start, **data):
    with LOCK:
        EVENTS.append(dict(tag='[TEST]', run=RUN.get(), kind=kind, start=start,
                           end=time.monotonic(), **data))


def check_room():
    values = dict(line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines())
    return int(values['MemAvailable'].split()[0])*1024


def current_memory():
    stat = Path('/proc/self/status').read_text().splitlines()
    rss = int(next(x for x in stat if x.startswith('VmRSS:')).split()[1])*1024
    path = Path('/sys/fs/cgroup/memory.current')
    return rss, int(path.read_text()) if path.exists() else None


def assert_time():
    if datetime.now(KST) >= DEADLINE:
        raise RuntimeError('[TEST] AI deadline reached')


original_write = page_read._write
original_repair = page_read._repair
original_images = page_read.page_images.pages
original_probabilities = jev.probabilities
original_post = httpx.AsyncClient.post


def write(*args, **kwargs):
    assert_time()
    start = time.monotonic()
    try:
        return original_write(*args, **kwargs)
    finally:
        event('line_ai' if args[0] == 'page_line.md' else 'read_ai', start)


def repair(*args, **kwargs):
    start = time.monotonic()
    try:
        return original_repair(*args, **kwargs)
    finally:
        event('repair', start, page=args[0])


def images(*args, **kwargs):
    start = time.monotonic()
    try:
        return original_images(*args, **kwargs)
    finally:
        event('images', start)


def probabilities(*args, **kwargs):
    assert_time()
    start = time.monotonic()
    try:
        return original_probabilities(*args, **kwargs)
    finally:
        event('verify', start)


async def post(self, url, **kwargs):
    start = time.monotonic()
    try:
        response = await original_post(self, url, **kwargs)
        event('http', start, provider='typesafe', status=response.status_code)
        return response
    except Exception as exc:
        event('http', start, provider='typesafe', error=type(exc).__name__)
        raise


def record(**kwargs):
    event('model', time.monotonic(), **kwargs)


page_read._write = write
page_read._repair = repair
page_read.page_images.pages = images
jev.probabilities = probabilities
httpx.AsyncClient.post = post
ai_runs.record = record


def corpus():
    font = ImageFont.truetype(os.getenv('SCAN12_FONT', '/probe/font.ttc'), 34, index=1)
    all_pages, gold, variants = [], [], []
    for n in range(1, 13):
        image = Image.new('RGB', (1654, 2339), 'white')
        draw = ImageDraw.Draw(image)
        title = f'[TEST] 가상 원 안내 {n:02d}쪽'
        lines = [title, f'문서 번호: SCAN-{n:02d}',
                 f'2027년 1월 {n+3}일 안내', '해바라기반과 달님반 보호자께 알려요.',
                 '오전 9시 30분까지 교실로 와 주세요.',
                 f'준비물: 물통, 수건, 색연필 {n+2}개',
                 '문의는 알림장으로 남겨 주세요.',
                 '이번 안내는 가상으로 만든 자료이며 실제 유치원의 일정과 관계없어요.',
                 '현관에서 출석을 확인한 뒤 담임 선생님과 함께 교실로 이동해요.',
                 '점심 식사는 교실에서 하고 식사 뒤에는 개인 물통을 사용해요.',
                 '비가 오면 바깥 활동을 하지 않고 실내에서 그림놀이를 진행해요.',
                 '등원 시간이 늦어지는 경우에는 미리 알림장에 남겨 주세요.',
                 '귀가 때에는 보호자가 직접 현관에서 아이를 데리고 가 주세요.',
                 f'체험 준비 비용은 {n*1000+2500:,}원이고 제출 기한은 1월 {n+2}일이에요.',
                 '알레르기가 있는 음식은 식단을 확인한 뒤 담임에게 알려 주세요.',
                 '준비한 수건과 물통에는 이름을 적어서 보내 주세요.',
                 '일정이 바뀌면 새 안내문을 올려서 다시 알려 드려요.']
        for i, line in enumerate(lines):
            draw.text((110, 130+i*65), line, font=font, fill='black')
        if n % 3 == 0:
            lines += ['활동 시각 장소', '그림놀이 10:00 미술실', '책읽기 11:20 도서실', '귀가 15:30 현관']
            xs = [110, 610, 1030, 1530]
            ys = [1450+i*100 for i in range(5)]
            for x in xs:
                draw.line((x, ys[0], x, ys[-1]), fill='black', width=3)
            for y in ys:
                draw.line((xs[0], y, xs[-1], y), fill='black', width=3)
            for row, line in enumerate(lines[-4:]):
                for col, cell in enumerate(line.split()):
                    draw.text((xs[col]+24, ys[row]+25), cell, font=font, fill='black')
        all_pages.append(image)
        gold.append('\n'.join(lines))
        choices = ['\n'.join(lines)]
        if n % 3 == 0:
            header, *rows = [line.split() for line in lines[-4:]]
            choices.append('\n'.join(lines[:-4] + [', '.join(f'{label}: {cell}' for label,cell in zip(header,row)) for row in rows]))
        variants.append(choices)
    values = {}
    for count in (6, 8, 12):
        with pdfium.PdfDocument.new() as doc:
            for image in all_pages[:count]:
                page = doc.new_page(595.44, 842.04)
                obj = pdfium.PdfImage.new(doc)
                bitmap = pdfium.PdfBitmap.from_pil(image)
                obj.set_bitmap(bitmap)
                obj.set_matrix(pdfium.PdfMatrix(595.44, 0, 0, 842.04, 0, 0))
                page.insert_obj(obj)
                page.gen_content()
                page.close()
            output = BytesIO()
            doc.save(output)
        data = output.getvalue()
        with pdfplumber.open(BytesIO(data)) as pdf:
            assert len(pdf.pages) == count and all(not p.chars for p in pdf.pages)
        (OUT/f'[TEST]-scan-{count}.pdf').write_bytes(data)
        values[count] = data
    save(OUT/'gold.json', gold)
    save(OUT/'gold-variants.json', variants)
    return values, gold


def normalized(value):
    # Compare literal characters after layout punctuation; allow the generator's two table layouts.
    return ''.join(c for c in unicodedata.normalize('NFC', value or '') if not c.isspace() and not unicodedata.category(c).startswith('P') and c not in '|`')


def distance(a, b):
    previous = list(range(len(b)+1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            row.append(min(row[-1]+1, previous[j]+1, previous[j-1]+(x != y)))
        previous = row
    return previous[-1]


def union_seconds(events, kind):
    spans = sorted((e['start'], e['end']) for e in events if e['kind'] == kind)
    total, end = 0, 0
    for left, right in spans:
        total += max(0, right-max(left, end))
        end = max(end, right)
    return round(total, 3)


def once(label, data, gold):
    token = RUN.set(label)
    started = time.monotonic()
    result = page_images.finish(page_read.read('[TEST]-scan.pdf', data, ['김하늘', '하늘']))
    elapsed = time.monotonic()-started
    text_by_page = {}
    for n, raw in result['raw'].items():
        if raw:
            entry = raw[-1]
            value = entry['answer'].get('text', '')
            split = value.splitlines(keepends=True)
            for i, fixed in entry.get('lines', {}).items():
                if fixed['passed']:
                    split[int(i)] = fixed['after']+split[int(i)][len(fixed['before']):]
            text_by_page[n] = ''.join(split)
    checks = []
    for n, expected in enumerate(gold, 1):
        a, b = normalized(expected), normalized(text_by_page.get(n, ''))
        alternatives = [normalized(x) for x in json.loads((OUT/'gold-variants.json').read_text())[n-1]]
        scored = min((distance(x,b), x) for x in alternatives)
        checks.append(dict(page=n, expected_chars=len(a), actual_chars=len(b), edits=scored[0], literal_edits=distance(a,b),
                           exact=scored[0] == 0, text=text_by_page.get(n)))
    own = [e for e in EVENTS if e['run'] == label]
    result.pop('images')
    row = dict(tag='[TEST]', label=label, pages=len(gold), concurrency=page_read.PAGE_READ_CONCURRENCY,
               elapsed=round(elapsed,3), image_seconds=union_seconds(own, 'images'),
               read_ai_seconds=union_seconds(own,'read_ai'), verify_seconds=union_seconds(own,'verify'),
               repair_seconds=union_seconds(own,'repair'), line_ai_seconds=union_seconds(own,'line_ai'),
               complete=len(text_by_page) == len(gold) and not result['unread'] and not any(m['kind']=='timeout' for m in result['marks']),
               edits=sum(c['edits'] for c in checks), chars=sum(c['expected_chars'] for c in checks),
               checks=checks, result=result, events=own)
    save(OUT/(label+'.json'), row)
    RUN.reset(token)
    print('[TEST] '+json.dumps({k:row[k] for k in ('label','elapsed','image_seconds','read_ai_seconds','repair_seconds','complete','edits','chars')}, ensure_ascii=False), flush=True)
    return row


def memory_watch(stop, samples):
    while not stop.is_set():
        available = check_room()
        samples.append(dict(at=time.monotonic(), rss=current_memory()[0], cgroup=current_memory()[1], available=available))
        if available < 4*1024**3:
            save(OUT/'resource-stop.json', dict(tag='[TEST]', reason='host MemAvailable below 4GiB', available=available))
            os._exit(79)
        stop.wait(.1)


def group(labels, function):
    gc.collect()
    samples, stop = [], threading.Event()
    monitor = threading.Thread(target=memory_watch, args=(stop,samples), daemon=True)
    monitor.start()
    try:
        rows = function()
    finally:
        stop.set()
        monitor.join()
        save(OUT/(labels+'-memory.json'), samples)
    for row in rows:
        row.update(rss_before=samples[0]['rss'], rss_peak=max(s['rss'] for s in samples),
                   cgroup_peak=max(s['cgroup'] or 0 for s in samples), host_available_min=min(s['available'] for s in samples))
        save(OUT/(row['label']+'.json'), row)
    return rows


def privacy():
    fixture = Path(os.getenv('SCAN12_FIXTURE', '/code/tests/fixtures/page_images/calendar.pdf')).read_bytes()
    docs = {}
    for count in (6,8,12):
        with pdfium.PdfDocument(fixture) as source, pdfium.PdfDocument.new() as doc:
            for _ in range(count):
                doc.import_pages(source)
            output = BytesIO()
            doc.save(output)
        started = time.monotonic()
        skips, partial = [], []
        values = page_images.masked_pages(output.getvalue(), ['김하늘','하늘'], skipped=skips, partial=partial)
        docs[count] = dict(pages=len(values), seconds=round(time.monotonic()-started,3),
                           hashes=[sha256(v).hexdigest() for v in values], skipped=skips, partial=partial)
    save(OUT/'text-pdf-privacy.json', docs)
    assert docs[12]['pages'] == 12 and docs[6]['hashes'] == docs[12]['hashes'][:6]
    assert len(set(docs[12]['hashes'])) == 1
    print('[TEST] text PDF 6/8/12 masked-image hashes identical',flush=True)


if __name__ == '__main__':
    values, gold = corpus()
    if '--smoke' in sys.argv:
        page_read.page_images.pages = original_images
        for n in (6,8,12):
            t=time.monotonic()
            pictures=page_images.pages('[TEST].pdf', values[n], [])
            print(f'[TEST] render {n} pages={len(pictures)} seconds={time.monotonic()-t:.3f} bytes={len(values[n])}',flush=True)
        privacy()
        raise SystemExit(0)
    privacy()
    rows = []
    for repeat in range(1,4):
        for count in (6,8,12):
            for concurrency in ((6,12) if repeat%2 else (12,6)):
                assert_time()
                page_read.PAGE_READ_CONCURRENCY = concurrency
                label=f'scan-{count}-workers-{concurrency}-r{repeat}'
                rows += group(label, lambda: [once(label, values[count], gold[:count])])
    # Two upload paths in one API process; each retains its own 45-second budget.
    page_read.PAGE_READ_CONCURRENCY = 12
    def together():
        barrier=threading.Barrier(2)
        def call(i):
            barrier.wait()
            return once(f'pair-12-{i}', values[12], gold)
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(call,(1,2)))
    rows += group('pair-12',together)
    save(OUT/'results.json',rows)
    print('[TEST] SCAN12 measurement complete',flush=True)
