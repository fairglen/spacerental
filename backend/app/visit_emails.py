"""The two emails of a visit request (U08), and the summary the inbox stores.

"Agendar visita" reuses the help form's plumbing (routers/support.py): one
row in `support_requests`, one mail to the support inbox with Reply-To the
visitor, one confirmation to the visitor with Reply-To the inbox. The
operator-facing texts are Portuguese like the rest of the panel; the
visitor's confirmation is written in the language the page was shown in.

The shell (`_branded`) and the Portuguese sign-off come from app/email.py, so
this mail follows whatever the other customer emails look like.
"""

import uuid
from html import escape

from app.config import BRAND_NAME, settings
from app.email import SIGN_OFF_HTML, SIGN_OFF_TEXT, EmailMessage, _branded

_DASH = "\N{EN DASH}"

DAY_LABELS = {
    "pt": {
        "monday": "segunda-feira",
        "tuesday": "terça-feira",
        "wednesday": "quarta-feira",
        "thursday": "quinta-feira",
        "friday": "sexta-feira",
        "saturday": "sábado",
        "sunday": "domingo",
    },
    "en": {
        "monday": "Monday",
        "tuesday": "Tuesday",
        "wednesday": "Wednesday",
        "thursday": "Thursday",
        "friday": "Friday",
        "saturday": "Saturday",
        "sunday": "Sunday",
    },
}
# The three parts of the day, inside the hours the space is open (08:00 to 22:00).
TIME_LABELS = {
    "pt": {
        "morning": f"Manhã (08:00{_DASH}12:00)",
        "afternoon": f"Tarde (12:00{_DASH}18:00)",
        "evening": f"Noite (18:00{_DASH}22:00)",
    },
    "en": {
        "morning": f"Morning (08:00{_DASH}12:00)",
        "afternoon": f"Afternoon (12:00{_DASH}18:00)",
        "evening": f"Evening (18:00{_DASH}22:00)",
    },
}
LANGUAGE_LABELS_PT = {"pt": "Português", "en": "Inglês"}
NO_PREFERENCE = {"pt": "sem preferência", "en": "no preference"}

SIGN_OFF_TEXT_EN = f"See you soon,\nThe {BRAND_NAME} team\n"
SIGN_OFF_HTML_EN = f"<p>See you soon,<br />The {escape(BRAND_NAME)} team</p>"


def _listed(values: list[str], labels: dict[str, str], locale: str) -> str:
    return ", ".join(labels[str(v)] for v in values) if values else NO_PREFERENCE[locale]


def visit_summary(
    *,
    name: str,
    phone: str,
    profession: str,
    days: list[str],
    times: list[str],
    message: str,
    locale: str,
) -> str:
    """What the inbox row carries as its message: every answer, readable in
    the admin list and detail without the panel knowing about visits."""
    lines = [
        "Pedido de visita",
        "",
        f"Nome: {name}",
        f"Telefone: {phone}",
        f"Profissão / área de atuação: {profession}",
        f"Dias preferidos: {_listed(days, DAY_LABELS['pt'], 'pt')}",
        f"Período preferido: {_listed(times, TIME_LABELS['pt'], 'pt')}",
        f"Idioma: {LANGUAGE_LABELS_PT[locale]}",
    ]
    if message:
        lines += ["", "Mensagem:", message]
    return "\n".join(lines)


def visit_request_email(
    *,
    request_id: uuid.UUID,
    name: str,
    email: str,
    phone: str,
    profession: str,
    days: list[str],
    times: list[str],
    message: str,
    locale: str,
    context: dict,
) -> EmailMessage:
    """The inbox's copy. Reply-To is the visitor, so answering is hitting
    reply. Every value came from a public form: the HTML part escapes all."""
    reference = request_id.hex[:8].upper()
    facts = [
        ("Referência", f"#{reference}"),
        ("Nome", name),
        ("Email", email),
        ("Telefone", phone),
        ("Profissão / área de atuação", profession),
        ("Dias preferidos", _listed(days, DAY_LABELS["pt"], "pt")),
        ("Período preferido", _listed(times, TIME_LABELS["pt"], "pt")),
        ("Idioma", LANGUAGE_LABELS_PT[locale]),
        ("Página", context.get("page_url", "—")),
        ("Enviado às", context.get("timestamp", "—")),
    ]
    admin_url = f"{settings.FRONTEND_URL}/admin/support/{request_id}"
    message_text = f"Mensagem:\n{message}\n\n" if message else ""
    message_html = (
        f'<p>Mensagem:</p><blockquote style="white-space:pre-wrap">{escape(message)}</blockquote>'
        if message
        else ""
    )
    text_body = (
        f"Novo pedido de visita #{reference}\n\n"
        + "\n".join(f"{label}: {value}" for label, value in facts)
        + f"\n\n{message_text}"
        + f"Abrir no painel: {admin_url}\n"
        + "Responda a este email para combinar a visita.\n"
    )
    html_body = (
        f"<p>Novo pedido de visita <strong>#{escape(reference)}</strong></p>"
        "<ul>"
        + "".join(f"<li><strong>{escape(n)}:</strong> {escape(str(v))}</li>" for n, v in facts)
        + "</ul>"
        + message_html
        + f'<p><a href="{escape(admin_url)}">Abrir no painel</a></p>'
        "<p>Responda a este email para combinar a visita.</p>"
    )
    return EmailMessage(
        to=settings.SUPPORT_INBOX_EMAIL,
        subject=f"[Visita] {name} — #{reference}",
        html_body=_branded(html_body),
        text_body=text_body,
        reply_to=email,
    )


_COPY = {
    "pt": {
        "subject": "[{brand}] Recebemos o seu pedido de visita #{reference}",
        "greeting": "Olá {name},",
        "lead": (
            "Obrigado pelo seu interesse no {brand}. Recebemos o seu pedido de visita "
            "#{reference} e entramos em contacto, por email ou telefone, para combinar o "
            "dia e a hora."
        ),
        "summary": "O que nos indicou:",
        "days": "Dias preferidos",
        "times": "Período preferido",
        "message": "A sua mensagem",
        "contract": (
            "As visitas são feitas por marcação. A primeira reserva requer um contrato, "
            "que tratamos consigo durante a visita ou logo a seguir."
        ),
        "reply": "Se quiser acrescentar algo, responda a este email.",
        "sign_off_text": SIGN_OFF_TEXT,
        "sign_off_html": SIGN_OFF_HTML,
    },
    "en": {
        "subject": "[{brand}] We received your visit request #{reference}",
        "greeting": "Hello {name},",
        "lead": (
            "Thank you for your interest in {brand}. We received your visit request "
            "#{reference} and will get in touch, by email or phone, to agree a day and time."
        ),
        "summary": "What you told us:",
        "days": "Preferred days",
        "times": "Preferred time of day",
        "message": "Your message",
        "contract": (
            "Visits are by appointment. Your first reservation requires a contract, "
            "which we arrange with you at or after the visit."
        ),
        "reply": "If you would like to add anything, just reply to this email.",
        "sign_off_text": SIGN_OFF_TEXT_EN,
        "sign_off_html": SIGN_OFF_HTML_EN,
    },
}


def visit_request_received_email(
    *,
    to: str,
    reference: str,
    name: str,
    days: list[str],
    times: list[str],
    message: str,
    locale: str,
) -> EmailMessage:
    """The visitor's confirmation, in the language of the page they used:
    what happens next, what they asked for (escaped), and the contract note.
    Reply-To is the inbox, so an answer lands next to the request."""
    copy = _COPY[locale]
    days_text = _listed(days, DAY_LABELS[locale], locale)
    times_text = _listed(times, TIME_LABELS[locale], locale)
    lead = copy["lead"].format(brand=BRAND_NAME, reference=reference)
    greeting = copy["greeting"].format(name=name)
    message_text = f"{copy['message']}:\n{message}\n\n" if message else ""
    message_html = (
        f"<p>{escape(copy['message'])}:</p>"
        f'<blockquote style="white-space:pre-wrap">{escape(message)}</blockquote>'
        if message
        else ""
    )
    text_body = (
        f"{greeting}\n\n"
        f"{lead}\n\n"
        f"{copy['summary']}\n"
        f"{copy['days']}: {days_text}\n"
        f"{copy['times']}: {times_text}\n\n"
        f"{message_text}"
        f"{copy['contract']}\n\n"
        f"{copy['reply']}\n\n"
        f"{copy['sign_off_text']}"
    )
    html_body = (
        f"<p>{escape(greeting)}</p>"
        f"<p>{escape(lead)}</p>"
        f"<p>{escape(copy['summary'])}</p>"
        "<ul>"
        f"<li><strong>{escape(copy['days'])}:</strong> {escape(days_text)}</li>"
        f"<li><strong>{escape(copy['times'])}:</strong> {escape(times_text)}</li>"
        "</ul>"
        f"{message_html}"
        f"<p>{escape(copy['contract'])}</p>"
        f"<p>{escape(copy['reply'])}</p>"
        f"{copy['sign_off_html']}"
    )
    return EmailMessage(
        to=to,
        subject=copy["subject"].format(brand=BRAND_NAME, reference=reference),
        html_body=_branded(html_body),
        text_body=text_body,
        reply_to=settings.SUPPORT_INBOX_EMAIL,
    )
