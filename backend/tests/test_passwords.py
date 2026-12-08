from secrets import token_urlsafe

import pytest
from argon2 import PasswordHasher, Type, extract_parameters

from app.authentication.passwords import InvalidPassword, hash_password, verify_password


def test_hash_uses_argon2id_with_independent_random_salts() -> None:
    password = token_urlsafe(24)
    first = hash_password(password)
    second = hash_password(password)
    settings = extract_parameters(first)
    assert settings.type is Type.ID
    assert (settings.version, settings.memory_cost, settings.time_cost, settings.parallelism) == (
        19, 19_456, 2, 1
    )
    assert (settings.salt_len, settings.hash_len) == (16, 32)
    assert first.split("$")[4] != second.split("$")[4]
    assert password not in first and password not in second
    assert verify_password(password, first)
    assert verify_password(password, second)
    assert not verify_password(token_urlsafe(24), first)


@pytest.mark.parametrize("length", [0, 14, 129])
def test_rejects_out_of_bounds_new_password(length: int) -> None:
    with pytest.raises(InvalidPassword, match="15–128 characters"):
        hash_password(token_urlsafe(128)[:length])


@pytest.mark.parametrize("length", [15, 128])
def test_password_boundaries_count_unicode_characters_and_preserve_spaces(length: int) -> None:
    password = " " + "æ" * (length - 2) + " "
    stored_hash = hash_password(password)
    assert verify_password(password, stored_hash)
    assert not verify_password(password.strip(), stored_hash)
    assert not verify_password(password + "x", stored_hash)


@pytest.mark.parametrize("stored_hash", ["", "invalid", "$argon2id$", "$argon2id$æ", "$argon2i$"])
def test_malformed_hash_verification_fails_safely(stored_hash: str) -> None:
    assert not verify_password(token_urlsafe(24), stored_hash)


@pytest.mark.parametrize("record", ["missing", "malformed", "out-of-profile", "wrong-password"])
def test_login_uses_one_bounded_argon2_verification(
    monkeypatch: pytest.MonkeyPatch, record: str,
) -> None:
    candidate = token_urlsafe(24)
    dummy = hash_password(candidate)
    real = hash_password(token_urlsafe(24))
    stored = {
        "missing": None,
        "malformed": "$argon2id$broken",
        "out-of-profile": real.replace("m=19456", "m=19457"),
        "wrong-password": real,
    }[record]
    original_verify = PasswordHasher.verify
    expected_hash = real if record == "wrong-password" else dummy
    attempts = 0

    def verify(hasher: PasswordHasher, encoded: str, password: str) -> bool:
        nonlocal attempts
        attempts += 1
        if encoded != expected_hash:
            pytest.fail("Argon2 verification received an unexpected hash")
        return original_verify(hasher, encoded, password)

    monkeypatch.setattr(PasswordHasher, "verify", verify)
    assert verify_password(candidate, stored, dummy_hash=dummy) is False
    assert attempts == 1
