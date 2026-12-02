from datetime import datetime
from pathlib import Path

from who_owes_what.ingest.whatsapp import load_export, parse_text

FX = Path(__file__).parent / "fixtures"


def test_android_12h():
    msgs, _ = load_export(FX / "android_12h.txt")
    assert [m.kind for m in msgs] == ["system", "text", "audio", "image", "omitted", "deleted", "text"]
    m = msgs[1]
    assert m.sender == "Ramesh Bhai (Surat)"
    assert m.timestamp == datetime(2026, 6, 12, 21, 41)
    assert m.text == "Bill no 2514 ka 1,20,000 baaki hai\nkab tak bhejoge?"   # multi-line kept
    assert msgs[3].attachment == "IMG-20260612-WA0008.jpg" and msgs[3].text == "bilty ka photo"
    assert msgs[6].edited and msgs[6].text == "40 taka wapas bheje hain 12/06 ko"
    assert [m.id for m in msgs][:2] == ["m0001", "m0002"] and msgs[1].line_no == 2


def test_ios_attachments_and_system():
    msgs = parse_text((FX / "ios.txt").read_text())
    assert msgs[0].kind == "image" and msgs[0].attachment.endswith("PHOTO-2026-05-04-18-15-02.jpg")
    assert msgs[0].timestamp == datetime(2026, 5, 4, 18, 15, 2)
    assert msgs[2].kind == "audio"
    assert msgs[3].kind == "system" and msgs[3].sender is None


def test_24h_unicode_and_phone_senders():
    msgs = parse_text((FX / "android_24h.txt").read_text())
    assert msgs[0].sender == "+91 98250 12345" and msgs[0].text == "माल पहुँच गया?"
    assert msgs[1].text == "હા, મળી ગયો." and msgs[1].timestamp.hour == 21


def test_month_first_detected_from_file():
    msgs = parse_text("12/25/25, 9:05 PM - A: hi\n01/02/26, 9:06 PM - B: yo\n")
    assert msgs[0].timestamp.month == 12 and msgs[1].timestamp == datetime(2026, 1, 2, 21, 6)


def test_line_that_looks_like_a_date_stays_in_message():
    msgs = parse_text("12/06/26, 9:41 pm - A: maal bheja\n12/06/26 ko bilty bani\n")
    assert len(msgs) == 1 and msgs[0].text.endswith("12/06/26 ko bilty bani")


def test_zip_export_with_media(tmp_path):
    import zipfile

    import pytest

    z = tmp_path / "WhatsApp Chat - Gupta Ji.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("WhatsApp Chat - Gupta Ji.txt", (FX / "android_12h.txt").read_text())
        f.writestr("PTT-20260612-WA0007.opus", b"OggS")
    msgs, media = load_export(z)
    assert (media / msgs[2].attachment).exists()

    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as f:
        f.writestr("../evil.txt", "x")
    with pytest.raises(ValueError):
        load_export(bad)
