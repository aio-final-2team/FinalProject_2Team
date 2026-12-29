"""가린 그림과 의심 줄을 교직원이 대조해요. 읽기 모델은 다시 부르지 않아요."""
from io import BytesIO
import json
import os
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZipFile
from PIL import Image
from sqlalchemy import text
from app.core import media
from app.core.db import transaction
from app.core.errors import ApiError
from agents.guardrails.injection import suspicious_chunk
from app.modules.requests.events import record
from app.modules.orchestration import store
from . import audience, embedding
from .parsing import _clean


def _allowed(user, doc):
    if user.role not in ("teacher", "director"):
        raise ApiError(403, "FORBIDDEN_ROLE")
    row = audience._allowed(user, doc)
    if row["status"] != "active":
        raise ApiError(409, "INVALID_TRANSITION")
    return row


def _archive(doc, *, metadata_only=False):
    path = media.path(f"_document_pages/{doc}.zip")
    try:
        with ZipFile(path) as z:
            data = json.loads(z.read("read.json"))
            entries = {} if metadata_only else {name: z.read(name) for name in z.namelist()}
        return path, entries, data
    except (OSError, ValueError, KeyError, BadZipFile):
        raise ApiError(404, "NOT_FOUND") from None


def _line(data, line):
    if not 0 <= line < len(data.get("doubt", [])):
        raise ApiError(404, "NOT_FOUND")
    item = data["doubt"][line]
    if item.get("resolved"):
        raise ApiError(409, "INVALID_TRANSITION")
    return item


def view(user, row, *, hidden=()):
    if user.role == "parent" or row["status"] != "active" or row["ingest_status"] != "succeeded":
        return None
    try:
        _allowed(user, row["id"])
        _, _, data = _archive(row["id"], metadata_only=True)
    except ApiError as error:
        if error.status in (403, 404):
            return None
        raise
    notes = []
    messages = {"unverified": "그림과 맞춰 보지 못했어요. 원문을 봐 주세요.", "text_only": "글자만 읽었어요. 원문을 봐 주세요.",
                "timeout": "시간 안에 모두 옮기지 못했어요. 원문을 봐 주세요.",
                "differs": "빠지거나 다르게 옮긴 곳이 있을 수 있어요. 원문과 한번 견줘 봐 주세요."}
    for mark in data.get("marks", []):
        if mark["kind"] in messages and mark["page"] not in hidden:
            note = (f"{mark['page']}쪽은 " if mark["page"] else "이 자료는 ") + messages[mark["kind"]]
            if note not in notes:
                notes.append(note)
    return dict(lines=[dict(id=str(n), page=r["page"], text=r["text"], has_box=bool(r.get("box")))
                       for n, r in enumerate(data.get("doubt", [])) if not r.get("resolved")], notes=notes) if data else None


def image(user, doc, line):
    _allowed(user, doc)
    path, _, data = _archive(doc, metadata_only=True)
    item = _line(data, line)
    try:
        with ZipFile(path) as archive:
            jpeg = archive.read(f"{item['page']}.jpg")
        with Image.open(BytesIO(jpeg)) as source:
            box = item.get("box")
            if box:
                source = source.crop((0, max(0, int((box["top"]-.03)*source.height)), source.width,
                                      min(source.height, int((box["bottom"]+.03)*source.height)+1)))
            output = BytesIO()
            source.save(output, "JPEG", quality=95, subsampling=0)
        return output.getvalue()
    except (KeyError, ValueError, OSError):
        raise ApiError(404, "NOT_FOUND") from None


def _positions(data, chunks):
    locations = [(c["id"], n, line) for c in chunks for n, line in enumerate(c["content"].splitlines())]
    order = sorted(range(len(data["doubt"])), key=lambda i: (data["doubt"][i]["page"], i))
    # 같은 쪽의 같은 글은 있는 box의 위→아래 순서로만 순번을 정해요.
    groups = {}
    for i in order:
        item = data["doubt"][i]
        groups.setdefault((item["page"], _clean([item["text"]])), []).append(i)
    for group in groups.values():
        if all(data["doubt"][i].get("box") for i in group):
            sorted_group = iter(sorted(group, key=lambda i: data["doubt"][i]["box"]["top"]))
            order = [next(sorted_group) if i in group else i for i in order]
    candidates = {}
    for i in order:
        item = data["doubt"][i]
        saved = item.get("target")
        candidates[i] = [n for n, (chunk, line, content) in enumerate(locations)
                         if ([chunk, line] == saved if saved is not None else _clean([content]) == _clean([item["text"]]))]
    order = [i for i in order if candidates[i]]
    earliest, latest, before, after = {}, {}, -1, len(locations)
    for i in order:
        before = next((n for n in candidates[i] if n > before), len(locations))
        earliest[i] = before
    for i in reversed(order):
        after = next((n for n in reversed(candidates[i]) if n < after), -1)
        latest[i] = after
    for i in order:
        if earliest[i] == latest[i] and 0 <= earliest[i] < len(locations):
            chunk, line, _ = locations[earliest[i]]
            data["doubt"][i]["target"] = [chunk, line]
    return locations


def _replace(conn, org, doc, data, item, value):
    chunks = conn.execute(text("SELECT id,location,content FROM document_chunks WHERE org_id=:org AND document_id=:doc ORDER BY chunk_index"), dict(org=org, doc=doc)).mappings().all()
    _positions(data, chunks)
    target = item.get("target")
    if target is None:
        raise ApiError(409, "INVALID_TRANSITION", "같은 글이 여러 곳에 있어 어느 줄인지 정하지 못했어요. 자료를 고쳐서 다시 올려 주세요.")
    chunk = next(c for c in chunks if c["id"] == target[0])
    n = target[1]
    lines = chunk["content"].splitlines(keepends=True)
    old = lines[n].splitlines()[0]
    if old.startswith("## "):
        value = "## " + value.removeprefix("## ")
    lines[n] = value + lines[n][len(old):]
    conn.execute(text("UPDATE document_chunks SET content=:body,location=:location,embedding=NULL WHERE id=:id"),
                 dict(id=chunk["id"], body="".join(lines), location=value[3:].strip() if old.startswith("## ") else chunk["location"]))
    return suspicious_chunk("".join(lines))


def _reread(conn, org, doc):
    jobs = []
    for kind in ("menu_read", "event_read", "doc_compare"):
        job = conn.execute(text("SELECT id,attempt,status,lease_until FROM agent_dispatch WHERE org_id=:org AND source_id=:doc AND source_kind=:kind FOR UPDATE"), dict(org=org, doc=str(doc), kind=kind)).mappings().one_or_none()
        if job and job["lease_until"] is not None:
            raise ApiError(409, "INVALID_TRANSITION", "자료를 읽고 있어요. 잠시 뒤 다시 저장해 주세요.")
        if not job:
            jobs.append(store.enqueue_document(conn, org, doc, kind))
        elif job["status"] == "open":
            jobs.append(job["id"])
        elif store.reopen_dispatch(conn, org, job["id"]):
            jobs.append(f"{job['id']}:{job['attempt']+1}")
    return jobs


def _save(path, entries, data):
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, value in entries.items():
            archive.writestr(name, json.dumps(data, ensure_ascii=False).encode() if name == "read.json" else value)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(output.getvalue())
    try:
        os.replace(temp.name, path)
    finally:
        if os.path.exists(temp.name):
            os.unlink(temp.name)


def decide(user, doc, line, value):
    row, jobs, suspicious = _allowed(user, doc), [], False
    with transaction() as conn:
        if not conn.scalar(text("SELECT id FROM documents WHERE id=:doc AND org_id=:org AND status='active' FOR UPDATE"), dict(doc=doc, org=user.org_id)):
            raise ApiError(409, "INVALID_TRANSITION")
        path, entries, data = _archive(doc)
        item = _line(data, line)
        if value is not None:
            if value.splitlines() != [value] or not value.strip():
                raise ApiError(422, "VALIDATION_FAILED")
            jobs = _reread(conn, user.org_id, doc)
            suspicious = _replace(conn, user.org_id, doc, data, item, value)
        record(conn, dict(org_id=user.org_id, id=None), "checked", actor_type="user", actor_id=user.id,
               document_id=str(doc), page=item["page"], reading_decision="corrected" if value is not None else "confirmed", suspicious=suspicious)
        item["resolved"] = True
        _save(path, entries, data)
    if value is not None:
        embedding.index_document(doc)
    return view(user, row, hidden={*json.loads(entries.get("unread.json", b"[]")), *json.loads(entries.get("partial.json", b"[]"))}), jobs
