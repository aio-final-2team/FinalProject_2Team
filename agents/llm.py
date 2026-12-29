"""에이전트가 쓰는 모델 호출. 역할별 모델 이름은 .env의 LLM_MODEL_*를 읽는다(API 설계 문서 8장).

재시도는 API 설계 문서 6.1·6.2와 같다: 1번 30초, 시간 초과·429·5xx·연결 오류만 최대 2번 다시(1초 → 2초).
400·401·403·422처럼 요청이 틀린 오류와 JSON 객체가 아닌 답은 바로 ModelError로 올린다.

LANGSMITH_TRACING=true이고 LANGSMITH_API_KEY가 있으면 모델 호출마다 언제 불렀고 얼마나 걸렸는지를 LangSmith에 남긴다.
보낸 글·받은 답은 남기지 않는다. 가상 자료만 있는 서버에서 내용까지 보려면 LANGSMITH_HIDE_INPUTS=false,
LANGSMITH_HIDE_OUTPUTS=false를 따로 준다(Docs/Step5/개인정보_법령_대조.md 판정표 2번).
추적 이름은 "역할:모델"(예: SUPERVISOR:gpt-6-luna)이다. 추적 준비가 실패해도 모델 호출은 그대로 한다.
feature("알림장 초안")을 붙인 함수 안의 모델 호출은 LangSmith에서 그 기능 이름 아래 한 묶음으로 보인다.
"""

import contextvars
import functools
import json
import logging
import os
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from typing import Protocol

log = logging.getLogger(__name__)
reply_check = contextvars.ContextVar("model_reply_check", default=None)  # 복원 검사도 호출 한 행의 결과에 넣어요.
TIMEOUT_SECONDS = 30.0
RETRY_DELAYS = (1.0, 2.0)
# 지시문 파일(prompts/*.md)에서 실행할 때 코드가 채우는 칸. 다른 `{이름}`은 함께 보내는 자료의 칸을 가리키는 말이라 그대로 나간다.
PROMPT_SLOTS = ("{today}",)
# data/evaluation/photos/2026-12-14_사진_처리_위치_비교.md의 단가표. 배포판을 지정하면 우선한다.
PRICE_VERSIONS = {"gpt-6-luna": "photos-2026-12-14"}

# LangSmith는 이 값을 처음 추적할 때 한 번 읽고 계속 쓴다(그래프 추적도 같은 값을 쓴다).
# 그래서 불러올 때 기본값을 넣어 둔다. 환경에 false가 이미 있으면 건드리지 않는다.
for _name in ("LANGSMITH_HIDE_INPUTS", "LANGSMITH_HIDE_OUTPUTS"):
    os.environ.setdefault(_name, "true")


class ModelError(Exception):
    """모델 호출이 실패했거나 JSON이 아닌 답을 받았다. format=True면 답 모양 문제라 한 번 더 물어볼 만하다."""

    def __init__(self, message: str, format: bool = False, *, error_type: str | None = None):
        super().__init__(message)
        self.format = format
        self.error_type = error_type


def twice(call):
    """답 모양이 틀렸을 때만 1번 더 묻는다(T14 6장). 전송 오류 재시도는 바깥 모델을 부르는 쪽(API 설계 6.2)이 이미 했다."""
    try:
        return call()
    except ModelError as error:
        if not error.format:
            raise
        return call()


def row_number(value):
    """번호 칸에 줄을 통째로 베낀 답("3. 흰 양말")도 앞의 번호로 읽는다."""
    if type(value) is int:
        return value
    match = re.match(r"\s*(\d+)", value) if isinstance(value, str) else None
    return int(match[1]) if match else None


class JsonModel(Protocol):
    def json(self, system: str, user: str) -> dict: ...


def model_name(role: str) -> str:
    """role: SUPERVISOR·DOCUMENT·MEMORY·CHECKER·GATHER. 비어 있으면 LLM_MODEL_DEFAULT."""
    return os.getenv(f"LLM_MODEL_{role}") or os.getenv("LLM_MODEL_DEFAULT", "gpt-6-luna")


def tracing_on() -> bool:
    return os.getenv("LANGSMITH_TRACING", "").lower() == "true" and bool(os.getenv("LANGSMITH_API_KEY"))


def traced(client, role: str, name: str):
    """추적이 켜져 있으면 LangSmith가 호출을 기록하도록 감싼다."""
    if not tracing_on():
        return client
    try:
        from langsmith.wrappers import wrap_openai

        return wrap_openai(client, chat_name=f"{role}:{name}",
                           tracing_extra={"tags": [role.lower()], "metadata": {"role": role}})
    except Exception:  # noqa: BLE001 - 추적은 덤이라 실패해도 호출은 한다
        return client


def feature(name: str):
    """기능 하나에서 일어난 모델 호출을 LangSmith에서 한 묶음으로 보이게 한다. 묶음에는 이름과 오류 종류만 남기고 입력·결과·오류 글은 남기지 않는다."""

    def wrap(func):
        @functools.wraps(func)
        def inner(*args, **kwargs):
            if not tracing_on():
                return func(*args, **kwargs)
            done = []

            def once():
                try:
                    done.append((func(*args, **kwargs), None))
                except BaseException as error:
                    done.append((None, error))
                    # LangSmith는 오류 글을 통째로 남긴다. DB 오류에는 보호자 글이 실릴 수 있어 종류만 넘긴다.
                    raise RuntimeError(type(error).__name__) from None
                return done[0][0]

            try:
                from langsmith import traceable

                return traceable(name=name, run_type="chain", process_inputs=lambda _: {},
                                 process_outputs=lambda _: {})(once)()
            except Exception:  # noqa: BLE001 - 추적은 덤이라 실패해도 일은 한 번 하고 그 결과를 쓴다
                if not done:
                    return func(*args, **kwargs)
            result, error = done[0]
            if error is not None:
                raise error
            return result

        return inner

    return wrap


def keep_trace(func):
    """다른 스레드에서 돌려도 지금 묶음에 남도록 지금 문맥을 실어 준다."""
    context = contextvars.copy_context()

    def inner(*args, **kwargs):
        return context.copy().run(func, *args, **kwargs)

    return inner


def retryable(error: Exception) -> bool:
    """시간 초과·연결 오류·429·5xx만 다시 해 볼 만하다(6.2)."""
    name = type(error).__name__
    if name in ("APITimeoutError", "APIConnectionError", "RateLimitError", "InternalServerError", "TimeoutError"):
        return True
    status = getattr(error, "status_code", None)
    return isinstance(status, int) and (status == 429 or status >= 500)


def refusal(error):
    """모델 회사가 요청을 거절한 이유(HTTP 상태가 있는 오류만). 문구에 우리가 보낸 글이 섞여 올 수 있어
    연락처 형식, 영문 밖 글자(이름·본문), 세 자리 넘는 숫자를 가리고 200자까지만 남긴다."""
    status = getattr(error, "status_code", None)
    if not isinstance(status, int):
        return None
    from agents.guardrails.sensitive import SENSITIVE

    body = getattr(error, "body", None)
    body = body if isinstance(body, dict) else {}

    def hide(value):
        return re.sub(r"[^\x20-\x7e]+|\d{3,}", "*", SENSITIVE.sub("*", str(value)))[:200]

    return {"status": status, "message": hide(body.get("message") or error),
            **{key: hide(body[key]) for key in ("type", "code", "param") if body.get(key)}}


@functools.cache
def _prompt_headers():
    """동적으로 들어온 문장에서 판을 추출하지 않고 배포한 파일의 첫 줄만 대조한다."""
    headers = {}
    for path in Path(__file__).with_name("prompts").glob("*.md"):
        with path.open(encoding="utf-8") as prompt:
            header = prompt.readline().strip()
        version = header.partition("version:")[2].split()
        if header.startswith("<!--") and version:
            headers[header] = version[0]
    return headers


@dataclass
class _Call:
    retries: int = 0
    last_retry_error: str | None = None
    retry_stats: dict = field(default_factory=dict)
    response: object = None
    output: str | None = None

    def chat_text(self, response):
        self.response = response
        # 평가 도구가 덮어쓴 _call은 이미 본문만 반환한다.
        if isinstance(response, str) or response is None:
            self.output = response
        else:
            self.output = response.choices[0].message.content
        return self.output

    def transcript(self, response):
        self.response = response
        self.output = getattr(response, "text", response)
        return self.output

    def tokens(self):
        # 메타데이터를 못 읽어도 성공한 모델을 다시 부르지 않는다.
        try:
            usage = getattr(self.response, "usage", None)
            prompt = getattr(usage, "prompt_tokens", None) or getattr(usage, "input_tokens", 0)
            completion = getattr(usage, "completion_tokens", None) or getattr(usage, "output_tokens", 0)
            return prompt or 0, completion or 0
        except Exception as error:
            log.warning("AI 토큰 확인 실패 error_type=%s", type(error).__name__)
            return 0, 0


@contextmanager
def model_call(model, role, *, system="", user="", audio=None):
    """동시 호출끼리 상태를 공유하지 않는다. 전송 재시도와 응답 형식 검사까지 한 행이다."""
    call = _Call()
    started = time.monotonic()
    error_type = detail = None
    try:
        if left := [slot for slot in PROMPT_SLOTS if slot in system]:
            raise ModelError(f"지시문의 {', '.join(left)} 칸을 채우지 않아 보내지 않았어요")
        yield call
    except Exception as error:
        cause = error.__cause__ if isinstance(error, ModelError) else None
        error_type = getattr(error, "error_type", None) or type(cause if cause is not None else error).__name__
        detail = refusal(cause if cause is not None else error)
        raise
    finally:
        try:
            elapsed = round((time.monotonic() - started) * 1000)
            from app.core.ai_runs import record
            from app.core.log_policy import fingerprint

            headers = _prompt_headers()
            versions = [headers[line] for line in system.splitlines() if line in headers]
            version = ":".join(versions) or (fingerprint(system)["sha"] if system else None)
            # 사진은 텍스트 부분만 센다. 받아쓰기에는 글 대신 음성 파일 크기(바이트)를 쓴다.
            size = os.fstat(audio.fileno()).st_size if audio else len(system) + len(user)
            prompt, completion = call.tokens()
            record(model=model, role=role, prompt_version=version, latency_ms=elapsed, retries=call.retries,
                   retry_stats=call.retry_stats, price_version=os.getenv("LLM_PRICE_VERSION") or PRICE_VERSIONS.get(model),
                   prompt_tokens=prompt, completion_tokens=completion, input_chars=size, output_text=call.output,
                   outcome="failed" if error_type else "ok", error_type=error_type or call.last_retry_error,
                   refusal=detail)
        except Exception as error:  # API 패키지가 없는 별도 실행이나 계측 오류도 모델 결과를 덮지 않는다.
            log.warning("AI 기록 실패 error_type=%s", type(error).__name__)


class OpenAIModel:
    """JSON 한 덩어리를 돌려받는 호출."""

    def __init__(self, role: str, timeout: float = TIMEOUT_SECONDS, sleep=time.sleep, retry_delays=RETRY_DELAYS, *, reasoning_effort=None):
        self.role = role
        self.name = model_name(role)
        self.timeout = timeout
        self.sleep = sleep
        self.retry_delays = retry_delays  # 잠금을 잡은 채 부르는 짧은 호출은 ()로 다시 하지 않아요
        self.reasoning_effort = reasoning_effort

    def _call(self, system: str, user: str):
        from openai import OpenAI

        client = traced(OpenAI(timeout=self.timeout, max_retries=0), self.role, self.name)
        return client.chat.completions.create(
            model=self.name,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_object"},
            **({"reasoning_effort": self.reasoning_effort} if self.reasoning_effort is not None else {}),
        )

    def json(self, system: str, user: str) -> dict:
        with model_call(self.name, self.role, system=system, user=user) as call:
            for attempt in range(len(self.retry_delays) + 1):
                call.retries = attempt
                try:
                    text = call.chat_text(self._call(system, user))
                    break
                except Exception as error:  # noqa: BLE001 - 종류를 보고 다시 할지 정한다
                    if attempt < len(self.retry_delays) and retryable(error):
                        call.last_retry_error = type(error).__name__
                        start_wait = perf_counter()
                        self.sleep(self.retry_delays[attempt])
                        wait_ms = round((perf_counter() - start_wait) * 1000)
                        stats = call.retry_stats.setdefault(call.last_retry_error, dict(count=0, wait_ms=0))
                        stats["count"] += 1
                        stats["wait_ms"] += wait_ms
                        continue
                    raise ModelError(type(error).__name__) from error
            try:
                answer = json.loads(text)
            except (TypeError, ValueError) as error:
                raise ModelError("JSON이 아닌 답", format=True) from error
            if not isinstance(answer, dict):
                raise ModelError("JSON 객체가 아닌 답", format=True)
            if check := reply_check.get():
                check(answer)
            return answer
