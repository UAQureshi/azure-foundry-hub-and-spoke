from app.agents.compliance import redact


def test_redacts_email_and_card() -> None:
    res = redact("Contact me at jane@example.com, card 4111 1111 1111 1111")
    assert "jane@example.com" not in res.redacted
    assert "4111" not in res.redacted
    assert res.count >= 2
    assert any(t.startswith("[EMAIL_") for t in res.mapping)
    assert any(t.startswith("[CARD_") for t in res.mapping)


def test_no_pii() -> None:
    res = redact("What is my balance?")
    assert res.count == 0
    assert res.redacted == "What is my balance?"
