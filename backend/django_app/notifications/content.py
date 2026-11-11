from django.conf import settings
from email.utils import parseaddr

from django.core.mail import EmailMessage, make_msgid

from .tokens import unsubscribe_url

PATHS = {"patient": "dashboard", "doctor": "dashboard/clinical", "caregiver": "dashboard/care-circle"}

# fr and ar are a draft for native review.
TITLES = {
    "crisis": {"en": "Urgent: crisis support", "fr": "Urgent : soutien en situation de crise", "ar": "عاجل: دعم في حالة أزمة"},
    "review_requested": {"en": "Urgent: clinician review requested", "fr": "Urgent : examen par un clinicien demandé", "ar": "عاجل: طلب مراجعة من الطبيب"},
    "risk_critical": {"en": "Urgent: risk is now critical", "fr": "Urgent : le risque est désormais critique", "ar": "عاجل: أصبح الخطر حرجًا"},
    "glucose_low": {"en": "Urgent: very low glucose reading", "fr": "Urgent : glycémie très basse", "ar": "عاجل: قراءة سكر منخفضة جدًا"},
    "digest": {"en": "Daily care summary", "fr": "Résumé quotidien des soins", "ar": "ملخص الرعاية اليومي"},
    "visit_booked": {"en": "A visit was booked", "fr": "Une consultation a été réservée", "ar": "تم حجز موعد"},
    "visit_cancelled": {"en": "A visit was cancelled", "fr": "Une consultation a été annulée", "ar": "تم إلغاء موعد"},
    "family_update": {"en": "New family update", "fr": "Nouvelle mise à jour de la famille", "ar": "تحديث جديد من العائلة"},
}

# fr and ar are a draft for native review.
TEXT = {
    "body": {"en": "You have a new message in Sanadi. Sign in to read it.", "fr": "Vous avez un nouveau message dans Sanadi. Connectez-vous pour le lire.", "ar": "لديك رسالة جديدة في Sanadi. سجّل الدخول لقراءتها."},
    "unsubscribe_line": {"en": "Turn off these emails:", "fr": "Désactiver ces e-mails :", "ar": "إيقاف هذه الرسائل:"},
    "page_button": {"en": "Turn off email", "fr": "Désactiver les e-mails", "ar": "إيقاف البريد الإلكتروني"},
    "page_done": {"en": "Email notifications are off.", "fr": "Les notifications par e-mail sont désactivées.", "ar": "تم إيقاف إشعارات البريد الإلكتروني."},
    "page_doctor_note": {"en": "Crisis and review-request emails are always sent.", "fr": "Les e-mails de crise et de demande d'examen sont toujours envoyés.", "ar": "تُرسل دائمًا رسائل الأزمات وطلبات المراجعة."},
    "page_invalid": {"en": "This link is not valid.", "fr": "Ce lien n'est pas valide.", "ar": "هذا الرابط غير صالح."},
}


def message_id() -> str:
    # Django's default Message-ID uses the host FQDN, which can be malformed; use the sender's domain.
    domain = parseaddr(settings.DEFAULT_FROM_EMAIL)[1].rpartition("@")[2] or "localhost"
    return make_msgid(domain=domain)


def build_message(row) -> EmailMessage:
    lang = row.language
    title = TITLES[row.title_key][lang]
    link = f"{settings.FRONTEND_PUBLIC_URL}/{lang}/{row.link_path or PATHS[row.audience]}"
    unsub = unsubscribe_url(row.recipient_id)
    body = "\n".join([title, TEXT["body"][lang], link, "", f'{TEXT["unsubscribe_line"][lang]} {unsub}'])
    return EmailMessage(
        f"Sanadi: {title}",
        body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[row.recipient.email],
        headers={"Message-ID": message_id(), "List-Unsubscribe": f"<{unsub}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"},
    )
