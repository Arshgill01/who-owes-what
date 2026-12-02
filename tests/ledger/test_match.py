"""Tests for messy invoice reference matching and payment-to-bank matching."""
from who_owes_what.ledger.match import (
    BankRow,
    InvoiceRef,
    PaymentClaim,
    match_invoice_ref,
    match_payment_to_bank,
    transliterate_indic,
)

C1_BANK = [
    BankRow("bank:1", "02/03/26", "NEFT CR-ICIC0000123-SHARMA SAREE KENDRA-JAIPUR", "N061260012345", 84000),
    BankRow("bank:5", "04/04/26", "RTGS CR-SBIN0001234-GUPTA VASTRA BHANDAR-SBINR52026040412345678", "SBINR52026040412345678", 60000),
    BankRow("bank:7", "14/04/26", "UPI-GUPTA ELECTRICALS-guptaelec@okhdfc", "610412349876", 6000),
    BankRow("bank:9", "18/05/26", "NEFT CR-BARB0000789-JAIN FASHION-AHMEDABAD", "N138260045678", 52500),
]

C1_INVOICES = [
    InvoiceRef("KF/2526/0412", goods="", aliases={"rangoli"}, qty=200, rate=650, taxable_value=130000, total_amount=136500),
    InvoiceRef("KF/2526/0447", goods="Georgette saree 'Chunri print'", qty=300, rate=720, taxable_value=216000, total_amount=226800),
    InvoiceRef("KF/2526/0503", goods="Bandhej art-silk saree", qty=120, rate=900, taxable_value=108000, total_amount=113400),
]


def test_transliterate_hindi_trade_words():
    assert "chunar" in transliterate_indic("चुनरी")
    assert "bandhej" in transliterate_indic("बांधेज")
    assert "rangoli" in transliterate_indic("रंगोली")


def test_bank_match_c1_high_confidence_ignores_distractor():
    claim = PaymentClaim(
        amount=60000,
        utr="SBINR52026040412345678",
        date="04 Apr 2026, 04:17 PM",
        payer="GUPTA VASTRA BHANDAR",
        mode="RTGS",
    )
    m = match_payment_to_bank(claim, C1_BANK)
    assert m.matched is True
    assert m.target_id == "bank:5"
    assert m.confidence >= 0.95
    assert m.needs_confirmation is False
    assert "utr_exact" in m.reasons


def test_bank_match_c4_different_firm_name_asks_for_confirmation():
    rows = [
        BankRow("bank:a", "04/05/26", "RTGS CR-HDFC0001-SHARMA ENTERPRISES", "HDFCR52026050499999", 60000),
        BankRow("bank:b", "14/05/26", "UPI-PREM KUMAR TEXTILES", "613499887766", 6000),
    ]
    claim = PaymentClaim(amount=60000, date="04/05/26", payer="Prem Kumar Textiles", mode="RTGS")
    m = match_payment_to_bank(claim, rows)
    assert m.matched is True
    assert m.target_id == "bank:a"
    assert 0.65 <= m.confidence < 0.85
    assert m.needs_confirmation is True


def test_bank_match_ambiguous_returns_no_match():
    rows = [
        BankRow("bank:1", "04/05/26", "RTGS CR-UNKNOWN FIRM A", "REF00000001", 60000),
        BankRow("bank:2", "04/05/26", "RTGS CR-UNKNOWN FIRM B", "REF00000002", 60000),
    ]
    claim = PaymentClaim(amount=60000, date="04/05/26", mode="RTGS")
    m = match_payment_to_bank(claim, rows)
    assert m.matched is False
    assert m.target_id is None
    assert m.needs_confirmation is True
    assert "ambiguous" in m.reasons[0]


def test_bank_match_wrong_amount_returns_no_match():
    claim = PaymentClaim(amount=75000, date="04/04/26", payer="Gupta Vastra Bhandar")
    m = match_payment_to_bank(claim, C1_BANK)
    assert m.matched is False
    assert m.target_id is None


def test_invoice_ref_matches_messy_hinglish_and_hindi():
    m1 = match_invoice_ref("60k RTGS kar diya Rangoli wale bill ka", C1_INVOICES)
    assert m1.matched and m1.target_id == "KF/2526/0412"

    m2 = match_invoice_ref("Chunri mein colour nikal raha hai, 48 piece wapas", C1_INVOICES)
    assert m2.matched and m2.target_id == "KF/2526/0447"

    m3 = match_invoice_ref("Bandhej 120 piece aa gaya", C1_INVOICES)
    assert m3.matched and m3.target_id == "KF/2526/0503" and m3.confidence >= 0.75

    # Devanagari voice note / panel statement references
    m4 = match_invoice_ref("रंगोली बिल का ₹60,000 RTGS", C1_INVOICES)
    assert m4.matched and m4.target_id == "KF/2526/0412"

    m5 = match_invoice_ref("चुनरी के 48 पीस वापस गए हैं", C1_INVOICES)
    assert m5.matched and m5.target_id == "KF/2526/0447"

    m6 = match_invoice_ref("बांधेज का रेट 850 तय हुआ था, 900 नहीं", C1_INVOICES)
    assert m6.matched and m6.target_id == "KF/2526/0503"


def test_invoice_ref_explicit_number_and_ambiguous_no_match():
    m = match_invoice_ref("2 bales Sarees (return) 48 pcs Ret. agst KF/2526/0447", C1_INVOICES)
    assert m.matched and m.target_id == "KF/2526/0447" and m.confidence >= 0.95

    generic = match_invoice_ref("saree ka payment kab tak?", C1_INVOICES)
    assert generic.matched is False and generic.target_id is None
