"""Web Push: an encrypted notification to one phone or browser (RFC 8030, 8188, 8291, 8292).

Nothing to set up and nothing stored: the server's signing key (VAPID) is derived
from APP_SECRET, and the browser hands over its push address with each request
(app/routes/rest_alert.py). A new APP_SECRET means a new key, and phones have to
turn alerts on again.

Apple, Google and Mozilla only relay the message; the text is encrypted for the
browser that asked. `cryptography` does the crypto, this file only lays out the bytes.
"""
import base64
import json
import os
import time
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

# The push services browsers really use. The address comes from the client, so
# anything else is refused: the server must not post to hosts a user picks.
_HOSTS = {"fcm.googleapis.com", "updates.push.services.mozilla.com"}
_HOST_SUFFIXES = (".push.apple.com", ".push.services.mozilla.com", ".notify.windows.com")

# Push services want a contact for the sender. The project's address, not the user's.
_CONTACT = "https://github.com/Storm-Raider/Fitness-Tracker"
_P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_RECORD_SIZE = 4096
_JWT_LIFE = 12 * 3600             # services accept up to 24 h

_jwts: dict[tuple[str, str], tuple[str, float]] = {}   # (service, key) -> (token, expires)


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text.rstrip("=") + "=" * (-len(text.rstrip("=")) % 4))


def _hkdf(secret: bytes, salt: bytes | None, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)


def _raw(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def _server_key() -> ec.EllipticCurvePrivateKey:
    seed = _hkdf(os.environ["APP_SECRET"].encode(), None, b"zenkai web push key v1", 48)
    return ec.derive_private_key(int.from_bytes(seed, "big") % (_P256_ORDER - 1) + 1, ec.SECP256R1())


def public_key() -> str:
    """The key a browser subscribes with (applicationServerKey)."""
    return b64(_raw(_server_key().public_key()))


def allowed_endpoint(url: str) -> bool:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    host = parts.hostname or ""
    return (parts.scheme == "https" and port in (None, 443) and "@" not in parts.netloc
            and (host in _HOSTS or host.endswith(_HOST_SUFFIXES)))


def encrypt(plaintext: bytes, p256dh: str, auth: str, *,
            _key: ec.EllipticCurvePrivateKey | None = None, _salt: bytes | None = None) -> bytes:
    """The aes128gcm body only that browser can read. Raises ValueError on a bad key."""
    ua_public = unb64(p256dh)
    secret = unb64(auth)
    if len(secret) != 16:
        raise ValueError("auth secret must be 16 bytes")
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    key = _key or ec.generate_private_key(ec.SECP256R1())
    salt = _salt or os.urandom(16)
    as_public = _raw(key.public_key())
    ikm = _hkdf(key.exchange(ec.ECDH(), ua_key), secret,
                b"WebPush: info\0" + ua_public + as_public, 32)
    cek = _hkdf(ikm, salt, b"Content-Encoding: aes128gcm\0", 16)
    nonce = _hkdf(ikm, salt, b"Content-Encoding: nonce\0", 12)
    header = salt + _RECORD_SIZE.to_bytes(4, "big") + bytes([len(as_public)]) + as_public
    return header + AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)


def _authorization(endpoint: str) -> str:
    """Signed proof of who is sending. Kept for hours: Apple asks for at most one an hour."""
    origin = "https://" + (urlsplit(endpoint).hostname or "")
    public = public_key()
    token, expires = _jwts.get((origin, public), ("", 0.0))
    if expires < time.time() + 3600:
        expires = int(time.time()) + _JWT_LIFE
        signed = ".".join(b64(json.dumps(part, separators=(",", ":")).encode()) for part in (
            {"typ": "JWT", "alg": "ES256"},
            {"aud": origin, "exp": expires, "sub": _CONTACT},
        ))
        r, s = decode_dss_signature(_server_key().sign(signed.encode(), ec.ECDSA(hashes.SHA256())))
        token = f"{signed}.{b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))}"
        _jwts[(origin, public)] = (token, expires)
    return f"vapid t={token}, k={public}"


async def send(client: httpx.AsyncClient, endpoint: str, p256dh: str, auth: str,
               message: dict, *, ttl: int) -> int:
    """Send one notification now; returns the push service's status (201 = accepted,
    404/410 = that browser unsubscribed). `ttl`: seconds it is still worth delivering."""
    resp = await client.post(
        endpoint,
        content=encrypt(json.dumps(message).encode(), p256dh, auth),
        headers={
            "Authorization": _authorization(endpoint),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(ttl),
            "Urgency": "high",
        },
        timeout=10,
    )
    return resp.status_code
