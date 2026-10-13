"""MEDIA_ROOT holds uploaded media (e.g. profile pictures), so it is served only to signed-in users."""

import mimetypes

from django.conf import settings
from django.views.static import serve
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

_INLINE_PREFIXES = ("image/", "audio/", "video/")
_SCRIPTABLE = {"image/svg+xml"}


class ProtectedMediaView(APIView):
    # shortcut: any signed-in user with the URL can fetch a file (names are random UUIDs);
    # upgrade to per-owner paths before storing anything more sensitive than profile pictures.
    permission_classes = [IsAuthenticated]

    def get(self, request, path):
        response = serve(request._request, path, document_root=settings.MEDIA_ROOT)
        content_type = mimetypes.guess_type(path)[0] or ""
        response["X-Content-Type-Options"] = "nosniff"
        if content_type in _SCRIPTABLE or not content_type.startswith(_INLINE_PREFIXES):
            # Never let an uploaded file open as a page on our origin.
            response["Content-Disposition"] = "attachment"
        return response
