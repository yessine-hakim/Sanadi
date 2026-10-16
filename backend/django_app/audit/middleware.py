from .recording import request_context


class AuditContextMiddleware:
    """Makes the current request visible to audit.recording for the duration of the view."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        with request_context(request):
            return self.get_response(request)
