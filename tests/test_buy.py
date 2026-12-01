"""Buy a license: price and payment methods from ryanbarnal.com, then the order."""

import io
import time

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")

INFO = {
    "product": {"id": "dupesort-key", "name": "DupeSort lifetime key", "price": 299, "currency": "PHP",
                "note": "One person. Lifetime, with updates."},
    "methods": [
        {"id": "gcash", "name": "GCash", "currency": "PHP", "details": "Ryan B.\n09171234567",
         "note": "Scan with GCash.", "qr": "https://ryanbarnal.com/media/pay/gcash.png"},
        {"id": "ph-bank", "name": "Bank transfer", "currency": "PHP", "details": "BDO\nAccount 001234567890",
         "note": "", "qr": ""},
    ],
}


@pytest.fixture
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def wait(app, cond, seconds=5):
    end = time.time() + seconds
    while not cond() and time.time() < end:
        app.processEvents()
    return cond()


def png():
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (300, 300), "black").save(buf, "PNG")
    return buf.getvalue()


def test_buy_window_shows_price_methods_and_sends_the_order(app, monkeypatch):
    from dupesort.gui import buy_dialog

    sent = []
    monkeypatch.setattr(buy_dialog, "fetch_info", lambda: INFO)
    monkeypatch.setattr(buy_dialog, "fetch_image", lambda url: png())
    monkeypatch.setattr(buy_dialog, "send_order",
                        lambda body: sent.append(body) or {"ok": True, "order": "DS-ABC234", "email": body["email"]})
    shown = []
    monkeypatch.setattr(buy_dialog.QMessageBox, "information", lambda *a: shown.append(a[2]))

    dlg = buy_dialog.BuyDialog()
    assert wait(app, lambda: dlg.info is not None)
    assert buy_dialog.price_text(dlg.info["product"]) == "₱299"
    assert "Send exactly ₱299" in dlg.details.text() and "09171234567" in dlg.details.text()
    assert wait(app, lambda: dlg.qr.pixmap() is not None and not dlg.qr.pixmap().isNull())
    assert dlg.copy_btn.property("number") == "09171234567"
    dlg.tab_buttons["ph-bank"].click()  # switch to bank transfer
    assert dlg.method == "ph-bank" and "001234567890" in dlg.details.text() and dlg.qr.isHidden()

    dlg.send()  # empty form: asks for the name first
    assert "Enter your name" in dlg.error.text() and not sent
    dlg.name.setText("Jane Doe")
    dlg.email.setText("jane@example")
    dlg.send()
    assert "valid email" in dlg.error.text()
    dlg.email.setText("jane@example.com")
    dlg.reference.setText("12")
    dlg.send()
    assert "reference number" in dlg.error.text()
    dlg.reference.setText("1234567")
    dlg.send()
    assert wait(app, lambda: dlg.result_order is not None)
    [body] = sent
    assert body["name"] == "Jane Doe" and body["method"] == "ph-bank" and body["reference"] == "1234567"
    assert body["website"] == "" and body["device"].startswith("DupeSort ")
    assert "DS-ABC234" in shown[0] and "jane@example.com" in shown[0]


def test_buy_window_when_offline_or_the_server_refuses(app, monkeypatch):
    from dupesort import SUPPORT_EMAIL
    from dupesort.gui import buy_dialog

    monkeypatch.setattr(buy_dialog, "fetch_info", lambda: None)
    dlg = buy_dialog.BuyDialog()
    assert wait(app, lambda: "Couldn’t load" in dlg.message.text())
    assert SUPPORT_EMAIL in dlg.message.text() and dlg.send_btn.isHidden()

    monkeypatch.setattr(buy_dialog, "fetch_info", lambda: INFO)
    monkeypatch.setattr(buy_dialog, "fetch_image", lambda url: None)
    monkeypatch.setattr(buy_dialog, "send_order",
                        lambda body: {"error": "Please check the form.", "errors": {"reference": "That reference number was already used."}})
    dlg = buy_dialog.BuyDialog()
    assert wait(app, lambda: dlg.info is not None)
    dlg.name.setText("Jane Doe")
    dlg.email.setText("jane@example.com")
    dlg.reference.setText("1234567")
    dlg.send()
    assert wait(app, lambda: "already used" in dlg.error.text())
    assert dlg.result_order is None and dlg.send_btn.isEnabled()


def test_activation_window_opens_the_buy_window(app, monkeypatch):
    from dupesort.gui import buy_dialog, license_dialog

    opened = []
    monkeypatch.setattr(buy_dialog.BuyDialog, "exec", lambda self: opened.append(self) or 0)
    monkeypatch.setattr(buy_dialog, "fetch_info", lambda: INFO)
    dlg = license_dialog.ActivateDialog("move duplicates")
    buy = next(b for b in dlg.findChildren(QtWidgets.QPushButton) if b.text() == "Buy a license")
    buy.click()
    assert len(opened) == 1
