"""Sending an alert to a phone or browser, with Web Push.

The message is locked with a key only that phone has (RFC 8291), so the push service that
passes it on, Apple's or Google's for most phones, can't read it. Every message is the same
length, so its size says nothing either. The server signs each one with its own key (RFC 8292).
"""
from __future__ import annotations

import base64
import json
import secrets
import threading
import time as clock
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from .sources import _PublicHTTPS

# The push services browsers use. The server won't send anywhere else.
SERVICES = ("fcm.googleapis.com", "jmt17.google.com", ".push.apple.com", ".push.services.mozilla.com", ".notify.windows.com")
LENGTH = 3000  # what every message is filled up to. The services allow 4096 with the wrapping.
KEEP = 4 * 3600  # seconds a service holds on to an alert for a phone that's off
_signed, _guard = {}, threading.Lock()


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _raw(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def new_key() -> str:
    return b64(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32, "big"))


def load_key(text: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(unb64(text), "big"), ec.SECP256R1())


def public_key(text: str) -> str:
    """The half of the server's key that browsers get."""
    return b64(_raw(load_key(text)))


def check(endpoint: str, p256dh: str, auth: str) -> None:
    """Raises ValueError unless these are a real push address and keys."""
    try:
        url = urlsplit(endpoint)
        good = (url.scheme == "https" and url.port in (None, 443) and not url.username and len(endpoint) <= 1000
                and endpoint.isascii() and endpoint.isprintable() and " " not in endpoint
                and any(url.hostname == s or s[0] == "." and url.hostname.endswith(s) for s in SERVICES))
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(p256dh))
        good = good and len(unb64(auth)) == 16
    except (ValueError, TypeError, AttributeError):
        good = False
    if not good:
        raise ValueError("This browser's alerts aren't a kind I can send to. Try Safari, Chrome, Edge or Firefox.")


def lock(message: bytes, p256dh: str, auth: str, length: int = LENGTH, salt: bytes | None = None, key=None) -> bytes:
    """`message` encrypted for one phone. `salt` and `key` are new each time, except in tests."""
    salt, key = salt or secrets.token_bytes(16), key or ec.generate_private_key(ec.SECP256R1())
    theirs, ours = unb64(p256dh), _raw(key)
    shared = key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))

    def derive(size, salt, info, secret):
        return HKDF(hashes.SHA256(), size, salt, info).derive(secret)

    secret = derive(32, unb64(auth), b"WebPush: info\0" + theirs + ours, shared)
    content_key = derive(16, salt, b"Content-Encoding: aes128gcm\0", secret)
    nonce = derive(12, salt, b"Content-Encoding: nonce\0", secret)
    sealed = AESGCM(content_key).encrypt(nonce, (message + b"\x02").ljust(length, b"\0"), None)
    return salt + (4096).to_bytes(4, "big") + bytes([len(ours)]) + ours + sealed


def signature(key: str, service: str, site: str) -> str:
    """Proof of which server is sending. Reused for hours, as Apple asks."""
    with _guard:
        made, header = _signed.get((key, service, site), (0, ""))
        if clock.time() - made > 6 * 3600:
            made = clock.time()
            parts = {"typ": "JWT", "alg": "ES256"}, {"aud": service, "exp": int(made) + 12 * 3600, "sub": site}
            text = ".".join(b64(json.dumps(p, separators=(",", ":")).encode()) for p in parts)
            r, s = decode_dss_signature(load_key(key).sign(text.encode(), ec.ECDSA(hashes.SHA256())))
            header = f"vapid t={text}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={public_key(key)}"
            _signed[key, service, site] = made, header
        return header


def post(url: str, body: bytes, headers: dict) -> int:
    """The push service's answer, as an HTTP status."""
    parts = urlsplit(url)
    connection = _PublicHTTPS(parts.hostname, timeout=10)
    try:
        connection.request("POST", parts.path + ("?" + parts.query if parts.query else ""), body, headers)
        return connection.getresponse().status
    finally:
        connection.close()


def send(key: str, phone: dict, message: dict) -> str:
    """`sent`, `gone` if that phone turned alerts off, `later` if it's worth another try, or `refused`."""
    body = lock(json.dumps(message, ensure_ascii=False).encode(), phone["p256dh"], phone["auth"])
    parts = urlsplit(phone["endpoint"])
    try:
        status = post(phone["endpoint"], body, {
            "Authorization": signature(key, f"https://{parts.hostname}", phone["site"]),
            "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
            "TTL": str(KEEP), "Urgency": "high",
        })
    except Exception as error:
        # Never the message itself: it can hold the phone's private address.
        print(f"carpeinkem: couldn't reach {parts.hostname} to send an alert: {type(error).__name__}")
        return "later"
    if 200 <= status < 300:
        return "sent"
    if status in (404, 410):
        return "gone"
    print(f"carpeinkem: {parts.hostname} answered {status} to an alert")
    return "later" if status == 429 or status >= 500 else "refused"
