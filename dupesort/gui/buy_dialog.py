"""Buy a license, inside the app (the same flow as Uma Farm's "Buy a key").

The price and how to pay (GCash, Maya or bank transfer, with QR codes and account details) are
read from ryanbarnal.com, so they can change without a new version. After paying, the buyer
sends their name, email and the receipt's reference number; the order reaches the owner by
email, who checks the payment and emails the license key, usually within a day.
"""

from __future__ import annotations

import platform
import re
import time
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, BUY_API, SUPPORT_EMAIL, __version__
from . import icons
from .worker import Task

EMAIL = re.compile(r"^[^\s@<>]+@[^\s@<>]+\.[a-z]{2,}$", re.I)


def price_text(product: dict) -> str:
    cur = product.get("currency", "PHP")
    amount = f"{float(product.get('price') or 0):,.0f}"
    return f"₱{amount}" if cur == "PHP" else f"{cur} {amount}"


# --- talking to ryanbarnal.com (replaced in tests) ---------------------------------------------
def fetch_info() -> Optional[dict]:
    from .. import web

    return web.get_json(BUY_API + "buy/info", timeout=20, retries=1)


def fetch_image(url: str) -> Optional[bytes]:
    from .. import web

    r = web.get(url, timeout=20, retries=1)
    return r.content if r is not None else None


def send_order(body: dict) -> dict:
    """The server's answer: {"ok", "order", "email"} or {"error", "errors"}."""
    from .. import web

    try:
        r = web._session.post(BUY_API + "buy/order", json=body, timeout=30)
        data = r.json()
    except Exception:
        return {"error": "Couldn’t send the order. Check your internet connection and try again."}
    return data if isinstance(data, dict) else {"error": "Something went wrong. Try again."}


class BuyDialog(QDialog):
    loaded = Signal(object)

    def __init__(self, parent: QWidget = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Buy {APP_NAME}")
        self.setMinimumWidth(560)
        self.info: Optional[dict] = None
        self.method = ""
        self.opened = time.monotonic()
        self.result_order: Optional[dict] = None
        self._qr_cache: dict[str, QPixmap] = {}

        self.body = QVBoxLayout()
        self.message = QLabel("Loading payment details…", wordWrap=True, objectName="muted")
        self.body.addWidget(self.message)
        self.send_btn = QPushButton("Send order")
        self.send_btn.setDefault(True)
        icons.attach(self.send_btn, "mail")
        self.send_btn.setVisible(False)
        self.send_btn.clicked.connect(self.send)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(cancel)
        row.addWidget(self.send_btn)
        lay = QVBoxLayout(self)
        lay.addLayout(self.body, 1)
        lay.addLayout(row)

        self.loaded.connect(self._show_info)
        task = Task(lambda t: fetch_info())
        task.signals.finished.connect(self.loaded.emit)
        task.signals.failed.connect(lambda _tb: self.loaded.emit(None))
        task.start()

    # --- the price and how to pay --------------------------------------------------------
    def _show_info(self, info: Optional[dict]) -> None:
        if not info or "product" not in info:
            self.message.setText("Couldn’t load the payment details. Check your internet connection "
                                 f"and try again.\n\nYou can also email {SUPPORT_EMAIL} to buy a license.")
            return
        if not info.get("methods"):
            self.message.setText(f"Licenses can’t be bought in the app right now. Please email {SUPPORT_EMAIL}.")
            return
        self.info = info
        self.method = info["methods"][0]["id"]
        self.message.hide()
        p = info["product"]
        price = QLabel(price_text(p), objectName="heading")
        price.setStyleSheet("font-size: 30px;")
        self.body.addWidget(price)
        self.body.addWidget(QLabel(f"{p.get('name', '')}. Pay once. {p.get('note', '')}", wordWrap=True,
                                   objectName="muted"))

        self.body.addWidget(self._step("1. Pay"))
        tabs = QHBoxLayout()
        self.tab_buttons = {}
        for m in info["methods"]:
            b = QPushButton(m["name"], objectName="chip")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, mid=m["id"]: self.choose(mid))
            self.tab_buttons[m["id"]] = b
            tabs.addWidget(b)
        tabs.addStretch()
        self.body.addLayout(tabs)
        pay = QWidget(objectName="payBox")
        pay.setStyleSheet("QWidget#payBox { border: 1px solid palette(mid); border-radius: 8px; }")
        pay_row = QHBoxLayout(pay)
        self.qr = QLabel(alignment=Qt.AlignCenter)
        self.qr.setFixedSize(200, 200)
        self.details = QLabel(wordWrap=True, textInteractionFlags=Qt.TextSelectableByMouse)
        self.details.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.copy_btn = icons.attach(QPushButton("Copy account number"), "folder")
        self.copy_btn.clicked.connect(self._copy)
        right = QVBoxLayout()
        right.addWidget(self.details, 1)
        right.addWidget(self.copy_btn, 0, Qt.AlignLeft)
        pay_row.addWidget(self.qr)
        pay_row.addLayout(right, 1)
        self.body.addWidget(pay)

        self.body.addWidget(self._step("2. Tell us you’ve paid"))
        form = QFormLayout()
        self.name = QLineEdit(placeholderText="Shown in the app as “Licensed to …”")
        self.email = QLineEdit(placeholderText="Your license key is sent here")
        self.reference = QLineEdit(placeholderText="From your GCash, Maya or bank receipt")
        self.mobile = QLineEdit(placeholderText="Optional")
        form.addRow("Your name:", self.name)
        form.addRow("Email:", self.email)
        form.addRow("Reference number:", self.reference)
        form.addRow("Mobile number:", self.mobile)
        self.body.addLayout(form)
        self.error = QLabel("", wordWrap=True)
        self.error.setStyleSheet("color: #b42318;")
        self.error.hide()
        self.body.addWidget(self.error)
        self.body.addWidget(QLabel("Your key is usually emailed within a day, after the payment is "
                                   "checked. Then choose Help → Activate DupeSort… and paste it.",
                                   wordWrap=True, objectName="muted"))
        self.choose(self.method)
        self.send_btn.setVisible(True)

    def _step(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet("font-weight: 600; margin-top: 10px;")
        return lbl

    def current(self) -> dict:
        return next(m for m in self.info["methods"] if m["id"] == self.method)

    def choose(self, method_id: str) -> None:
        self.method = method_id
        for mid, b in self.tab_buttons.items():
            b.setChecked(mid == method_id)
        m = self.current()
        lines = [ln for ln in (m.get("details") or "").splitlines() if ln.strip()]
        esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        html = f"<p><b>Send exactly {esc(price_text(self.info['product']))}</b></p>"
        html += "".join(f"<p style='margin:0 0 4px 0'>{esc(ln)}</p>" for ln in lines)
        if m.get("note"):
            html += f"<p style='color:gray'>{esc(m['note'])}</p>"
        self.details.setText(html)
        number = re.search(r"\d{8,}", m.get("details") or "")
        self.copy_btn.setVisible(bool(number))
        self.copy_btn.setProperty("number", number.group(0) if number else "")
        self._load_qr(m.get("qr") or "")

    def _load_qr(self, url: str) -> None:
        self.qr.setVisible(bool(url))
        if not url:
            return
        if url in self._qr_cache:
            self.qr.setPixmap(self._qr_cache[url])
            return
        self.qr.setText("Loading QR code…")
        task = Task(lambda t: fetch_image(url))

        def done(data):
            pm = QPixmap()
            if data and pm.loadFromData(data):
                pm = pm.scaled(200, 200, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                self._qr_cache[url] = pm
                if self.current().get("qr") == url:
                    self.qr.setPixmap(pm)
            elif self.current().get("qr") == url:
                self.qr.setText("QR code didn’t load")

        task.signals.finished.connect(done)
        task.start()

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.copy_btn.property("number") or "")
        self.copy_btn.setText("Copied")

    # --- sending the order ----------------------------------------------------------------
    def check(self) -> str:
        if len(self.name.text().strip()) < 2:
            return "Enter your name, as it should appear on the license."
        if not EMAIL.match(self.email.text().strip()):
            return "Enter a valid email address. Your key is sent there."
        if len(self.reference.text().strip()) < 4:
            return "Enter the reference number from your receipt."
        return ""

    def payload(self) -> dict:
        return {
            "name": self.name.text().strip(), "email": self.email.text().strip(),
            "reference": self.reference.text().strip(), "mobile": self.mobile.text().strip(),
            "method": self.method, "website": "",
            "elapsed": int((time.monotonic() - self.opened) * 1000),
            "device": f"{APP_NAME} {__version__} ({platform.system()})",
        }

    def _show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))

    def send(self) -> None:
        problem = self.check()
        if problem:
            return self._show_error(problem)
        self._show_error("")
        self.send_btn.setEnabled(False)
        self.send_btn.setText("Sending…")
        body = self.payload()
        task = Task(lambda t: send_order(body))
        task.signals.finished.connect(self._sent)
        task.signals.failed.connect(lambda _tb: self._sent({"error": "Something went wrong. Try again."}))
        task.start()

    def _sent(self, r: dict) -> None:
        self.send_btn.setEnabled(True)
        self.send_btn.setText("Send order")
        if not r.get("ok"):
            errors = r.get("errors") or {}
            return self._show_error(next(iter(errors.values()), None) or r.get("error") or "Something went wrong.")
        self.result_order = r
        self.accept()
        QMessageBox.information(
            self.parentWidget(), "Thank you",
            f"Your order {r.get('order')} has been sent.\n\n"
            f"Ryan checks the payment and emails your license key to {r.get('email') or body_email(self)}, "
            "usually within a day.\n\n"
            "When it arrives, choose Help → Activate DupeSort… and paste it. Keep the email: you "
            f"need the key again on a new computer.\n\nQuestions? Email {SUPPORT_EMAIL} and quote "
            f"{r.get('order')}.")


def body_email(dlg: BuyDialog) -> str:
    return dlg.email.text().strip()
