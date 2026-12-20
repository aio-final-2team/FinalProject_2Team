"""T44: 같은 로그인·업무 함수를 쓰는 세 도구를 stdio로 열어요."""

import asyncio
import json
import logging
import os
from datetime import date
from time import monotonic
from uuid import UUID, uuid4

from fastapi.encoders import jsonable_encoder
from jsonschema import Draft202012Validator, FormatChecker
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from app import backend
from tools.mcp import tools as mcp_tools
from app.core.auth import user_from_token
from app.core.errors import ApiError, DEFAULT_MESSAGES
from app.core.request_id import active_trace_id
from app.core.log_redact import server_trace_id
from app.modules.documents.tools import DOC_TYPES, MAX_QUERY
from app.modules.requests.supervisor import TOPICS

log = logging.getLogger(__name__)
DESCRIPTION = "학부모 문의·민원을 담임(또는 원장) 받은함에 사람 확인 카드로 올린다. 자동 회신 대신 쓴다. 근거가 없거나 문서끼리 다르거나 위험해 보이면 반드시 이 도구로 사람에게 넘긴다."


def schema(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


SCHEMAS = {
    "search_documents": schema({"kindergarten_id": {"type": "string"}, "doc_type": {"type": "string", "enum": list(DOC_TYPES)},
                                "query": {"type": "string", "minLength": 1, "maxLength": MAX_QUERY}}),
    "get_calendar": schema({"from": {"type": "string", "format": "date"}, "to": {"type": "string", "format": "date"}}),
    "create_card": schema({"request_type": {"type": "string", "enum": ["inquiry", "complaint"]},
                           "topic_key": {"type": "string", "enum": sorted(TOPICS, key=(
                               "safety meal teacher belongings fee pickup_bus peer_conflict health_hygiene photo_record communication other".split()).index)},
                           "summary": {"type": "string", "maxLength": 300},
                           "urgency": {"type": "string", "enum": ["normal", "urgent"]},
                           "escalate_to_director": {"type": "boolean"}}),
}
VALIDATORS = {name: Draft202012Validator(value, format_checker=FormatChecker()) for name, value in SCHEMAS.items()}


class Session:
    def __init__(self, token, request_id=None):
        self.token = token
        user = user_from_token(token)
        try:
            self.request_id = UUID(str(request_id)) if request_id else None
        except ValueError:
            raise ApiError(404, "NOT_FOUND") from None
        if self.request_id:
            mcp_tools.request(user, self.request_id)
        self.server = Server("yuchion", version="1.0", on_list_tools=self.list_tools, on_call_tool=self.call_tool)

    async def list_tools(self, ctx=None, params=None):
        return types.ListToolsResult(tools=[types.Tool(name=name, input_schema=value,
            description=DESCRIPTION if name == "create_card" else {"search_documents": "원 자료의 근거 조각을 찾아요.",
                                                                   "get_calendar": "원 일정을 조회해요."}[name])
                                           for name, value in SCHEMAS.items()])

    async def call_tool(self, ctx, params):
        # 동기 저장소를 호출하는 동안 이벤트 루프를 막지 않아요. 토큰·trace 문맥은 호출마다 새로 확인해요.
        return await asyncio.to_thread(self.invoke, params.name, params.arguments or {})

    def invoke(self, name, args):
        start, trace_id = monotonic(), str(uuid4())
        trace = active_trace_id.set(trace_id)
        log_trace = server_trace_id.set(UUID(trace_id))
        user = req = card_id = None
        writing = False
        try:
            user = user_from_token(self.token)
            if self.request_id:
                req = mcp_tools.request(user, self.request_id)
            if name not in SCHEMAS or not VALIDATORS[name].is_valid(args):
                raise ApiError(422, "VALIDATION_FAILED")
            if name == "search_documents":
                if not args["query"].strip():
                    raise ApiError(422, "VALIDATION_FAILED")
                data = mcp_tools.search(user, args, req)
            elif name == "get_calendar":
                start_date, end_date = date.fromisoformat(args["from"]), date.fromisoformat(args["to"])
                if start_date > end_date:
                    raise ApiError(422, "VALIDATION_FAILED")
                data = backend.calendar.listing(user, start_date, end_date)
            else:
                if req is None:
                    raise ApiError(403, "FORBIDDEN_SCOPE")
                writing = True
                data = mcp_tools.create(user, self.request_id, args)
                card_id = UUID(data["card_id"])
            body = {"ok": True, "data": jsonable_encoder(data), "trace_id": trace_id}
        except ApiError as error:
            body = self.failure(error.code, trace_id)
        except Exception:
            log.exception("MCP tool failed tool=%s trace_id=%s", name, trace_id)
            body = self.failure("SAVE_FAILED" if writing else "UPSTREAM_UNAVAILABLE", trace_id)
        try:
            if user is not None:
                # 문의 글이 그대로 들어올 수 있는 summary·query는 원문 대신 글자 수만 남겨요.
                safe_args = {k: v for k, v in args.items()
                             if k in SCHEMAS.get(name, {}).get("properties", {}) and k not in ("summary", "query")}
                for key in ("summary", "query"):
                    if key in args:
                        safe_args[f"{key}_len"] = len(args[key]) if isinstance(args[key], str) else 0
                detail = {"tool": name, "via": "mcp", "trace_id": trace_id, "ok": body["ok"],
                          "duration_ms": int((monotonic() - start) * 1000), "args": safe_args}
                if not body["ok"]:
                    detail["code"] = body["error"]["code"]
                elif body["data"].get("deduped"):
                    detail["deduped"] = True
                mcp_tools.event(user, req, card_id, "tool_called" if body["ok"] else "tool_failed", detail)
            else:
                log.warning("MCP authentication failed trace_id=%s", trace_id)
        except Exception:
            log.exception("MCP history failed trace_id=%s", trace_id)
        finally:
            active_trace_id.reset(trace)
            server_trace_id.reset(log_trace)
        return types.CallToolResult(content=[types.TextContent(type="text", text=json.dumps(body, ensure_ascii=False))],
                                    is_error=not body["ok"])

    @staticmethod
    def failure(code, trace_id):
        return {"ok": False, "error": {"code": code, "message": DEFAULT_MESSAGES.get(code, {
            "FORBIDDEN_SCOPE": "학부모 요청 범위를 지정해 주세요.", "SAVE_FAILED": "저장하지 못했어요. 다시 시도해 주세요."}.get(code, code)),
            "retryable": code in ("SAVE_FAILED", "UPSTREAM_UNAVAILABLE"), "trace_id": trace_id}}


async def main():
    logging.basicConfig(level=logging.WARNING)
    try:
        session = Session(os.environ.get("YUCHION_MCP_TOKEN", ""), os.environ.get("YUCHION_MCP_REQUEST_ID"))
    except ApiError as error:
        log.error("MCP startup failed code=%s", error.code, extra={"code": error.code},
                  exc_info=(type(error), None, None))
        raise SystemExit(1) from None
    async with stdio_server() as (read, write):
        await session.server.run(read, write, session.server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
