"""One HTTP entry point, so loopback traffic cannot leave the machine by accident."""

import urllib.request
from typing import Any

from .config import is_loopback_url


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # urllib then raises HTTPError with the 3xx status


_LOOPBACK_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def open_url(request: urllib.request.Request, *, timeout: float) -> Any:
    """Open a request. For a loopback URL, ignore http_proxy and refuse redirects.

    urllib's default opener sends even http://127.0.0.1 to `http_proxy`, and follows a redirect to any host: either
    would carry a private prompt off the machine. Explicit cloud providers keep the normal proxy behaviour.
    """
    if is_loopback_url(request.full_url):
        return _LOOPBACK_OPENER.open(request, timeout=timeout)
    return urllib.request.urlopen(request, timeout=timeout)
