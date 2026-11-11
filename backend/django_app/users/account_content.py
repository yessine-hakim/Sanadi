from django.conf import settings
from django.core.mail import EmailMessage

from notifications.content import message_id
from users.account_tokens import make_reset_link_params, make_verify_token

# fr and ar are a draft for native review.
TEXT = {
    "verify": {
        "subject": {"en": "Confirm your email address", "fr": "Confirmez votre adresse e-mail", "ar": "أكّد عنوان بريدك الإلكتروني"},
        "body": {
            "en": "Confirm your email address for Sanadi. This link works for 3 days:",
            "fr": "Confirmez votre adresse e-mail pour Sanadi. Ce lien est valable 3 jours :",
            "ar": "أكّد عنوان بريدك الإلكتروني لـ Sanadi. يعمل هذا الرابط لمدة 3 أيام:",
        },
    },
    "reset": {
        "subject": {"en": "Reset your password", "fr": "Réinitialisez votre mot de passe", "ar": "أعد تعيين كلمة المرور"},
        "body": {
            "en": "Reset your Sanadi password. This link works for 1 hour. If you did not ask for it, ignore this email:",
            "fr": "Réinitialisez votre mot de passe Sanadi. Ce lien est valable 1 heure. Si vous ne l'avez pas demandé, ignorez cet e-mail :",
            "ar": "أعد تعيين كلمة مرور Sanadi. يعمل هذا الرابط لمدة ساعة. إذا لم تطلب ذلك، تجاهل هذه الرسالة:",
        },
    },
    "password_changed": {
        "subject": {"en": "Your password was changed", "fr": "Votre mot de passe a été modifié", "ar": "تم تغيير كلمة المرور"},
        "body": {
            "en": "Your Sanadi password was changed. If this was not you, reset it now:",
            "fr": "Votre mot de passe Sanadi a été modifié. Si ce n'était pas vous, réinitialisez-le maintenant :",
            "ar": "تم تغيير كلمة مرور Sanadi. إذا لم تكن أنت، أعد تعيينها الآن:",
        },
    },
}


def _link(user, kind: str, lang: str) -> str:
    base = f"{settings.FRONTEND_PUBLIC_URL}/{lang}"
    if kind == "verify":
        return f"{base}/verify-email?token={make_verify_token(user)}"
    if kind == "reset":
        p = make_reset_link_params(user)
        return f"{base}/reset-password?uid={p['uid']}&token={p['token']}"
    return f"{base}/forgot-password"


def build_account_email(user, kind: str, to: str) -> EmailMessage:
    lang = user.preferred_language if user.preferred_language in ("en", "fr", "ar") else "en"
    text = TEXT[kind]
    return EmailMessage(
        f"Sanadi: {text['subject'][lang]}",
        f"{text['body'][lang]}\n{_link(user, kind, lang)}",
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[to],
        headers={"Message-ID": message_id()},
    )
