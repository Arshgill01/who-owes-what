import pytest

from who_owes_what.ingest.normalize import amount, count


@pytest.mark.parametrize("text,want", [
    ("1,13,400.00", 113400), ("₹ 60,000", 60000), ("60k", 60000), ("60 k", 60000),
    ("1.2 lakh", 120000), ("2.5L", 250000), ("36 hazaar", 36000), ("36 हज़ार", 36000),
    ("3,74,112", 374112), ("६०,०००", 60000), ("30,000 RTGS", 30000),
    ("60k RTGS kar diya. UTR SBINR52026040412345678", 60000),   # UTR digits are not an amount
])
def test_amount(text, want):
    assert amount(text) == want


@pytest.mark.parametrize("text", ["", None, "kal bhejunga", "06-04-2026 ko 60,000 aur 40,000"])
def test_amount_refuses_when_unsure(text):
    assert amount(text) is None


def test_count():
    assert count("48 piece") == 48 and count("120 pcs") == 120 and count("चालीस") is None
