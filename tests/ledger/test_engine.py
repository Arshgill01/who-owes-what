from who_owes_what.ledger import Kind, Line, Proof, Status, compute


def test_partial_return_is_disputed_not_hidden():
    lines = [
        Line("INV-1", Kind.INVOICE, 480000, 480000, proof={Proof.EWAY_BILL_UNREJECTED}),
        Line("PAY-1", Kind.PAYMENT, -60000, -60000, against=["INV-1"]),
        Line("RET-1", Kind.RETURN, 0, -170000, against=["INV-1"], note="buyer says 40% sent back"),
    ]
    h = compute(lines)
    assert (h.claimed, h.agreed, h.in_dispute) == (420000, 250000, 170000)
    assert h.items[0].status is Status.DISPUTED


def test_silence_is_asked_not_assumed():
    h = compute([Line("INV-9", Kind.INVOICE, 50000, None, proof={Proof.BILTY_SIGNED})])
    assert h.unanswered == 50000 and h.agreed == 0


def test_buyer_admission_in_voice_note_counts_as_delivery():
    h = compute([Line("INV-7", Kind.INVOICE, 30000, None, proof={Proof.BUYER_ADMISSION})])
    assert h.held_by_rule == 0 and h.unanswered == 30000


def test_court_rules_e10_limitation_e11_interest_and_e13_s42_deemed_acceptance():
    lines = [
        Line("INV-OLD", Kind.INVOICE, 100000, 0, proof={Proof.BUYER_ADMISSION}, time_barred=True),
        Line("INV-OK", Kind.INVOICE, 200000, 200000, proof={Proof.EWAY_BILL_UNREJECTED}),
        Line("DEFECT-LATE", Kind.CREDIT_NOTE, 0, -50000, against=["INV-OK"], unsubstantiated_defect=True),
        Line("INT-24", Kind.UNILATERAL_INTEREST, 48000, 0),
    ]
    h = compute(lines)
    assert h.claimed == 348000
    assert h.agreed == 200000
    assert h.held_by_rule == 148000  # 100k E10 + 48k E11
    assert h.in_dispute == 0
    assert any("Rule E10" in r for r in h.items[0].reasons)
    assert any("Rule E13" in r for r in h.items[1].reasons)
    assert any("Rule E11" in r for r in h.items[2].reasons)
