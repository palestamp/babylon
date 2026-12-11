from django.contrib.auth.decorators import login_not_required
from django.http import HttpRequest, HttpResponse, HttpResponseNotAllowed, JsonResponse
from django.http.response import HttpResponseBase
from django.views.decorators.csrf import csrf_exempt

from .auth import authenticate, unauthorized
from .protocol import handle_body


@login_not_required
@csrf_exempt
def mcp_endpoint(request: HttpRequest) -> HttpResponseBase:
    """MCP over Streamable HTTP: JSON-RPC in a POST body, a JSON (or empty 202) answer.

    Only bearer credentials are accepted, never the session cookie, so the CSRF and
    DNS-rebinding risks that an Origin check guards against don't apply.
    """
    caller = authenticate(request)
    if caller is None:
        return unauthorized(request)
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])  # no server-to-client stream
    payload = handle_body(request.body, caller)
    if payload is None:
        return HttpResponse(status=202)
    return JsonResponse(payload, safe=False)
