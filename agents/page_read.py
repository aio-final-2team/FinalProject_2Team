"""쪽 그림을 자료의 글로 옮겨요. read는 DB 없이 같은 업로드 경로를 재는 입구예요."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from io import BytesIO
import json
import logging
from time import monotonic
from PIL import Image
from agents.ask import MASKED, ask
from agents.event_book import PROMPTS
from agents.llm import OpenAIModel, keep_trace
from agents.photos import jev
from app.core.constants import MAX_DOCUMENT_IMAGE_PAGES
from app.core import page_images

BUDGET = 45
PAGE_READ_CONCURRENCY = 12
UNREAD = "[못 읽음]"  # 옮겨 적는 AI가 읽지 못한 자리에 남기는 표시(page_read.md·page_line.md)
DIFF_PASS = 0.3  # 숫자 하나 바꾼 글 68/69를 이 값에서 잡았어요.
WORDS = json.loads((PROMPTS / "page_read_questions.json").read_text())

def _write(prompt, data, image, until, model, reasoning_effort):
    if monotonic() >= until:
        raise TimeoutError("page_read_deadline")
    return ask("원 자료 옮기기", (PROMPTS / prompt).read_text(), data, MASKED, images=[image], image_detail="high",
               model=model or OpenAIModel("DOCUMENT", timeout=max(.01, until-monotonic()), retry_delays=(), reasoning_effort=reasoning_effort))

def _line(image, original, score, box, until, model, reasoning_effort):
    result = dict(before=original, after=None, score_before=score, score_after=None, box=box, answer=None, passed=False)
    try:
        if not box:
            return result
        with Image.open(BytesIO(image)) as source:
            crop = source.crop((0, max(0, int((box["top"]-.03)*source.height)), source.width,
                                min(source.height, int((box["bottom"]+.03)*source.height)+1)))
            crop = crop.resize((crop.width*2, crop.height*2), Image.Resampling.LANCZOS)
            output = BytesIO()
            crop.save(output, "JPEG", quality=95, subsampling=0)
        answer = _write("page_line.md", dict(line=original.removeprefix("## ")), output.getvalue(), until, model, reasoning_effort)
        result["answer"] = answer
        value = answer.get("text")
        if not isinstance(value, str) or not value.strip() or value.splitlines() != [value]:
            return result
        result["after"] = ("## " if original.startswith("## ") else "") + value.removeprefix("## ")
        if monotonic() >= until:
            return result
        result["score_after"] = jev.probabilities([output.getvalue()], {"line": WORDS["line"].format(text=value.removeprefix("## "))}).get("line")
        # 다시 봐도 못 읽었으면 그림과 같다는 답이 나와도 사람에게 물어요.
        result["passed"] = UNREAD not in value and result["score_after"] is not None and result["score_after"] >= .5
    except Exception as error:
        logging.getLogger(__name__).warning("page_line_failed error_type=%s", type(error).__name__)
    return result

def _repair(number, image, content, lines, scores, low, raw, states, until, model, reasoning_effort):
    if monotonic() >= until:
        return
    boxes = jev.probabilities([image], {"box"+i: {"type": "box", "instructions": WORDS["box"].format(text=lines[i])} for i in low})
    results = {i: dict(before=content.splitlines()[int(i)], after=None, score_before=scores.get(i, 0.0), score_after=None,
                       box=boxes.get("box"+i), answer=None, passed=False) for i in low}
    def save():
        written = content.splitlines(keepends=True)
        for i, result in results.items():
            if result["passed"]:
                written[int(i)] = result["after"] + written[int(i)][len(result["before"]):]
        doubt = [dict(page=number, text=r["before"], score=r["score_before"], box=r["box"]) for r in results.values() if not r["passed"]]
        states[number] = dict(text="".join(written), doubt=doubt, marks=["doubt"] if doubt else [],
                              raw=[*raw[:-1], dict(raw[-1], lines={i: dict(r) for i, r in results.items()})])
    save()
    pool = ThreadPoolExecutor(max_workers=len(low))
    jobs = {pool.submit(keep_trace(lambda i=i: _line(image, results[i]["before"], results[i]["score_before"], results[i]["box"], until, model, reasoning_effort))): i for i in low}
    left = set(jobs)
    try:
        while left and monotonic() < until:
            ready, left = wait(left, timeout=max(0, until-monotonic()), return_when=FIRST_COMPLETED)
            for job in ready:
                results[jobs[job]] = job.result()
            save()
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

def _page(number, image, states, until, model, reasoning_effort):
    before, doubt, raw = "", [], []
    try:
        for attempt in range(2):
            if monotonic() >= until:
                return
            answer = _write("page_read.md", dict(before=before, doubt=doubt), image, until, model, reasoning_effort)
            raw = [*raw, dict(answer=answer)]
            if not isinstance(content := answer.get("text"), str) or not content.strip():
                raise ValueError("page_read_text")
            lines = {str(i): line.removeprefix("## ") for i, line in enumerate(content.splitlines()) if line.strip()}
            # 흐려서 비워 둔 줄은 그림과 맞춰 보면 '맞다'가 나오니, 점수와 상관없이 올린 분에게 물어요.
            unread = [i for i, line in lines.items() if UNREAD in line]
            states[number] = dict(text=content, doubt=[dict(page=number, text=content.splitlines()[int(i)], score=0.0, box=None) for i in unread],
                                  marks=["unverified"], raw=raw)
            if monotonic() >= until:
                return
            questions = {"diff": WORDS["diff"] + "\n" + "\n".join(line.removeprefix("## ") for line in content.splitlines())} | {i: WORDS["line"].format(text=line) for i, line in lines.items()}
            if attempt:
                questions |= {"box"+i: {"type": "box", "instructions": WORDS["box"].format(text=line)} for i, line in lines.items()}
            scores = jev.probabilities([image], questions)
            raw = [*raw[:-1], dict(raw[-1], scores=scores)]
            if "diff" not in scores:
                states[number] = dict(states[number], raw=raw)
                return
            same = scores["diff"] < DIFF_PASS
            if same and not unread:
                states[number] = dict(text=content, doubt=[], marks=[], raw=raw)
                return
            if not same and any(i not in scores for i in lines):
                states[number] = dict(states[number], raw=raw)
                return
            failed = unread if same else [i for i in lines if i in unread or scores[i] < .5]
            low = failed or sorted(lines, key=lambda i: scores[i])[:3]
            doubt = [dict(page=number, text=content.splitlines()[int(i)], score=scores.get(i, 0.0), box=scores.get("box"+i)) for i in low]
            # 점수가 낮은 줄이 없으면 셋은 다시 읽을 때의 귀띔으로만 쓰고, 사람에게는 쪽만 알려요.
            states[number] = dict(text=content, doubt=doubt if failed else [], marks=["doubt" if failed else "differs"], raw=raw)
            if not attempt and 1 <= len(failed) <= 8:
                _repair(number, image, content, lines, scores, failed, raw, states, until, model, reasoning_effort)
                return
            before = content
    except Exception as error:
        logging.getLogger(__name__).warning("page_read_failed error_type=%s", type(error).__name__)
        states[number] = dict(states[number], raw=raw)

def read(filename, data, names, *, enabled=True, model=None, reasoning_effort="low"):
    """글(text)·의심 줄(doubt)·초(seconds)·AI 원답(raw), 가린 그림과 안내를 반환해요."""
    started = monotonic()
    result = dict(skipped=[], unread=[], partial=[], texts=[])
    images = page_images.pages(filename, data, names, **result)
    result.update(images=images, text=None, doubt=[], marks=[], raw={})
    if images and enabled and monotonic()-started < BUDGET:
        numbers = [i for i in range(1, MAX_DOCUMENT_IMAGE_PAGES + 1) if i not in result["skipped"]][:len(images)]
        states = {n: dict(text=None, doubt=[], marks=["text_only"], raw=[]) for n in numbers}
        pool = ThreadPoolExecutor(max_workers=PAGE_READ_CONCURRENCY)
        jobs = [pool.submit(keep_trace(lambda n=n, image=image: _page(n, image, states, started+BUDGET, model, reasoning_effort))) for n, image in zip(numbers, images)]
        _, pending = wait(jobs, timeout=max(0, BUDGET-(monotonic()-started)))
        pool.shutdown(wait=False, cancel_futures=True)
        done = {n: states[n] for n in numbers}
        # 기한 안에 돌아온 사전만 저장하고, 늦은 스레드의 답은 넣지 않아요.
        result["text"] = "\n\n".join(s["text"] for s in done.values() if s["text"]) or None
        if result["text"] and result["texts"]:
            result["text"] = "\n\n".join(done.get(n, {}).get("text") or old for n, old in enumerate(result["texts"], 1) if n not in result["unread"])
        result["doubt"] = [d for s in done.values() for d in s["doubt"]]
        result["marks"] = [dict(page=n, kind=mark, text=WORDS[mark]) for n, s in done.items() for mark in s["marks"]]
        result["marks"] += [dict(page=n, kind="text_only", text=WORDS["text_only"]) for n in result["skipped"] if n not in result["unread"]]
        result["raw"] = {n: s["raw"] for n, s in done.items()}
        if pending:
            result["marks"].append(dict(page=0, kind="timeout", text=WORDS["timeout"]))
    if result["text"] is None:
        result["marks"].append(dict(page=0, kind="text_only", text=WORDS["text_only"]))
    result["seconds"] = round(monotonic()-started, 3)
    return result
