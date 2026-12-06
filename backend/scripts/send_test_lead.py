"""Developer-only: post one made-up lead to a running API. Not part of any UI build.

    python -m scripts.send_test_lead --name Dana --email dana@example.com "My furnace died"
    python -m scripts.send_test_lead --channel whatsapp --phone 14155550100 --name Dana "Hi"

WhatsApp here uses the internal payload path, not Meta's; it never sends anything to Meta.
"""
import argparse
import json
import sys

import httpx


def build_request(api, channel, name, message, email="", phone=""):
    if channel == "web_form":
        return f"{api}/webhooks/web-form", {
            "name": name,
            "email": email,
            "phone": phone,
            "message": message,
        }
    if not phone:
        raise SystemExit("--phone is required for a whatsapp lead")
    return f"{api}/webhooks/whatsapp", {"from": phone, "profile_name": name, "text": message}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("message")
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--channel", choices=["web_form", "whatsapp"], default="web_form")
    parser.add_argument("--name", default="Test Lead")
    parser.add_argument("--email", default="")
    parser.add_argument("--phone", default="")
    args = parser.parse_args(argv)
    url, body = build_request(
        args.api.rstrip("/"), args.channel, args.name, args.message, args.email, args.phone
    )
    response = httpx.post(url, json=body, timeout=60)
    response.raise_for_status()
    print(json.dumps(response.json(), indent=2))


if __name__ == "__main__":
    sys.exit(main())
