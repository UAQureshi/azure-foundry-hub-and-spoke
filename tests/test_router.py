from app.agents.router import classify
from app.models import Intent


def test_classify_accounts() -> None:
    assert classify("What's my account balance?") is Intent.ACCOUNTS


def test_classify_loans() -> None:
    assert classify("I'd like to apply for a mortgage loan.") is Intent.LOANS


def test_classify_fraud() -> None:
    assert classify("There is a suspicious transaction I didn't make") in {
        Intent.FRAUD,
        Intent.ACCOUNTS,
    }
    assert classify("This looks like fraud, please dispute it.") is Intent.FRAUD


def test_classify_smalltalk() -> None:
    assert classify("Hello there") is Intent.SMALLTALK
