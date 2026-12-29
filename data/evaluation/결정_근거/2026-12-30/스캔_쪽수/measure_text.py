"""[TEST] Candidate code: text PDFs use the same names/face masking path."""
import measure as p
from io import BytesIO
import json
from pathlib import Path
import pypdfium2 as pdfium
from app.core import constants, document_text
p.OUT = Path('/probe/text_raw')
p.OUT.mkdir(exist_ok=True)
p.page_read.PAGE_READ_CONCURRENCY = 12
source = Path('/code/tests/fixtures/page_images/calendar.pdf').read_bytes()
rows = []
for count in (6,8,12):
    with pdfium.PdfDocument(source) as src, pdfium.PdfDocument.new() as doc:
        for _ in range(count):
            doc.import_pages(src)
        output = BytesIO()
        doc.save(output)
    data = output.getvalue()
    gold = document_text.pdf_pages(data)
    p.save(p.OUT/'gold-variants.json', [[text] for text in gold])
    for repeat in range(1,4):
        label=f'text-{count}-workers-12-r{repeat}'
        rows += p.group(label, lambda: [p.once(label,data,gold)])
p.save(p.OUT/'results.json',rows)
print('[TEST] text PDF measurement complete',flush=True)
