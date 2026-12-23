"""30-day trial, then activation with a signed key."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from dupesort import licensing as L

DAY = 86400
T0 = 1_800_000_000.0
SECRET = bytes(range(32))
PUBLIC = L.public_key_of(SECRET).hex()


@pytest.fixture
def signer(monkeypatch):
    monkeypatch.setattr(L, "PUBLIC_KEY", PUBLIC)


def test_rfc8032_vector():
    sk = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
    pk = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    sig = L.sign(sk, b"")
    assert L.public_key_of(sk) == pk
    assert sig.hex().startswith("e5564300c360ac729086e2cc806e828a")
    assert L.verify(pk, b"", sig) and not L.verify(pk, b"x", sig)


def test_trial_counts_down_and_ends():
    assert L.status(T0).days_left == 30  # first run starts the trial
    assert L.status(T0 + 0.5 * DAY).days_left == 30
    assert L.status(T0 + 10 * DAY).days_left == 20
    st = L.status(T0 + 29.9 * DAY)
    assert st.days_left == 1 and st.can_change_files and st.summary() == "Free trial: 1 day left"
    st = L.status(T0 + 30 * DAY)
    assert st.days_left == 0 and not st.can_change_files and st.summary() == "Free trial ended"


def test_setting_the_clock_back_does_not_add_days():
    L.status(T0)
    L.status(T0 + 25 * DAY)
    assert L.status(T0 + 1 * DAY).days_left == 5


def test_trial_survives_one_copy_being_deleted_and_edits_are_caught():
    L.status(T0)
    L.status(T0 + 20 * DAY)
    config, data, shared = L._files()
    config.unlink()  # the other copy still knows when the trial began
    assert L.status(T0 + 20 * DAY).days_left == 10
    rec = json.loads(config.read_text())
    rec["start"] = T0 + 19 * DAY  # moving the start date forward by hand…
    config.write_text(json.dumps(rec))
    data.write_text(json.dumps(rec))
    shared.write_text(json.dumps(rec))
    assert L.status(T0 + 20 * DAY).days_left == 0  # …ends the trial instead


def as_user(monkeypatch, tmp_path, name):
    """Another account on the same computer: its own folders, the same shared one."""
    monkeypatch.setenv("DUPESORT_DATA", str(tmp_path / name / "data"))
    monkeypatch.setenv("DUPESORT_CONFIG", str(tmp_path / name / "config"))


def test_a_key_entered_once_works_for_every_user_of_the_computer(signer, monkeypatch, tmp_path):
    as_user(monkeypatch, tmp_path, "ana")
    L.status(T0)
    ok, _ = L.activate(L.make_key(SECRET, "Ana Cruz"))
    assert ok
    as_user(monkeypatch, tmp_path, "ben")  # signs in later, after the trial would be over
    st = L.status(T0 + 100 * DAY)
    assert st.licensed and st.licensed.name == "Ana Cruz" and st.can_change_files
    # Ben's own copy remembers it too, so it lasts even if the shared copy goes.
    (tmp_path / "_shared" / "license.json").unlink()
    assert L.status(T0 + 101 * DAY).licensed.name == "Ana Cruz"


def test_a_new_user_does_not_start_a_new_trial(monkeypatch, tmp_path):
    as_user(monkeypatch, tmp_path, "ana")
    L.status(T0)
    as_user(monkeypatch, tmp_path, "ben")
    assert L.status(T0 + 25 * DAY).days_left == 5
    as_user(monkeypatch, tmp_path, "cara")
    assert not L.status(T0 + 31 * DAY).can_change_files


def test_without_a_shared_folder_each_user_keeps_their_own(signer, monkeypatch, tmp_path):
    # Linux, where nobody made the folder (Windows and macOS make it themselves).
    monkeypatch.setattr(L.sys, "platform", "linux")
    monkeypatch.setenv("DUPESORT_SHARED", str(tmp_path / "missing"))
    as_user(monkeypatch, tmp_path, "ana")
    L.status(T0)
    assert L.activate(L.make_key(SECRET, "Ana Cruz"))[0]
    assert not (tmp_path / "missing").exists()
    assert L.status(T0 + 40 * DAY).licensed.name == "Ana Cruz"


def test_keys(signer):
    key = L.make_key(SECRET, "Jane Doe", "2026-11-24")
    assert key.startswith("DUPESORT-")
    lic = L.read_key("  " + key.lower().replace("-", " ") + "\n")  # as pasted from an email
    assert lic.name == "Jane Doe" and lic.issued == "2026-11-24"
    tampered = key[:-2] + ("AA" if key[-2:] != "AA" else "BB")
    assert L.read_key(tampered) is None
    assert L.read_key(L.make_key(bytes(32), "Jane Doe")) is None  # someone else's signing key
    assert L.read_key("DUPESORT-HELLO") is None and L.read_key("") is None
    assert L.read_key(key, public_hex="") is None


def test_activation_after_the_trial(signer):
    L.status(T0)
    assert not L.status(T0 + 31 * DAY).can_change_files
    ok, msg = L.activate("not a key")
    assert not ok and "isn't valid" in msg
    ok, msg = L.activate(L.make_key(SECRET, "Jane Doe"))
    assert ok and "Jane Doe" in msg
    st = L.status(T0 + 400 * DAY)
    assert st.can_change_files and st.licensed.name == "Jane Doe"
    assert st.summary() == "Licensed to Jane Doe"
    L.deactivate()
    assert not L.status(T0 + 400 * DAY).can_change_files  # the trial doesn't restart


def test_without_a_public_key_nothing_activates(monkeypatch):
    monkeypatch.setattr(L, "PUBLIC_KEY", "")
    ok, msg = L.activate(L.make_key(SECRET, "Jane"))
    assert not ok and "can't check keys" in msg


def test_expired_trial_blocks_changes_until_activated(signer, monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from dupesort.gui import license_dialog

    QApplication.instance() or QApplication([])
    L.status(T0)
    monkeypatch.setattr(L.time, "time", lambda: T0 + 40 * DAY)
    shown = []
    monkeypatch.setattr(license_dialog.ActivateDialog, "exec", lambda self: shown.append(self) or 0)
    assert license_dialog.require(None, "move duplicates") is False
    assert "move duplicates" in shown[0].text.text()
    # Entering a key in the dialog activates.
    dlg = license_dialog.ActivateDialog("move duplicates")
    dlg.key.setPlainText(L.make_key(SECRET, "Jane Doe"))
    dlg._activate()
    assert "Thank you" in dlg.message.text()
    assert license_dialog.require(None, "move duplicates") is True


def test_license_tool(tmp_path):
    """`init` creates a signing key and writes its public half into (a copy of) the app;
    `issue` makes keys that the app accepts."""
    root = Path(__file__).resolve().parent.parent
    copy = tmp_path / "repo"
    (copy / "dupesort").mkdir(parents=True)
    (copy / "packaging").mkdir()
    for f in (root / "dupesort").glob("*.py"):
        (copy / "dupesort" / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    src = copy / "dupesort" / "licensing.py"
    src.write_text(src.read_text(encoding="utf-8").replace(
        f'PUBLIC_KEY = "{L.PUBLIC_KEY}"', 'PUBLIC_KEY = ""'), encoding="utf-8")
    tool = copy / "packaging" / "license_tool.py"
    tool.write_text((root / "packaging" / "license_tool.py").read_text(encoding="utf-8"),
                    encoding="utf-8")
    keyfile = tmp_path / "signing-key"
    run = lambda *a: subprocess.run([sys.executable, str(tool), "--key-file", str(keyfile), *a],
                                    capture_output=True, text=True, env={**os.environ})
    out = run("init")
    assert out.returncode == 0, out.stderr
    assert keyfile.exists() and len(keyfile.read_text().strip()) == 64
    public = L.public_key_of(bytes.fromhex(keyfile.read_text().strip())).hex()
    assert f'PUBLIC_KEY = "{public}"' in src.read_text(encoding="utf-8")
    assert run("init").returncode == 0  # running it again is harmless
    out = run("issue", "Jane Doe")
    assert out.returncode == 0, out.stderr
    key = next(line for line in out.stdout.splitlines() if line.startswith("DUPESORT-"))
    assert L.read_key(key, public_hex=public).name == "Jane Doe"


def test_key_maker_page_and_app_accept_each_others_keys(tmp_path):
    """Keys made by packaging/DupeSort Key Maker.html activate the app, and the page accepts
    keys made by the app's own code (the Python tool)."""
    import shutil

    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js not installed")
    root = Path(__file__).resolve().parent.parent
    script = tmp_path / "km.mjs"
    script.write_text(r"""
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
const html = readFileSync(process.argv[2], 'utf8');
const ctx = { crypto: globalThis.crypto, TextEncoder, TextDecoder, Uint8Array, BigInt, Number, String, JSON, Date, Error, btoa, atob };
ctx.globalThis = ctx;
vm.runInNewContext(html.match(/<script id="core">([\s\S]*?)<\/script>/)[1], ctx);
const K = ctx.DupeKeys;
const [, , , mode, secretHex, arg] = process.argv;
const secret = K.unhex(secretHex);
if (mode === 'make') console.log(await K.makeKey(secret, arg, '2026-11-25'));
else console.log(JSON.stringify(await K.readKey(arg, await K.publicKeyOf(secret))));
""", encoding="utf-8")
    page = str(root / "packaging" / "DupeSort Key Maker.html")
    run = lambda *a: subprocess.run([node, str(script), page, *a], capture_output=True,
                                    text=True, check=True).stdout.strip()
    # Page -> app (byte-for-byte the same key as the Python code makes).
    js_key = run("make", SECRET.hex(), "Jane Doe")
    assert js_key == L.make_key(SECRET, "Jane Doe", "2026-11-25")
    assert L.read_key(js_key, public_hex=PUBLIC).name == "Jane Doe"
    # App -> page.
    py_key = L.make_key(SECRET, "Ryan Ocbina Barnal", "2026-11-25")
    assert json.loads(run("read", SECRET.hex(), py_key)) == {
        "name": "Ryan Ocbina Barnal", "issued": "2026-11-25"}


def test_windows_and_macos_make_the_shared_folder(signer, monkeypatch, tmp_path):
    monkeypatch.setattr(L, "_open_to_all", lambda path: None)  # no icacls / chmod in tests
    for n, platform in enumerate(("win32", "darwin")):
        monkeypatch.setattr(L.sys, "platform", platform)
        shared = tmp_path / f"shared-{platform}"
        monkeypatch.setenv("DUPESORT_SHARED", str(shared))
        as_user(monkeypatch, tmp_path, f"ana-{n}")
        L.status(T0)
        assert L.activate(L.make_key(SECRET, "Ana Cruz"))[0]
        assert (shared / "license.json").is_file()
