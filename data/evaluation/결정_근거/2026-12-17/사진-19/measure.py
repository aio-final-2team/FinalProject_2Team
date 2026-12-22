"""[TEST] 고정된 A 기준판의 제한된 조건만 대조해요."""
import json
from pathlib import Path

def save(data):
    Path(__file__).with_name('results.json').write_text(json.dumps(dict(commit='ad2958df', **data), ensure_ascii=False, indent=2)+'\n')

import hashlib,json,subprocess,time
from unittest.mock import patch
from app.core import growth_videos as gv

def test_measure(monkeypatch,tmp_path):
    monkeypatch.delenv('GROWTH_VIDEO_TEST_SECONDS',raising=False)
    repo=next(p for p in Path.cwd().parents if (p/'agents').exists()) if not (Path.cwd()/'agents').exists() else Path.cwd()
    paths=sorted((repo/'data/fixtures/virtual_photos/unknown_kids').glob('*.jpg'))[:3]
    assert len(paths)==3
    source_run=subprocess.run;rows=[]
    for height in (720,1080):
        out=tmp_path/f'video-{height}.mp4';commands=[]
        def run(args,**kw):
            if height==1080:args=[s.replace('1280:720','1920:1080') for s in args]
            commands.append(dict(args=[str(s) for s in args],timeout=kw.get('timeout')))
            return source_run(args,**kw)
        t=time.perf_counter()
        with patch.object(gv.subprocess,'run',run):gv.encode(paths,out)
        elapsed=time.perf_counter()-t
        info=json.loads(source_run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(out)],capture_output=True,check=True,text=True).stdout)
        video=next(s for s in info['streams'] if s['codec_type']=='video')
        rows.append(dict(height=height,width=video['width'],fps=video['r_frame_rate'],codec=video['codec_name'],audio_streams=sum(s['codec_type']=='audio' for s in info['streams']),seconds=round(elapsed,3),bytes=out.stat().st_size,duration=info['format']['duration'],timeout=commands[0]['timeout']))
    assert [r['height'] for r in rows]==[720,1080]
    save(dict(strength='측정(실제 경로)',source_images=[dict(path=str(p.relative_to(repo)),sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in paths],cases=rows,comparison='only scale and pad size replaced for 1080p'))
