"""Rest alerts: Web Push encryption and signing (app/utils/webpush.py) and the
waiting alerts (app/routes/rest_alert.py)."""
import asyncio
import json

import httpx
import pytest
import pytest_asyncio
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from app.routes import rest_alert
from app.utils import webpush

# RFC 8291, appendix A.
UA_PUBLIC = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
SALT = "DGv6ra1nlYgDCS1FRnbzlw"
RFC_BODY = (
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6Tlz"
    "AC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
)
APPLE = "https://web.push.apple.com/abc"


def test_encryption_matches_the_rfc_example():
    key = ec.derive_private_key(int.from_bytes(webpush.unb64(AS_PRIVATE), "big"), ec.SECP256R1())
    body = webpush.encrypt(b"When I grow up, I want to be a watermelon", UA_PUBLIC, AUTH,
                           _key=key, _salt=webpush.unb64(SALT))
    assert webpush.b64(body) == RFC_BODY


def test_authorization_is_signed_for_the_push_service_and_reused():
    header = webpush._authorization(APPLE)
    token, key = header.removeprefix("vapid t=").split(", k=")
    assert key == webpush.public_key()
    signed, sig = token.rsplit(".", 1)
    raw = webpush.unb64(sig)
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), webpush.unb64(key))
    public.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
                  signed.encode(), ec.ECDSA(hashes.SHA256()))
    claims = json.loads(webpush.unb64(signed.split(".")[1]))
    assert claims["aud"] == "https://web.push.apple.com"
    assert claims["sub"].startswith("https://")
    assert webpush._authorization("https://web.push.apple.com/other") == header


def test_the_key_follows_app_secret(monkeypatch):
    before = webpush.public_key()
    assert webpush.public_key() == before
    monkeypatch.setenv("APP_SECRET", "z" * 40)
    assert webpush.public_key() != before


@pytest.mark.parametrize("url,ok", [
    (APPLE, True),
    ("https://fcm.googleapis.com/fcm/send/x", True),
    ("https://updates.push.services.mozilla.com/wpush/v2/x", True),
    ("http://web.push.apple.com/abc", False),
    ("https://192.168.1.1/x", False),
    ("https://push.apple.com.evil.example/x", False),
    ("https://web.push.apple.com@evil.example/x", False),
    ("https://web.push.apple.com:8443/x", False),
    ("https://web.push.apple.com:bad/x", False),
])
def test_only_real_push_services(url, ok):
    assert webpush.allowed_endpoint(url) is ok


@pytest_asyncio.fixture
async def pushes():
    """The requests that reached the push service; `.status` is what it answers."""
    class Sent(list):
        status = 201
    sent = Sent()

    def answer(request):
        sent.append(request)
        return httpx.Response(sent.status)
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as c:
        rest_alert.cancel_all()
        rest_alert.set_http_client(c)
        yield sent
        rest_alert.cancel_all()
        rest_alert.set_http_client(None)


def alert(seq=1, seconds=0.0, **over):
    return {"endpoint": APPLE, "p256dh": UA_PUBLIC, "auth": AUTH, "key": webpush.public_key(),
            "seq": seq, "seconds": seconds, "title": "Rest over", "body": "Next set: Bench Press",
            "path": "/workouts/1", **over}


async def test_alert_is_sent_when_the_rest_ends(client, pushes):
    assert (await client.post("/api/rest-alert", json=alert(seconds=0.1))).status_code == 202
    assert not pushes
    await asyncio.sleep(0.25)
    assert len(pushes) == 1
    req = pushes[0]
    assert str(req.url) == APPLE
    assert req.headers["TTL"] == "60" and req.headers["Urgency"] == "high"
    assert req.headers["Content-Encoding"] == "aes128gcm"
    assert b"Bench" not in req.content
    assert not rest_alert._waiting


async def test_a_change_replaces_the_alert_and_skip_cancels_it(client, pushes):
    await client.post("/api/rest-alert", json=alert(seq=1, seconds=0.1))
    await client.post("/api/rest-alert", json=alert(seq=2, seconds=0.2))
    await asyncio.sleep(0.4)
    assert len(pushes) == 1
    await client.post("/api/rest-alert", json=alert(seq=3, seconds=0.1))
    r = await client.post("/api/rest-alert/cancel", json={"endpoint": APPLE, "seq": 4})
    assert r.status_code == 204
    await asyncio.sleep(0.2)
    assert len(pushes) == 1


async def test_a_late_request_does_not_undo_a_newer_one(client, pushes):
    await client.post("/api/rest-alert/cancel", json={"endpoint": APPLE, "seq": 5})
    r = await client.post("/api/rest-alert", json=alert(seq=4))
    assert r.json()["status"] == "superseded"
    await asyncio.sleep(0.05)
    assert not pushes


async def test_users_cannot_cancel_each_other(client, user_b_client, pushes):
    await client.post("/api/rest-alert", json=alert(seq=1, seconds=0.1))
    await user_b_client.post("/api/rest-alert/cancel", json={"endpoint": APPLE, "seq": 9})
    await asyncio.sleep(0.25)
    assert len(pushes) == 1


async def test_dead_subscription_is_reported(client, pushes):
    pushes.status = 410
    await client.post("/api/rest-alert", json=alert(seq=1))
    await asyncio.sleep(0.05)
    assert (await client.post("/api/rest-alert", json=alert(seq=2))).status_code == 410
    # Subscribed under another server key (APP_SECRET changed): same answer.
    other = alert(seq=1, endpoint=APPLE + "2", key="old")
    assert (await client.post("/api/rest-alert", json=other)).status_code == 410


@pytest.mark.parametrize("over", [
    {"endpoint": "https://192.168.1.1/x"}, {"path": "//evil.example"}, {"path": "https://evil.example"},
    {"seconds": 5000}, {"p256dh": "AAAA"}, {"auth": "!"}, {"p256dh": "é"},
])
async def test_bad_requests_are_refused(client, pushes, over):
    assert (await client.post("/api/rest-alert", json=alert(**over))).status_code == 422


async def test_a_user_has_a_limited_number_waiting(client, pushes):
    for i in range(rest_alert.MAX_PER_USER + 3):
        await client.post("/api/rest-alert", json=alert(seconds=60, endpoint=f"{APPLE}{i}"))
    assert len(rest_alert._waiting) == rest_alert.MAX_PER_USER


async def test_needs_sign_in(anon_client, pushes):
    assert (await anon_client.get("/api/rest-alert/key")).status_code == 302
    assert (await anon_client.post("/api/rest-alert", json=alert())).status_code == 302
