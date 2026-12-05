from marketworld.tokens import is_base64url_token


def test_base64url_token_shape_accepts_supported_lengths() -> None:
    assert is_base64url_token("a" * 43)
    assert is_base64url_token("a" * 128)
    assert is_base64url_token("Abcdefghijklmnopqrstuvwxyz0123456789_-ABCDEFG")


def test_base64url_token_shape_rejects_invalid_values() -> None:
    assert not is_base64url_token("a" * 42)
    assert not is_base64url_token("a" * 129)
    assert not is_base64url_token("a" * 42 + "=")
    assert not is_base64url_token(None)
