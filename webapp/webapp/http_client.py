"""The one place outbound HTTP happens: shared session, default timeout, limited retries.

Always go through `get()`, `post_json()` or `post_bytes()`; never call `requests.get` / `session.get` directly.
"""

import typing as t

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# (connect, read) seconds
DEFAULT_TIMEOUT: tuple[float, float] = (5, 20)

_retry = Retry(
    total=2,
    backoff_factor=0.5,
    status_forcelist=(429, 500, 502, 503, 504),
    allowed_methods=("GET", "HEAD"),
    respect_retry_after_header=True,
    raise_on_status=False,
)

session = requests.Session()
session.mount("https://", HTTPAdapter(max_retries=_retry))
session.mount("http://", HTTPAdapter(max_retries=_retry))


def get(
    url: str,
    *,
    timeout: float | tuple[float, float] = DEFAULT_TIMEOUT,
    **kwargs: t.Any,
) -> requests.Response:
    """GET with a timeout and `raise_for_status`; raises `requests.RequestException`."""
    response = session.get(url, timeout=timeout, **kwargs)
    response.raise_for_status()
    return response


def post_json(
    url: str,
    *,
    json: t.Any,
    headers: dict[str, str] | None = None,
    timeout: float | tuple[float, float] = DEFAULT_TIMEOUT,
) -> requests.Response:
    """POST a JSON body with a timeout and `raise_for_status`; raises `requests.RequestException`.

    One attempt only: the retry policy covers GET and HEAD, because repeating a POST could do its work twice."""
    response = session.post(url, json=json, headers=headers, timeout=timeout)
    response.raise_for_status()
    return response


def post_bytes(
    url: str,
    *,
    data: bytes,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float | tuple[float, float] = DEFAULT_TIMEOUT,
) -> requests.Response:
    """POST a file's bytes with a timeout and `raise_for_status`; one attempt only, like `post_json`."""
    sent = {**(headers or {}), "Content-Type": "application/octet-stream"}
    response = session.post(url, data=data, params=params, headers=sent, timeout=timeout)
    response.raise_for_status()
    return response
