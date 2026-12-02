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
