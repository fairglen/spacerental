"""ACCESS_PIN_KEY shapes (B71).

The runbook's `openssl rand -base64 32` writes the standard base64 alphabet;
cryptography 51 refuses it where 50 read it, and a production deploy stopped
at boot. The same 32 bytes must keep working in every shape an operator may
have stored, and what was encrypted under one shape must decrypt under the
others — a key that reads as different bytes would strand every stored PIN.
"""

import base64

import pytest
from app import locks
from app.config import settings
from cryptography.fernet import Fernet

# Chosen so the two alphabets differ: these bytes encode to `-` and `_`
# (url-safe) or `+` and `/` (standard).
RAW = b"\xfb\xff\xfe" + bytes(range(29))
URLSAFE = base64.urlsafe_b64encode(RAW).decode()
STANDARD = base64.b64encode(RAW).decode()

SHAPES = {
    "url-safe": URLSAFE,
    "standard alphabet (openssl rand -base64 32)": STANDARD,
    "double quotes": f'"{STANDARD}"',
    "single quotes": f"'{URLSAFE}'",
    "no padding": URLSAFE.rstrip("="),
    "surplus padding": STANDARD + "=",
    "trailing newline": STANDARD + "\n",
}


def test_the_two_alphabets_really_differ():
    assert "-" in URLSAFE and "_" in URLSAFE
    assert "+" in STANDARD and "/" in STANDARD


@pytest.mark.parametrize("shape", SHAPES.values(), ids=SHAPES.keys())
def test_every_shape_is_the_same_key(shape, monkeypatch):
    assert locks.canonical_pin_key(shape) == URLSAFE.encode()

    # What the canonical key encrypted, the stored shape decrypts — and back.
    token = Fernet(URLSAFE.encode()).encrypt(b"345678").decode()
    monkeypatch.setattr(settings, "ACCESS_PIN_KEY", shape)
    assert locks.decrypt_pin(token) == "345678"
    assert Fernet(URLSAFE.encode()).decrypt(locks.encrypt_pin("901234").encode()) == b"901234"


@pytest.mark.parametrize(
    "bad",
    ["", "short", URLSAFE[:-5], URLSAFE + "AAAA", "!" * 44, "ç" * 44],
    ids=["empty", "short", "31 bytes", "35 bytes", "not base64", "not ascii"],
)
def test_anything_else_is_still_refused(bad):
    with pytest.raises(ValueError):
        locks.canonical_pin_key(bad)


def test_a_malformed_key_stops_a_nuki_deployment_at_boot(monkeypatch):
    monkeypatch.setattr(settings, "LOCK_PROVIDER", "nuki")
    monkeypatch.setattr(settings, "NUKI_API_TOKEN", "token")
    monkeypatch.setattr(settings, "NUKI_DEVICE_ID_MAP", '{"*": "123"}')
    monkeypatch.setattr(settings, "ACCESS_PIN_KEY", "not-a-key")
    with pytest.raises(locks.LockNotConfiguredError, match="ACCESS_PIN_KEY"):
        locks.validate_lock_settings()

    monkeypatch.setattr(settings, "ACCESS_PIN_KEY", STANDARD)
    locks.validate_lock_settings()
