"""Repository behaviour the WhatsApp Cloud path relies on, against both implementations."""
import os
from datetime import UTC, datetime, timedelta

import pytest

from funneltrace.db import apply_migrations
from funneltrace.intake import normalize_web_form, normalize_whatsapp
from funneltrace.repository import InMemoryLeadRepository, PgLeadRepository

TEST_DB = os.environ.get("FUNNELTRACE_TEST_DATABASE_URL")


@pytest.fixture(
    params=["memory", pytest.param("postgres", marks=[pytest.mark.db])],
)
def repo(request):
    if request.param == "memory":
        return InMemoryLeadRepository()
    if not TEST_DB:
        pytest.skip("FUNNELTRACE_TEST_DATABASE_URL not set")
    import psycopg

    with psycopg.connect(TEST_DB, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    apply_migrations(TEST_DB)
    return PgLeadRepository(TEST_DB)


def chat(external_id=None, text="hi"):
    return normalize_whatsapp(
        {"from": "14155550142", "profile_name": "Sarah M", "text": text}, external_id=external_id
    )


def test_a_stored_whatsapp_message_id_is_remembered(repo):
    assert not repo.seen_external_id("wamid.A")
    repo.add_lead(chat("wamid.A"))
    assert repo.seen_external_id("wamid.A")
    assert not repo.seen_external_id("wamid.B")


def test_messages_without_an_id_never_collide(repo):
    repo.add_lead(chat())
    repo.add_lead(chat())
    assert not repo.seen_external_id("")


def test_the_last_inbound_time_is_per_channel(repo):
    form = repo.add_lead(
        normalize_web_form({"name": "Sarah M", "phone": "14155550142", "message": "form"})
    )
    assert repo.last_inbound_at(form.lead_id, "whatsapp") is None
    before = datetime.now(UTC) - timedelta(seconds=5)
    stored = repo.add_lead(chat("wamid.C"))
    assert stored.lead_id == form.lead_id  # same phone: merged
    at = repo.last_inbound_at(stored.lead_id, "whatsapp")
    assert at is not None and before <= at <= datetime.now(UTC) + timedelta(seconds=5)
    assert repo.last_inbound_at(stored.lead_id, "web_form") is not None
