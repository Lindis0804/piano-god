import json
import logging

from django.conf import settings
from django.core.exceptions import RequestDataTooBig, TooManyFieldsSent, TooManyFilesSent
from django.http import JsonResponse
from django.http.multipartparser import MultiPartParserError
from django.views.decorators.csrf import csrf_exempt

from .analyzer import analyze_band
from .archive import Limits
from .errors import AnalysisError

logger = logging.getLogger("piano_coach")


def error(code, message, status):
    return JsonResponse(
        {"error": {"code": code, "message": message}},
        status=status,
        json_dumps_params={"ensure_ascii": False},
    )


def health(request):
    return JsonResponse({"status": "ok", "service": "piano-coach"})


@csrf_exempt
def upload(request):
    """Local API: no login/session cookies; persist only the latest analysis JSON."""
    if request.method != "POST":
        response = error("method_not_allowed", "Sử dụng POST multipart/form-data.", 405)
        response["Allow"] = "POST"
        return response
    if request.content_type != "multipart/form-data":
        return error("unsupported_content_type", "Sử dụng multipart/form-data với field file.", 415)
    try:
        size = int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        return error("invalid_content_length", "Content-Length không hợp lệ.", 400)
    if size > settings.MAX_UPLOAD_BYTES + 64 * 1024:
        return error("limit_exceeded", "Request vượt giới hạn dung lượng.", 413)
    try:
        files = request.FILES
        if getattr(request, "upload_limit_exceeded", False):
            return error("limit_exceeded", "File upload vượt giới hạn dung lượng.", 413)
        if list(files) != ["file"] or len(files.getlist("file")) != 1:
            return error("missing_file", "Cần đúng một file ở multipart field 'file'.", 400)
        candidates = request.GET.get("include_candidates", "false").lower()
        if candidates not in ("true", "false"):
            return error("invalid_parameter", "include_candidates phải là true hoặc false.", 400)
        uploaded = files["file"]
        try:
            result = analyze_band(
                uploaded.file,
                uploaded.name,
                alternative=request.GET.get("alternative"),
                include_candidates=candidates == "true",
                limits=Limits(upload_bytes=settings.MAX_UPLOAD_BYTES),
            )
        finally:
            uploaded.close()
    except (RequestDataTooBig, TooManyFieldsSent, TooManyFilesSent):
        return error("request_limit_exceeded", "Quá nhiều file/field hoặc dữ liệu quá lớn.", 413)
    except MultiPartParserError:
        return error("invalid_multipart", "Multipart không hợp lệ.", 400)
    except AnalysisError as exc:
        return error(exc.code, str(exc), exc.status)
    # Print measured values; do not write audio, archive or raw project contents to logs.
    logger.info(
        "band_analysis %s",
        json.dumps(
            {
                "status": result["status"],
                "metrics": {key: item["value"] for key, item in result["metrics"].items()},
                "audio_file_count": len(result["audio_files"]),
            },
            ensure_ascii=False,
        ),
    )
    return JsonResponse(result, json_dumps_params={"ensure_ascii": False, "allow_nan": False})
