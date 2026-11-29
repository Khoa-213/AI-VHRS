"""The "quotation ready" e-mail (MSG10) carries the quotation PDF (owner request 2026-11-29), and the photo quality warning
names what is wrong with the photo.

Nothing is sent anywhere: the console mailer keeps the message and its files, and the SMTP mailer is only asked to BUILD a
message. The PDF is the one the server stored for the quotation.
"""
import cv2
import numpy as np

from app.db.session import _factory
from app.integrations.mailer import Attachment, ConsoleMailer, SmtpMailer
from app.services import background_jobs as bj
from app.services import handwriting_image as hw
from app.services import notifications as ns
from tests.test_api_orders import API, _sql
from tests.test_api_payments import _quoted
from tests.test_api_workshop import cust, policy, staff, store, wcat  # noqa: F401


def _files_to(address: str) -> list[tuple[str, list[Attachment]]]:
    return [(subject, files) for to, subject, files in ConsoleMailer.attached if to == address]


def _run(job, oid, **kw):
    with _factory()() as s:
        return bj.JOBS[job](s, order_ids=[oid], **kw)


# ---------------------------------------------------------------------------------------------- the e-mail and its file
def test_the_quotation_email_carries_the_quotation_pdf(client, cust, staff, wcat, store, mailbox):
    oid, q = _quoted(client, cust, staff[0], wcat)
    me = client.get(f"{API}/me", headers=cust).json()
    code = _sql("select code from orders where id=:o", o=oid)
    stored = store.read(f"orders/{oid}/quotations/v1.pdf")
    assert stored[:5] == b"%PDF-"

    mine = _files_to(me["email"])
    assert len(mine) == 1, mine                                             # one e-mail with a file: the quotation one
    subject, files = mine[0]
    assert "báo giá" in subject and len(files) == 1
    assert files[0].filename == f"Bao-gia-{code}-v1.pdf" and files[0].mime == "application/pdf"
    assert files[0].data == stored                                          # the very file the customer downloads in the app
    body = next(b for to, s, b in mailbox if to == me["email"] and s == subject)
    assert "Bản báo giá (PDF) được đính kèm theo email này." in body and body.rstrip().endswith("vui lòng không trả lời.")
    # the note is about the e-mail only: the in-app notification says nothing of a file
    inapp = _sql("select body from notifications where order_id=:o and msg_code='MSG10' and channel='IN_APP'", o=oid)
    assert "đính kèm" not in inapp
    assert _sql("select sent_at is not null from notifications where order_id=:o and msg_code='MSG10' and channel='EMAIL'", o=oid)


def test_other_emails_go_without_a_file(client, cust, staff, wcat, mailbox):
    oid, _ = _quoted(client, cust, staff[0], wcat)
    me = client.get(f"{API}/me", headers=cust).json()
    before = len(_files_to(me["email"]))
    with _factory()() as s:
        ns.notify(s, account_id=me["id"], order_id=oid, msg_code="MSG12", code="KHONG-FILE")
        s.commit()
    assert any("KHONG-FILE" in b for to, _, b in mailbox if to == me["email"])
    assert len(_files_to(me["email"])) == before
    assert not any("đính kèm" in b for to, _, b in mailbox if to == me["email"] and "KHONG-FILE" in b)


def test_a_quotation_email_sent_again_later_reads_the_pdf_again(client, cust, staff, wcat, store, mailbox):
    oid, _ = _quoted(client, cust, staff[0], wcat)
    me = client.get(f"{API}/me", headers=cust).json()
    unsent = """update notifications set sent_at = null, created_at = now() - interval '10 minutes'
                where order_id=:o and msg_code='MSG10' and channel='EMAIL' returning 1"""
    # the first attempt failed (as if the mail server was down): the retry job sends it, with the file read from the storage
    _sql(unsent, o=oid)
    n = len(_files_to(me["email"]))
    assert _run("email_retry", oid, storage=store)["sent"] == 1
    again = _files_to(me["email"])
    assert len(again) == n + 1 and again[-1][1][0].data == store.read(f"orders/{oid}/quotations/v1.pdf")
    # without a storage the e-mail still goes, only without its file
    _sql(unsent, o=oid)
    mailbox.clear()
    assert _run("email_retry", oid)["sent"] == 1
    assert len(_files_to(me["email"])) == n + 1
    assert len(mailbox) == 1 and "đính kèm" not in mailbox[0][2] and "báo giá" in mailbox[0][1]


def test_an_smtp_message_with_a_file_keeps_its_text_and_html():
    m = SmtpMailer("smtp.invalid", 587, None, None, "AI-VHRS <no-reply@example.test>")
    plain = m.build("khach@example.test", "[AI-VHRS] Đơn X đã có báo giá", "Nội dung")
    assert plain.get_content_type() == "multipart/alternative" and not list(plain.iter_attachments())   # as before

    pdf = b"%PDF-1.4\n% a test file\n"
    msg = m.build("khach@example.test", "[AI-VHRS] Đơn X đã có báo giá", "Nội dung", [Attachment("Bao-gia-X-v1.pdf", pdf)])
    assert msg.get_content_type() == "multipart/mixed"
    files = list(msg.iter_attachments())
    assert [(f.get_filename(), f.get_content_type()) for f in files] == [("Bao-gia-X-v1.pdf", "application/pdf")]
    assert files[0].get_payload(decode=True) == pdf
    assert "Nội dung" in msg.get_body(("plain",)).get_content() and msg.get_body(("html",)) is not None


def test_a_mailer_that_knows_nothing_of_files_still_sends_every_other_mail(client, cust, staff, wcat, monkeypatch):
    oid, _ = _quoted(client, cust, staff[0], wcat)
    me = client.get(f"{API}/me", headers=cust).json()
    got = []

    class Old:
        def send(self, to, subject, body):                       # the signature before attachments existed
            got.append(subject)
    monkeypatch.setattr(ns, "get_mailer", lambda: Old())
    ns._send(Old(), [(1, me["email"], "Không có file", "x"), (2, me["email"], "Có file", "y", [])])
    assert got == ["[AI-VHRS] Không có file", "[AI-VHRS] Có file"]


# ---------------------------------------------------------------------------------------------- photo quality, named
def _page(writing=True, paper=245, ink=30, blur=0):
    img = np.full((900, 1200), paper, np.uint8)
    if writing:
        cv2.putText(img, "Net Viet Nam", (60, 200), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 2.6, ink, 5, cv2.LINE_AA)
        cv2.putText(img, "xuong viet tay", (60, 400), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 2.6, ink, 5, cv2.LINE_AA)
    if blur:
        img = cv2.GaussianBlur(img, (0, 0), blur)
    return cv2.imencode(".png", img)[1].tobytes()


def test_a_quality_warning_says_what_is_wrong_with_the_photo():
    good = hw.analyze_image(_page())
    assert good.warning is False and good.issues == () and good.as_quality_result()["issues"] == []
    for data, expected in ((_page(blur=12), "BLURRY"), (_page(paper=60, ink=5), "TOO_DARK"),
                           (_page(paper=255, ink=250), "TOO_BRIGHT"), (_page(paper=200, ink=185), "LOW_CONTRAST"),
                           (_page(writing=False), "NO_WRITING")):
        a = hw.analyze_image(data)
        assert a.warning is True and expected in a.issues, (expected, a)
        assert a.as_quality_result()["issues"] == list(a.issues) and a.as_quality_result()["warning"] is True
