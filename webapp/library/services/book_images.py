import io
import logging

from PIL import Image

from ..images import get_most_frequent_border_color, rgb_to_hex
from ..images.fetch import fetch_image
from ..models import Book, ImageData

logger = logging.getLogger(__name__)


def refresh_cover(book: Book) -> bool:
    """Download the book's cover once; store it with its thumbnail and border color.

    Call it after the book is saved, outside any transaction (it makes a network
    call), and only when `image_link` changed. Failures are logged, not raised:
    returns False when the cover could not be downloaded.
    """
    url = book.image_link_failover
    try:
        blob = fetch_image(url)
    except Exception:
        logger.exception("failed to download cover %s", url)
        return False

    try:
        ImageData(book=book, original_image_blob=blob).save()
    except Exception:
        logger.exception("failed to save thumbnail for %s", url)

    try:
        with Image.open(io.BytesIO(blob)) as image:
            r, g, b = get_most_frequent_border_color(image)
        book.image_border_color = rgb_to_hex(r, g, b)
        book.save(update_fields=["image_border_color"])
    except Exception:
        logger.exception("failed to get border color for %s", url)
    return True
