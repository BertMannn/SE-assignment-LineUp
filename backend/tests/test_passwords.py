from secrets import token_urlsafe

import pytest
from argon2 import Type, extract_parameters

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
