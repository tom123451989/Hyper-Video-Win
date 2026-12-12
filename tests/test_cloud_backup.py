import json
import os
import sys
import time
import urllib.parse
import urllib.request

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app

from core.cloud_backup import (
    CloudBackupManager,
    DropboxApiClient,
    GoogleDriveApiClient,
    WebDAVClient,
    detect_local_cloud_targets,
    generate_pkce_pair,
    load_cloud_config,
    run_browser_oauth_pkce,
    save_cloud_config,
)
from core.database import JobDatabase
from gui.main_window import MainWindow


def test_detect_local_cloud_targets_finds_gdrive_dropbox_onedrive_and_custom(tmp_path):
    fake_home = tmp_path / "home"
    (fake_home / "Google Drive" / "My Drive").mkdir(parents=True)
    dbx_dir = tmp_path / "CustomDropboxRoot"
    dbx_dir.mkdir()
    (fake_home / ".dropbox").mkdir(parents=True)
    (fake_home / ".dropbox" / "info.json").write_text(
        json.dumps({"personal": {"path": str(dbx_dir)}}),
        encoding="utf-8",
    )
    od_dir = tmp_path / "OneDriveDir"
    od_dir.mkdir()
    ic_dir = fake_home / "iCloudDrive"
    ic_dir.mkdir()
    custom_dir = tmp_path / "MySyncFolder"
    custom_dir.mkdir()

    targets = detect_local_cloud_targets(
        home_dir=str(fake_home),
        env={"OneDrive": str(od_dir)},
        custom_folder=str(custom_dir),
    )
    ids = {t.provider_id: t for t in targets}
    assert "local_gdrive" in ids and "HyperSetTools Backups" in ids["local_gdrive"].location
    assert "local_dropbox" in ids and str(dbx_dir) in ids["local_dropbox"].location
    assert "local_onedrive" in ids and str(od_dir) in ids["local_onedrive"].location
    assert "local_icloud" in ids
    assert "custom_folder" in ids


def test_local_cloud_upload_list_and_retrieve_roundtrip(tmp_path):
    src_db = JobDatabase(str(tmp_path / "src.db"))
    src_db.create_job({"id": "cloud_j1", "name": "CloudTest", "input_file": "clip.mp4"})
    src_db.set_setting("textwriter_draft", "# Synced Note")

    cloud_dir = tmp_path / "Dropbox"
    cloud_dir.mkdir()
    targets = detect_local_cloud_targets(home_dir=str(tmp_path), env={}, custom_folder=str(cloud_dir))
    target = next(t for t in targets if t.provider_id == "custom_folder")

    cfg = load_cloud_config(src_db)
    staged_db = str(tmp_path / "stage.db")
    src_db.export_global_db(staged_db)

    uploaded = CloudBackupManager.upload_from_stage_file(
        staged_db, "HyperSetTools_CloudBackup_20261211_120000.db", target, cfg, db=src_db
    )
    assert os.path.isfile(uploaded.remote_ref)

    # Pre-import temp backup placed in same dir must be ignored in remote listing
    (tmp_path / "Dropbox" / "HyperSetTools Backups" / "local.pre_import_20261211.db").write_bytes(b"ignored")

    listed = CloudBackupManager.list_backups(target, cfg, db=src_db)
    assert len(listed) == 1
    assert listed[0].name == uploaded.name

    dl_path, info = CloudBackupManager.retrieve_to_temp(
        listed[0], target, cfg, str(tmp_path / "dl"), db=src_db
    )
    assert info["valid"] is True and info["counts"]["jobs"] == 1

    dst_db = JobDatabase(str(tmp_path / "dst.db"))
    dst_db.import_global_database(dl_path, merge_mode="replace")
    assert dst_db.get_job("cloud_j1")["name"] == "CloudTest"
    assert dst_db.get_setting("textwriter_draft") == "# Synced Note"
    src_db.close()
    dst_db.close()


def test_api_clients_and_oauth_pkce_loopback(tmp_path, monkeypatch):
    import core.cloud_backup as cb

    # 1. Google Drive API v3 client
    sample_file = tmp_path / "bkp.db"
    sample_file.write_bytes(b"SQLite format 3\x00dummy")

    def _fake_http(url, method="GET", headers=None, data=None, timeout=30.0):
        if "drive/v3/files?" in url and "orderBy" in url:
            return 200, json.dumps({"files": [{"id": "file_abc", "name": "bkp.db", "size": "22", "modifiedTime": "2026-12-11T10:00:00Z"}]}).encode(), {}
        if "drive/v3/files?q=" in url:
            return 200, json.dumps({"files": [{"id": "fld_123", "name": "HyperSetTools Backups"}]}).encode(), {}
        if "upload/drive/v3/files" in url and method == "POST":
            return 200, json.dumps({"id": "file_abc", "name": "bkp.db", "size": "22", "modifiedTime": "2026-12-11T10:00:00Z"}).encode(), {}
        if "alt=media" in url:
            return 200, b"SQLite format 3\x00dummy", {}
        if "content.dropboxapi.com/2/files/upload" in url:
            return 200, json.dumps({"name": "bkp.db", "path_lower": "/hypersettools backups/bkp.db", "size": 22, "server_modified": "2026-12-11T10:00:00Z"}).encode(), {}
        if "api.dropboxapi.com/2/files/list_folder" in url:
            return 200, json.dumps({"entries": [{".tag": "file", "name": "bkp.db", "path_lower": "/hypersettools backups/bkp.db", "size": 22, "server_modified": "2026-12-11T10:00:00Z"}]}).encode(), {}
        if "content.dropboxapi.com/2/files/download" in url:
            return 200, b"SQLite format 3\x00dummy", {}
        if method == "MKCOL":
            return 201, b"", {}
        if method == "PUT":
            return 201, b"", {}
        if method == "PROPFIND":
            xml = (
                '<?xml version="1.0"?><d:multistatus xmlns:d="DAV:">'
                '<d:response><d:href>/dav/bkp.db</d:href>'
                '<d:propstat><d:prop><d:getcontentlength>22</d:getcontentlength>'
                '<d:getlastmodified>Fri, 11 Dec 2026 10:00:00 GMT</d:getlastmodified>'
                '</d:prop></d:propstat></d:response></d:multistatus>'
            ).encode()
            return 207, xml, {}
        if method == "GET" and "webdav.example" in url:
            return 200, b"SQLite format 3\x00dummy", {}
        if "oauth2.googleapis.com/token" in url:
            return 200, json.dumps({"access_token": "gd_tok_new", "refresh_token": "ref_1", "expires_in": 3600}).encode(), {}
        raise AssertionError(f"Unexpected call: {method} {url}")

    monkeypatch.setattr(cb, "_http_request", _fake_http)

    gd = GoogleDriveApiClient("tok_gd")
    ent_gd = gd.upload_file(str(sample_file), "bkp.db")
    assert ent_gd.remote_ref == "file_abc"
    assert len(gd.list_backups()) == 1
    gd_dl = gd.download_file("file_abc", str(tmp_path / "gd_dl.db"))
    assert open(gd_dl, "rb").read().startswith(b"SQLite format 3")

    dbx = DropboxApiClient("tok_dbx")
    ent_dbx = dbx.upload_file(str(sample_file), "bkp.db")
    assert ent_dbx.name == "bkp.db"
    assert len(dbx.list_backups()) == 1
    dbx_dl = dbx.download_file(ent_dbx.remote_ref, str(tmp_path / "dbx_dl.db"))
    assert open(dbx_dl, "rb").read().startswith(b"SQLite format 3")

    wd = WebDAVClient("https://webdav.example/backups", "u", "p")
    assert wd.upload_file(str(sample_file), "bkp.db").name == "bkp.db"
    wd_list = wd.list_backups()
    assert len(wd_list) == 1 and wd_list[0].size_bytes == 22
    assert os.path.isfile(wd.download_file(wd_list[0].remote_ref, str(tmp_path / "wd_dl.db")))

    # 2. PKCE generator & Browser OAuth loopback simulation
    ver, ch = generate_pkce_pair()
    assert len(ver) >= 43 and "=" not in ch

    def _simulate_browser_redirect(auth_url: str) -> bool:
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(auth_url).query)
        cb_url = f"{qs['redirect_uri'][0]}?code=auth_code_99&state={qs['state'][0]}"
        import threading
        threading.Thread(target=lambda: urllib.request.urlopen(cb_url, timeout=5).read(), daemon=True).start()
        return True

    tok_res = run_browser_oauth_pkce(
        "google_drive",
        client_id="cid_test",
        timeout_seconds=5.0,
        open_browser_fn=_simulate_browser_redirect,
    )
    assert tok_res["access_token"] == "gd_tok_new"


def test_welcome_screen_cloud_backup_dialog_gui_upload_and_restore(qapp, tmp_path, monkeypatch):
    sync_root = tmp_path / "CloudSyncRoot"
    sync_root.mkdir()

    db_path = str(tmp_path / "gui_cloud.db")
    win = MainWindow(db_path=db_path)
    win.show()
    qapp.processEvents()

    # Dedicated Welcome Screen Cloud Backup button exists
    assert win.welcome_screen.btn_cloud_backup is not None
    assert win.welcome_screen.btn_cloud_backup.isVisible() is True

    # Seed state across apps, configure custom folder in DB
    win.db.create_job({"id": "j_cloud_gui", "name": "CloudJob", "input_file": "v.mp4"})
    cfg = load_cloud_config(win.db)
    cfg["custom_folder"] = str(sync_root)
    cfg["last_provider"] = "custom_folder"
    save_cloud_config(win.db, cfg)

    dlg = win.build_cloud_backup_dialog()
    idx_custom = dlg.combo_provider.findData("custom_folder")
    assert idx_custom >= 0
    dlg.combo_provider.setCurrentIndex(idx_custom)

    # Wait for initial auto-refresh triggered by dialog initialization / provider selection
    init_deadline = time.monotonic() + 5.0
    while dlg._busy and time.monotonic() < init_deadline:
        qapp.processEvents()
        time.sleep(0.02)
    assert not dlg._busy, f"Initial cloud refresh still busy: {dlg.lbl_status.text()}"

    # Upload snapshot asynchronously via WorkerTaskRunner
    dlg._on_upload_clicked()
    deadline = time.monotonic() + 8.0
    while (dlg._busy or dlg.table_backups.rowCount() == 0) and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.02)
    assert dlg.table_backups.rowCount() == 1, (
        f"Expected 1 uploaded backup row; got {dlg.table_backups.rowCount()} "
        f"(busy={dlg._busy}, status={dlg.lbl_status.text()})"
    )

    # Delete local job, then retrieve & restore from cloud list
    win.db.delete_job("j_cloud_gui")
    assert win.db.get_job("j_cloud_gui") is None

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: QMessageBox.Ok)

    dlg.table_backups.selectRow(0)
    dlg._on_retrieve_clicked()
    deadline2 = time.monotonic() + 8.0
    while (dlg._busy or win.db.get_job("j_cloud_gui") is None) and time.monotonic() < deadline2:
        qapp.processEvents()
        time.sleep(0.02)

    assert win.db.get_job("j_cloud_gui") is not None
    assert win.db.get_job("j_cloud_gui")["name"] == "CloudJob"
    dlg.close()
    win.close()
