from django.http import HttpResponse
from django.utils.decorators import method_decorator
from django.utils.html import format_html
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from users.models import User

from .content import TEXT
from .serializers import NotificationPreferencesSerializer
from .tokens import read_token

LANGS = ("en", "fr", "ar")


def _page(lang, body, status=200):
    html = format_html(
        '<!doctype html><html lang="{}" dir="{}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1"><title>Sanadi</title></head>'
        '<body style="font-family:sans-serif;max-width:32rem;margin:3rem auto;padding:0 1rem">{}</body></html>',
        lang, "rtl" if lang == "ar" else "ltr", body,
    )
    return HttpResponse(html, status=status, content_type="text/html; charset=utf-8")


def _invalid():
    body = format_html("".join("<p>{}</p>" for _ in LANGS), *(TEXT["page_invalid"][lang] for lang in LANGS))
    return _page("en", body, 400)


@method_decorator(csrf_exempt, name="dispatch")
class UnsubscribeView(View):
    def _user(self, request):
        token = request.GET.get("token") or request.POST.get("token") or ""
        user_id = read_token(token)
        return (User.objects.filter(pk=user_id).first(), token) if user_id is not None else (None, token)

    def get(self, request):
        user, token = self._user(request)
        if user is None:
            return _invalid()
        lang = user.preferred_language
        body = format_html(
            '<form method="post"><input type="hidden" name="token" value="{}"><button type="submit">{}</button></form>',
            token, TEXT["page_button"][lang],
        )
        return _page(lang, body)

    def post(self, request):
        user, _ = self._user(request)
        if user is None:
            return _invalid()
        user.email_notifications = False
        user.save(update_fields=["email_notifications"])
        lang = user.preferred_language
        body = format_html("<p>{}</p>", TEXT["page_done"][lang])
        if user.role == "doctor":
            body += format_html("<p>{}</p>", TEXT["page_doctor_note"][lang])
        return _page(lang, body)


class NotificationPreferencesView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=NotificationPreferencesSerializer)
    def get(self, request):
        return Response(NotificationPreferencesSerializer(request.user).data)

    @extend_schema(request=NotificationPreferencesSerializer, responses=NotificationPreferencesSerializer)
    def patch(self, request):
        s = NotificationPreferencesSerializer(request.user, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        s.save()
        return Response(s.data)
