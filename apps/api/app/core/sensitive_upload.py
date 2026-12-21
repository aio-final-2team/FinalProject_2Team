"""Starlette의 검증·한도를 유지하며 업로드 스풀의 dir을 명시해요."""

from tempfile import SpooledTemporaryFile

from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartException, MultiPartParser, parse_options_header
from starlette.requests import Request

from app.core.sensitive_temp import directory


class SensitiveParser(MultiPartParser):
    def on_headers_finished(self):
        super().on_headers_finished()
        upload = self._current_part.file
        if upload is not None:
            old = upload.file
            upload.file = SpooledTemporaryFile(max_size=self.spool_max_size, dir=self.sensitive_directory)
            self._files_to_close_on_error[-1] = upload.file
            old.close()


class SensitiveRequest(Request):
    async def _get_form(self, *, max_files=1000, max_fields=1000, max_part_size=1024 * 1024):
        content_type, _ = parse_options_header(self.headers.get("Content-Type"))
        if self._form is None and content_type == b"multipart/form-data":
            parser = SensitiveParser(self.headers, self.stream(), max_files=max_files,
                                     max_fields=max_fields, max_part_size=max_part_size)
            parser.sensitive_directory = directory()
            try:
                self._form = await parser.parse()
            except MultiPartException as exc:
                raise HTTPException(400, detail=exc.message) from None
            except BaseException:
                for handle in parser._files_to_close_on_error:
                    handle.close()
                raise
        return await super()._get_form(max_files=max_files, max_fields=max_fields, max_part_size=max_part_size)


class SensitiveRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def sensitive(request):
            protected = SensitiveRequest(request.scope, request.receive, request._send)
            if hasattr(request, "_body"):
                protected._body = request._body
            return await handler(protected)
        return sensitive
