"""[TEST] 보존 원문과 출처 목록의 해시를 대조해요."""
from pathlib import Path
import hashlib,json
base=Path(__file__).resolve().parent
sources=json.loads((base/'source_manifest.json').read_text())
for source in sources:
    data=(base/source['local']).read_bytes()
    assert hashlib.sha256(data).hexdigest()==source['sha256'],source['source']
print('[TEST] source_hashes_match',len(sources))
