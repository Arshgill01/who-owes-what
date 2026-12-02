from who_owes_what.ingest.documents import labelled_amount, parse_line_items
from who_owes_what.ingest.pipeline import Evidence, _parse_invoice

# Verbatim GLM-OCR output for invoice KF/2526/0412: the header lost its Description cell.
GLM = """# HSN | Qty (pcs) | Rate ₹ | Amount ₹
--- | --- | --- | ---|
1 | 5407 | 200 | 650.00 | 1,30,000.00

Taxable value | 1,30,000.00
IGST @ 5% | 6,500.00
Invoice total | 1,36,500.00
"""

CLEAN = """# | Description | HSN | Qty (pcs) | Rate ₹ | Amount ₹
--- | --- | --- | --- | --- | ---
1 | Bandhej art-silk saree | 5407 | 120 | 900.00 | 1,08,000.00
2 | Chunri print | 5407 | 48 | 720.00 | 34,560.00
"""


def test_misaligned_header_is_aligned_by_arithmetic():
    [item] = parse_line_items(GLM)
    assert (item.qty, item.rate, item.amount, item.hsn, item.consistent) == (200, 650, 130000, "5407", True)


def test_clean_table_two_rows():
    items = parse_line_items(CLEAN)
    assert [(i.description, i.qty, i.rate, i.amount) for i in items] == [
        ("Bandhej art-silk saree", 120, 900, 108000), ("Chunri print", 48, 720, 34560)]


def test_inconsistent_row_is_flagged_not_trusted():
    [item] = parse_line_items("Qty | Rate | Amount\n---|---|---\n120 | 900 | 1,00,000")
    assert item.consistent is False


def test_labelled_amounts():
    assert labelled_amount(GLM, "Invoice total") == 136500
    assert labelled_amount(GLM, "Taxable value") == 130000
    assert labelled_amount(GLM, r"\bIGST\b") == 6500
    assert labelled_amount("Invoice total: ₹1,36,500.00", "Invoice total") == 136500


def test_parse_invoice_populates_values_and_flags_missing_goods():
    ev = Evidence("m0006/doc", "seller", "document", None, None, GLM, doc_type="invoice")
    _parse_invoice(ev, GLM)
    assert ev.values["quantity"] == 200
    assert ev.values["rate"] == 650
    assert ev.values["taxable_value"] == 130000
    assert ev.values["tax"] == 6500
    assert ev.values["total_amount"] == 136500
    assert "check_this:goods" in ev.flags
    assert "check_this:line_items" not in ev.flags


def test_parse_invoice_flags_arithmetic_mismatch():
    bad = """# | Description | Qty | Rate | Amount
--- | --- | --- | --- | ---
1 | Saree | 100 | 500 | 45,000
Taxable value | 50,000
IGST @ 5% | 2,500
Invoice total | 51,000
"""
    ev = Evidence("x/doc", "seller", "document", None, None, bad, doc_type="invoice")
    _parse_invoice(ev, bad)
    assert "check_this:line_items" in ev.flags
    assert "check_this:total_amount" in ev.flags
    assert "quantity" not in ev.values
