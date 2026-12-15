"""The client-side SCRAM verifier used for the hive_ms role (bigdata/metastore_db.py).

The end-to-end proof is a real login (done when the role is bootstrapped); these tests
pin the format and the RFC 5802 derivation so a refactor cannot silently break it.
"""
import base64
import hashlib
import hmac
import re

import pytest

from bigdata.metastore_db import bootstrap, scram_verifier

FORMAT = re.compile(r"^SCRAM-SHA-256\$4096:[A-Za-z0-9+/=]{24}\$[A-Za-z0-9+/=]{44}:[A-Za-z0-9+/=]{44}$")


def test_format_matches_what_postgresql_stores():
    assert FORMAT.match(scram_verifier("x" * 40))


def test_derivation_follows_rfc5802():
    salt = bytes(range(16))
    v = scram_verifier("correct horse battery staple", salt=salt, iterations=4096)
    _, rest = v.split("$", 1)
    iters, salt_b64, keys = rest.split(":", 1)[0], rest.split(":", 1)[1].split("$")[0], rest.split("$")[1]
    stored_b64, server_b64 = keys.split(":")
    salted = hashlib.pbkdf2_hmac("sha256", b"correct horse battery staple", salt, 4096)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    assert iters == "4096"
    assert base64.b64decode(salt_b64) == salt
    assert base64.b64decode(stored_b64) == hashlib.sha256(client_key).digest()
    assert base64.b64decode(server_b64) == hmac.new(salted, b"Server Key", hashlib.sha256).digest()


def test_salt_is_random_per_call():
    assert scram_verifier("y" * 40) != scram_verifier("y" * 40)


def test_short_password_rejected_before_connecting():
    with pytest.raises(ValueError):
        bootstrap("short", superuser_password="unused", port=1)
