# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from django.db import DatabaseError
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from .rate_limits import client_address, consume

class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response['Content-Security-Policy'] = getattr(response, 'custom_csp', None) or "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self' https://discord.com; frame-ancestors 'none'"
        response['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        if request.path.startswith(('/p/', '/captain/', '/organizer/', '/admin/', '/login/', '/signup/', '/auth/', '/account/', '/team/', '/register/', '/league/my/', '/league/claim/')):
            response['Cache-Control'] = 'no-store, private'
            response['X-Robots-Tag'] = 'noindex, nofollow'
        return response

class RateLimitMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Telegram shares sender IPs across users. Its exact endpoint verifies
        # the configured secret, bounds the body, and serializes/deduplicates.
        # Discord sign-in has no counter (owner, 22.11.2026): it is one click that leaves the site, no password is tried
        if request.method == 'POST' and request.path != '/telegram/webhook/' and not request.path.startswith('/auth/discord/'):
            # polling endpoints of the Telegram sign-in stay under the general scope, not the strict auth counter
            polling = request.path in ('/auth/telegram/status/', '/auth/telegram/finish/', '/auth/telegram/cancel/')
            is_auth = not polling and (request.path in ('/login/', '/signup/', '/admin/login/') or request.path.startswith('/auth/'))
            limit, seconds = (60, 900) if is_auth else (120, 60)
            try:
                allowed, retry_after = consume(client_address(request), 'auth' if is_auth else 'post', limit, seconds)
            except DatabaseError:
                response = HttpResponse('Сервис временно недоступен. Повторите попытку позже.', status=503)
                response['Retry-After'] = '5'
                response['Cache-Control'] = 'no-store'
                return response
            if not allowed:
                referer = request.META.get('HTTP_REFERER', '')
                back_url = referer if referer.startswith(f'{request.scheme}://{request.get_host()}/') else '/'
                try:
                    if not hasattr(request, 'user'):  # may run before AuthenticationMiddleware: render as a guest
                        from django.contrib.auth.models import AnonymousUser
                        request.user = AnonymousUser()
                    response = render(request, 'arena/429.html', {
                        'retry_after': retry_after, 'wait_minutes': max(1, -(-retry_after // 60)), 'back_url': back_url}, status=429)
                except Exception:
                    import logging
                    logging.getLogger(__name__).exception('429 page failed to render')
                    response = HttpResponse('Слишком много запросов. Подождите и повторите попытку.', status=429)
                response['Retry-After'] = str(retry_after)
                response['Cache-Control'] = 'no-store'
                return response
        return self.get_response(request)

class TournamentTimezoneMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from .models import Tournament
        name = Tournament.objects.values_list('timezone_name', flat=True).first()
        try:
            timezone.activate(ZoneInfo(name or 'UTC'))
        except (ZoneInfoNotFoundError, ValueError):
            timezone.deactivate()
        try:
            return self.get_response(request)
        finally:
            timezone.deactivate()
