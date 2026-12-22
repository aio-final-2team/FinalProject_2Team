"""[TEST] 고정된 A 기준판의 제한된 조건만 대조해요."""
import json
from pathlib import Path

def save(data):
    Path(__file__).with_name('results.json').write_text(json.dumps(dict(commit='ad2958df', **data), ensure_ascii=False, indent=2)+'\n')

from io import BytesIO
from types import SimpleNamespace
import numpy as np
from PIL import Image
from agents.photos import faces

def test_measure(monkeypatch):
    monkeypatch.setenv('PHOTO_AI_BACKEND','insightface')
    class Detector:
        def get(self,image):
            y,x=np.where(image[:,:,2]>100)
            return [SimpleNamespace(bbox=np.array([x.min(),y.min(),x.max()+1,y.max()+1]),det_score=.99,normed_embedding=np.ones(512))]
    monkeypatch.setattr(faces,'_model',lambda _:Detector())
    transforms={1:lambda a:a,2:np.fliplr,3:lambda a:np.rot90(a,2),4:np.flipud,5:lambda a:a.transpose(1,0,2),6:lambda a:np.rot90(a,3),7:lambda a:np.rot90(a.transpose(1,0,2),2),8:lambda a:np.rot90(a,1)}
    rows=[]
    for i in range(10):
        array=np.zeros((60,100,3),dtype=np.uint8);array[5+i:15+i,10:30,0]=255
        for orientation in range(1,9):
            exif=Image.Exif();exif[274]=orientation;buf=BytesIO();Image.fromarray(array).save(buf,'PNG',exif=exif)
            expected=transforms[orientation](array);y,x=np.where(expected[:,:,0]>100);box=[int(x.min()),int(y.min()),int(x.max()+1),int(y.max()+1)]
            found=faces.detect(buf.getvalue());old=[10,5+i,30,15+i]
            rows.append(dict(image=i,orientation=orientation,count=len(found),box=found[0].box,expected=box,matches=found[0].box==box,without_transpose_matches=old==box))
    assert all(r['matches'] for r in rows)
    save(dict(strength='측정(가상 분포)',cases=rows,correct=sum(r['matches'] for r in rows),without_transpose_correct=sum(r['without_transpose_matches'] for r in rows),detector='red rectangle; no face model'))
