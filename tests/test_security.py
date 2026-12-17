from datetime import datetime, timedelta, timezone
from hashlib import sha256

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.exceptions import InvalidTokenError

from api.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    is_sha256_hash,
    verify_password,
)
from spider.config.settings import Settings


def test_is_sha256_hash():
    digest = sha256(b"example").hexdigest()
    assert is_sha256_hash(digest)
    assert not is_sha256_hash("not-a-hash")


def test_hash_password_accepts_sha256_input():
    digest = sha256(b"shared-secret").hexdigest()
    hashed = hash_password(digest)
    assert verify_password(digest, hashed)


def test_hash_password_accepts_plain_input():
    plain = "PlainPassword123"
    hashed = hash_password(plain)
    assert verify_password(plain, hashed)


@pytest.fixture
def jwt_settings():
    return Settings(_env_file=None, jwt_algorithm="HS256", jwt_secret_key="x" * 64)


def test_access_token_preserves_claims_and_expiration(jwt_settings):
    data = {"sub": "test-user", "username": "test-account"}
    start = datetime.now(timezone.utc)
    ttl = timedelta(minutes=5)
    token = create_access_token(data, jwt_settings, expires_delta=ttl)
    end = datetime.now(timezone.utc)

    assert jwt.get_unverified_header(token)["alg"] == "HS256"
    decoded = decode_access_token(token, jwt_settings)
    expires = decoded.pop("exp")
    assert int((start + ttl).timestamp()) <= expires <= int((end + ttl).timestamp())
    assert decoded == data == {"sub": "test-user", "username": "test-account"}


def test_access_token_with_configured_rsa_signing_key(jwt_settings):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    settings = jwt_settings.model_copy(
        update={"jwt_algorithm": "RS256", "jwt_secret_key": pem},
    )
    token = create_access_token({"sub": "test-user"}, settings)
    assert jwt.get_unverified_header(token)["alg"] == "RS256"
    assert decode_access_token(token, settings)["sub"] == "test-user"


@pytest.mark.parametrize(
    ("algorithm", "key_override", "claim_override"),
    [
        pytest.param("HS384", None, {}, id="different-algorithm"),
        pytest.param("HS256", "y" * 64, {}, id="different-key"),
        pytest.param("HS256", None, {"exp": 0}, id="expired"),
        pytest.param("HS256", None, {"exp": None}, id="missing-expiration"),
        pytest.param("HS256", None, {"sub": None}, id="missing-subject"),
        pytest.param("HS256", None, {"sub": 123}, id="non-string-subject"),
    ],
)
def test_decode_rejects_invalid_access_token(
    jwt_settings, algorithm, key_override, claim_override,
):
    claims = {
        "sub": "test-user",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
    }
    claims.update(claim_override)
    token = jwt.encode(
        {key: value for key, value in claims.items() if value is not None},
        key_override or jwt_settings.jwt_secret_key,
        algorithm=algorithm,
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(token, jwt_settings)

