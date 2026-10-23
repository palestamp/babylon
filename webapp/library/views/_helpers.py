import logging

from django.http import HttpRequest
from django_htmx.middleware import HtmxDetails

logger = logging.getLogger(__name__)


class HtmxHttpRequest(HttpRequest):
    htmx: HtmxDetails
