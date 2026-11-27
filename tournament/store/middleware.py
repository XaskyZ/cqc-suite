# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Per-path response headers for the Telegram Mini App (/store/app/): allow framing by Telegram clients."""
import re

_FRAME = "frame-ancestors https://web.telegram.org https://*.telegram.org"


class MiniAppHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith("/store/app/"):
            csp = response.get("Content-Security-Policy", "")
            if "frame-ancestors" in csp:
                csp = re.sub(r"frame-ancestors[^;]*", _FRAME, csp)
            else:
                csp = (csp + "; " if csp else "") + _FRAME
            response["Content-Security-Policy"] = csp
            if "X-Frame-Options" in response:
                del response["X-Frame-Options"]
            response["Cache-Control"] = "no-store, private"
        return response
