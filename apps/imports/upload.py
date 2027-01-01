from collections.abc import Callable

from django.core.files.uploadhandler import MemoryFileUploadHandler, StopUpload
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.cache import add_never_cache_headers

MAX_BYTES = 5 * 1024 * 1024


class StatementHandler(MemoryFileUploadHandler):
    rejected = False

    def handle_raw_input(self, *args: object, **kwargs: object) -> None:
        self.activated = True

    def receive_data_chunk(self, raw_data: bytes, start: int) -> None:
        if start + len(raw_data) > MAX_BYTES:
            self.rejected = True
            raise StopUpload()
        super().receive_data_chunk(raw_data, start)


class UploadMiddleware:
    """Install the memory-only handler before CSRF reads multipart data."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if not request.path_info.startswith("/imports/"):
            return self.get_response(request)
        if request.method == "POST":
            length = request.META.get("CONTENT_LENGTH") or "0"
            if len(length) > 10 or not length.isdecimal() or int(length) > MAX_BYTES + 65536:
                response = render(request, "errors/400.html", status=413)
                add_never_cache_headers(response)
                return response
            request.upload_handlers = [StatementHandler(request)]
        response = self.get_response(request)
        add_never_cache_headers(response)
        return response
