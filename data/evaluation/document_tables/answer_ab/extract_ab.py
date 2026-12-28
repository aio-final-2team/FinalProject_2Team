"""[TEST] 같은 파일을 옛 글 뽑기·새 글 뽑기로 꺼내 조각(chunks.json)으로 둬요.
쓰는 법(저장소 맨 위에서): git show 2c9798f55:apps/api/app/core/document_text.py > /tmp/old_document_text.py
PYTHONPATH=apps/api:. python data/evaluation/document_tables/answer_ab/extract_ab.py /tmp/old_document_text.py"""
import importlib.util
import json
import sys
from pathlib import Path

from app.core.document_text import extract_text as new
from app.modules.documents.parsing import split_chunks

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("old_document_text", sys.argv[1])
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)
FILES = {"fee": "fee.pdf", "bus": "bus.hwpx", "plan": "plan.pdf", "menu": "menu.pdf"}
out = {}
for key, name in FILES.items():
    path = HERE / "files" / name
    if not path.exists():
        continue
    for tag, extract in (("old", old.extract_text), ("new", new)):
        out[f"{key}_{tag}"] = [chunk.content for chunk in split_chunks(extract(path.name, path.read_bytes()))]
json.dump(out, open(HERE / "chunks.json", "w"), ensure_ascii=False, indent=1)
