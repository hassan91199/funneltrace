import json

import httpx
import pytest

from scripts.send_test_lead import build_request, main


def test_a_web_form_lead_goes_to_the_web_form_webhook():
    url, body = build_request("http://api", "web_form", "Dana", "hello", email="d@x.co", phone="")
    assert url == "http://api/webhooks/web-form"
    assert body == {"name": "Dana", "email": "d@x.co", "phone": "", "message": "hello"}


def test_a_whatsapp_lead_uses_the_custom_payload_path_and_needs_a_number():
    url, body = build_request("http://api", "whatsapp", "Dana", "hello", phone="14155550100")
    assert url == "http://api/webhooks/whatsapp"
    assert body == {"from": "14155550100", "profile_name": "Dana", "text": "hello"}
    with pytest.raises(SystemExit):
        build_request("http://api", "whatsapp", "Dana", "hello", phone="")


def test_main_posts_and_prints_the_lead_id(monkeypatch, capsys):
    seen = {}

    def fake_post(url, json=None, timeout=None):
        seen["url"], seen["json"] = url, json
        return httpx.Response(201, json={"lead_id": "L1"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    argv = ["--api", "http://api", "--name", "Dana", "--email", "d@x.co", "hi"]
    main(argv)
    assert seen["url"] == "http://api/webhooks/web-form"
    assert json.loads(capsys.readouterr().out)["lead_id"] == "L1"
