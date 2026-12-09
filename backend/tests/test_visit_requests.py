"""U08 — "Agendar visita": a visit request rides on the help form's plumbing.

Public like the help form, so the same questions matter: what it refuses,
what it never echoes, that a bot learns nothing, that the two emails go to
the right people in the right language, and that the operator's inbox shows
the request without knowing visits exist.
"""

import uuid

import pytest
from app.config import settings
from app.models.support import SupportCategory, SupportRequest, SupportStatus
from sqlalchemy import func, select

URL = "/api/v1/support/visit-requests"
HELP_URL = "/api/v1/support/requests"
ADMIN_URL = "/api/v1/admin/support/requests"
CONTEXT = {
    "page_url": "http://localhost:3000/agendar-visita",
    "viewport": "390x844",
    "user_agent": "Mozilla/5.0 (test)",
    "app_version": "abc1234",
    "timestamp": "2026-12-08T10:00:00Z",
}


def _body(**overrides) -> dict:
    return {
        "name": "Ana Silva",
        "email": "ana@example.com",
        "phone": "+351 912 345 678",
        "profession": "Psicóloga clínica",
        "preferred_days": ["monday", "wednesday"],
        "preferred_times": ["morning"],
        "message": "Gostava de ver a sala maior.",
        "consent": True,
        "locale": "pt",
        "context": CONTEXT,
        **overrides,
    }


async def _count(db_session) -> int:
    return await db_session.scalar(select(func.count()).select_from(SupportRequest))


class TestVisitor:
    async def test_the_request_is_stored_as_an_inbox_row_and_answered_with_a_reference(
        self, client, emails, db_session
    ):
        resp = await client.post(URL, json=_body())
        assert resp.status_code == 201, resp.text
        receipt = resp.json()["request"]
        assert set(receipt) == {"id", "reference", "status", "created_at"}
        assert receipt["status"] == "new"
        assert receipt["reference"] == uuid.UUID(receipt["id"]).hex[:8].upper()

        row = (await db_session.execute(select(SupportRequest))).scalar_one()
        assert row.category is SupportCategory.other
        assert row.status is SupportStatus.new
        assert row.contact_email == "ana@example.com"
        assert (row.user_id, row.booking_id) == (None, None)
        # The message is the readable summary the inbox shows as it is…
        assert row.message.startswith("Pedido de visita\n")
        for line in (
            "Nome: Ana Silva",
            "Telefone: +351 912 345 678",
            "Profissão / área de atuação: Psicóloga clínica",
            "Dias preferidos: segunda-feira, quarta-feira",
            "Período preferido: Manhã (08:00\N{EN DASH}12:00)",
            "Idioma: Português",
            "Mensagem:\nGostava de ver a sala maior.",
        ):
            assert line in row.message
        # …and the answers are kept structured next to the browser context.
        assert row.context["kind"] == "visit"
        assert row.context["page_url"] == CONTEXT["page_url"]
        visit = row.context["visit"]
        assert visit["name"] == "Ana Silva"
        assert visit["phone"] == "+351 912 345 678"
        assert visit["profession"] == "Psicóloga clínica"
        assert visit["preferred_days"] == ["monday", "wednesday"]
        assert visit["preferred_times"] == ["morning"]
        assert visit["locale"] == "pt"
        assert visit["consent_at"]

    async def test_the_inbox_is_told_everything_and_can_just_hit_reply(self, client, emails):
        resp = await client.post(URL, json=_body())
        receipt = resp.json()["request"]
        inbox = emails.sent[0]
        assert inbox.to == settings.SUPPORT_INBOX_EMAIL
        assert inbox.reply_to == "ana@example.com"
        assert inbox.subject == f"[Visita] Ana Silva — #{receipt['reference']}"
        for expected in (
            "Nome: Ana Silva",
            "Email: ana@example.com",
            "Telefone: +351 912 345 678",
            "Profissão / área de atuação: Psicóloga clínica",
            "Dias preferidos: segunda-feira, quarta-feira",
            "Idioma: Português",
            "Gostava de ver a sala maior.",
            f"http://localhost:3000/admin/support/{receipt['id']}",
        ):
            assert expected in inbox.text_body
        assert f'href="http://localhost:3000/admin/support/{receipt["id"]}"' in inbox.html_body

    async def test_the_visitor_gets_a_confirmation_in_portuguese(self, client, emails):
        resp = await client.post(URL, json=_body())
        reference = resp.json()["request"]["reference"]
        copy = emails.sent[1]
        assert copy.to == "ana@example.com"
        assert copy.reply_to == settings.SUPPORT_INBOX_EMAIL
        assert copy.subject == f"[FlowSpace] Recebemos o seu pedido de visita #{reference}"
        assert "Olá Ana Silva," in copy.text_body
        assert "Dias preferidos: segunda-feira, quarta-feira" in copy.text_body
        assert "As visitas são feitas por marcação." in copy.text_body
        assert "A primeira reserva requer um contrato" in copy.text_body
        assert "A equipa FlowSpace" in copy.text_body
        # The phone and the profession are the inbox's business, not repeated here.
        assert "912 345 678" not in copy.text_body

    async def test_the_visitor_gets_a_confirmation_in_english_when_the_page_was_english(
        self, client, emails
    ):
        resp = await client.post(
            URL, json=_body(locale="en", preferred_days=["saturday"], preferred_times=[])
        )
        reference = resp.json()["request"]["reference"]
        inbox, copy = emails.sent
        assert copy.subject == f"[FlowSpace] We received your visit request #{reference}"
        assert "Hello Ana Silva," in copy.text_body
        assert "Preferred days: Saturday" in copy.text_body
        assert "Preferred time of day: no preference" in copy.text_body
        assert "Your first reservation requires a contract" in copy.text_body
        assert "The FlowSpace team" in copy.text_body
        assert "A equipa FlowSpace" not in copy.text_body
        # The operator's copy stays Portuguese and says which language to answer in.
        assert "Dias preferidos: sábado" in inbox.text_body
        assert "Período preferido: sem preferência" in inbox.text_body
        assert "Idioma: Inglês" in inbox.text_body

    async def test_days_times_and_message_are_optional(self, client, emails, db_session):
        body = _body()
        for key in ("preferred_days", "preferred_times", "message", "locale", "context"):
            del body[key]
        resp = await client.post(URL, json=body)
        assert resp.status_code == 201, resp.text
        row = (await db_session.execute(select(SupportRequest))).scalar_one()
        assert "Dias preferidos: sem preferência" in row.message
        assert "Mensagem:" not in row.message
        assert row.context["visit"]["locale"] == "pt"

    async def test_nothing_is_echoed_back_and_everything_is_escaped_in_the_emails(
        self, client, emails
    ):
        hostile = "<img src=x onerror=alert(1)>"
        resp = await client.post(URL, json=_body(name=hostile, profession=hostile, message=hostile))
        assert resp.status_code == 201, resp.text
        assert "onerror" not in resp.text
        for mail in emails.sent:
            assert hostile not in mail.html_body
            assert "&lt;img src=x onerror=alert(1)&gt;" in mail.html_body

    @pytest.mark.parametrize(
        "overrides",
        [
            {"name": ""},
            {"name": "A"},
            {"name": "x" * 121},
            {"name": "Ana\nBcc: someone@example.com"},
            {"email": "nope"},
            {"phone": ""},
            {"phone": "12345"},
            {"phone": "liga-me"},
            {"phone": "+351 912 345 678 912 345 678"},
            {"profession": ""},
            {"profession": "x" * 121},
            {"preferred_days": ["someday"]},
            {"preferred_days": ["monday", "monday"]},
            {"preferred_times": ["night"]},
            {"preferred_times": ["morning", "morning"]},
            {"message": "x" * 2001},
            {"message": "a" + chr(0)},
            {"consent": False},
            {"locale": "fr"},
            {"context": {"page_url": "x" * 5000}},
        ],
    )
    async def test_bounds(self, client, emails, db_session, overrides):
        resp = await client.post(URL, json=_body(**overrides))
        assert resp.status_code == 422, resp.text
        assert await _count(db_session) == 0 and emails.sent == []

    @pytest.mark.parametrize("missing", ["name", "email", "phone", "profession", "consent"])
    async def test_the_required_fields_are_required(self, client, emails, db_session, missing):
        body = _body()
        del body[missing]
        resp = await client.post(URL, json=body)
        assert resp.status_code == 422, resp.text
        assert await _count(db_session) == 0 and emails.sent == []


class TestSignedInCustomer:
    async def test_the_account_address_is_used_and_the_request_joins_their_org(
        self, client, emails, db_session, auth_headers, test_user, test_member, test_org
    ):
        resp = await client.post(
            URL, json=_body(email="someone-else@example.com"), headers=auth_headers
        )
        assert resp.status_code == 201, resp.text
        row = (await db_session.execute(select(SupportRequest))).scalar_one()
        assert row.user_id == test_user.id
        assert row.contact_email == test_user.email
        assert row.org_id == test_org.id
        inbox, copy = emails.sent
        assert inbox.reply_to == test_user.email
        assert copy.to == test_user.email

    async def test_a_bad_token_is_401_not_a_silent_anonymous_request(
        self, client, emails, db_session
    ):
        resp = await client.post(URL, json=_body(), headers={"Authorization": "Bearer nonsense"})
        assert resp.status_code == 401, resp.text
        assert await _count(db_session) == 0


class TestAbuse:
    async def test_the_honeypot_looks_like_success_and_does_nothing(
        self, client, emails, db_session
    ):
        resp = await client.post(URL, json=_body(website="http://spam.example"))
        assert resp.status_code == 201, resp.text
        assert set(resp.json()["request"]) == {"id", "reference", "status", "created_at"}
        assert await _count(db_session) == 0
        assert emails.sent == []

    async def test_it_shares_the_help_forms_tight_budget(self, client, emails, db_session):
        assert settings.RATE_LIMIT_SUPPORT_MAX_REQUESTS == 5
        help_body = {
            "category": "other",
            "message": "Uma pergunta qualquer com mais de vinte caracteres.",
            "contact_email": "ana@example.com",
        }
        codes = [(await client.post(URL, json=_body())).status_code for _ in range(3)]
        codes += [(await client.post(HELP_URL, json=help_body)).status_code for _ in range(2)]
        codes += [(await client.post(URL, json=_body())).status_code for _ in range(2)]
        assert codes == [201] * 5 + [429] * 2
        assert await _count(db_session) == 5

    async def test_a_mail_failure_does_not_lose_the_request(
        self, client, emails, db_session, monkeypatch
    ):
        from app.email import EmailProviderError

        async def boom(_message):
            raise EmailProviderError("provider down")

        monkeypatch.setattr(emails, "send", boom)
        resp = await client.post(URL, json=_body())
        assert resp.status_code == 201, resp.text
        assert await _count(db_session) == 1


class TestOperatorInbox:
    async def test_the_visit_is_in_the_organisations_inbox_with_its_answers(
        self, client, emails, admin_headers, test_org, monkeypatch
    ):
        # A visitor's request belongs to the deployment's enrollment organisation.
        monkeypatch.setattr(settings, "CUSTOMER_ENROLLMENT_ORG_SLUG", test_org.slug)
        sent = await client.post(URL, json=_body())
        assert sent.status_code == 201, sent.text
        request_id = sent.json()["request"]["id"]

        listing = await client.get(
            ADMIN_URL, params={"org_id": str(test_org.id)}, headers=admin_headers
        )
        assert listing.status_code == 200, listing.text
        [row] = listing.json()["requests"]
        assert row["id"] == request_id
        assert row["category"] == "other"
        assert row["contact_email"] == "ana@example.com"
        assert row["message"].startswith("Pedido de visita")
        assert row["context"]["kind"] == "visit"
        assert row["context"]["visit"]["preferred_days"] == ["monday", "wednesday"]

        detail = await client.get(
            f"{ADMIN_URL}/{request_id}", params={"org_id": str(test_org.id)}, headers=admin_headers
        )
        assert detail.status_code == 200, detail.text
        assert detail.json()["request"]["context"]["visit"]["phone"] == "+351 912 345 678"

    async def test_a_plain_member_cannot_read_the_inbox(
        self, client, emails, auth_headers, test_org, test_member, monkeypatch
    ):
        monkeypatch.setattr(settings, "CUSTOMER_ENROLLMENT_ORG_SLUG", test_org.slug)
        assert (await client.post(URL, json=_body())).status_code == 201
        # A plain member is not an admin of the organisation: 403, not the rows.
        resp = await client.get(
            ADMIN_URL, params={"org_id": str(test_org.id)}, headers=auth_headers
        )
        assert resp.status_code == 403, resp.text
