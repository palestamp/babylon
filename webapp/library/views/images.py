import logging

from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.cache import get_conditional_response, patch_cache_control
from django.utils.http import http_date
from django.views.decorators.http import require_GET

from ..models import ImageData, sniff_image_content_type

logger = logging.getLogger(__name__)


# Covers are only shown inside the (login-protected) library, and book ids are
# sequential, so the image endpoints require login like every other view.
def _image_response(request: HttpRequest, book_id: int, field: str) -> HttpResponse:
    image = get_object_or_404(ImageData.objects.only(field, "updated_at"), book_id=book_id)
    stamp = int(image.updated_at.timestamp())
    etag = f'"{stamp}"'
    response = get_conditional_response(request, etag=etag, last_modified=stamp)
    if response is None:
        blob = bytes(getattr(image, field))
        response = HttpResponse(blob, content_type=sniff_image_content_type(blob))
    response["ETag"] = etag
    response["Last-Modified"] = http_date(stamp)
    if "v" in request.GET:
        # Versioned URL: the content behind it never changes.
        patch_cache_control(response, private=True, max_age=31536000, immutable=True)
    else:
        patch_cache_control(response, private=True, no_cache=True)
    return response


@require_GET
def serve_thumbnail(request: HttpRequest, book_id: int) -> HttpResponse:
    return _image_response(request, book_id, "thumbnail_image_blob")


@require_GET
def serve_cover(request: HttpRequest, book_id: int) -> HttpResponse:
    return _image_response(request, book_id, "original_image_blob")
