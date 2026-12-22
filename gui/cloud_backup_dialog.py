"""Fluent Cloud Backup & Retrieve Dialog for Hyper Set Tools.

Provides one-place upload and restore across Google Drive, Dropbox, OneDrive,
iCloud Drive, WebDAV, and custom sync folders — using non-blocking background
workers (`WorkerTaskRunner`) so the UI remains responsive during cloud sync.
"""

from __future__ import annotations

import datetime
import os
import tempfile
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QFrame,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.cloud_backup import (
    BACKUP_FOLDER_NAME,
    CloudBackupEntry,
    CloudBackupManager,
    CloudBackupScheduler,
    CloudProviderTarget,
    detect_local_cloud_targets,
    load_cloud_config,
    run_browser_oauth_pkce,
    save_cloud_config,
)
from core.database import JobDatabase
from core.process_utils import open_path
from gui.components import FluentCard, SPACING, WorkerTaskRunner


def _fmt_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


class CloudBackupDialog(QDialog):
    """Unified Cloud Backup & Retrieve dialog for all 6 Hyper Set Tools workspaces."""

    backup_restored = Signal(dict)

    def __init__(
        self,
        db: JobDatabase,
        stage_export_fn: Callable[[str, str], None],
        import_file_fn: Callable[[str, str], Dict[str, Any]],
        worker_runner: Optional[WorkerTaskRunner] = None,
        parent: Optional[QWidget] = None,
    ):
        """
        Args:
            db: Active JobDatabase instance.
            stage_export_fn: Callback `(dest_path, fmt)` that flushes all 6 apps and exports `.db` or `.json`.
            import_file_fn: Callback `(src_path, merge_mode) -> result_dict` that imports & live-reloads apps.
            worker_runner: Optional shared WorkerTaskRunner from MainWindow.
        """
        super().__init__(parent)
        self.db = db
        self.stage_export_fn = stage_export_fn
        self.import_file_fn = import_file_fn
        self.worker_runner = worker_runner or WorkerTaskRunner(self)
        self.cfg = load_cloud_config(self.db)
        self.targets: List[CloudProviderTarget] = []
        self.current_entries: List[CloudBackupEntry] = []
        self._busy = False
        self._temp_dirs: List[tempfile.TemporaryDirectory] = []

        self.setWindowTitle("Cloud Backup & Retrieve — Google Drive, Dropbox, OneDrive & More")
        self.resize(860, 760)
        self.setMinimumSize(700, 620)

        self._build_ui()
        self._populate_providers()

    def closeEvent(self, event) -> None:
        for td in self._temp_dirs:
            try:
                td.cleanup()
            except Exception:
                pass
        self._temp_dirs.clear()
        super().closeEvent(event)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(SPACING["md"], SPACING["md"], SPACING["md"], SPACING["sm"])
        outer.setSpacing(SPACING["sm"])

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(0, 0, SPACING["xs"], 0)
        root.setSpacing(SPACING["sm"])

        # 1. Provider Selection & Connection Card
        card_conn = FluentCard(
            "☁️ Cloud Storage Destination",
            "Use auto-detected Google Drive / Dropbox / OneDrive sync folders (zero setup) or direct Browser OAuth / API tokens.",
        )
        card_conn._layout.setContentsMargins(4, 4, 4, 4)
        card_conn._layout.setSpacing(SPACING["xs"])

        prov_row = QHBoxLayout()
        prov_row.setSpacing(SPACING["sm"])
        lbl_p = QLabel("Provider:")
        lbl_p.setStyleSheet("font-weight: 600;")
        self.combo_provider = QComboBox()
        self.combo_provider.currentIndexChanged.connect(self._on_provider_changed)
        prov_row.addWidget(lbl_p)
        prov_row.addWidget(self.combo_provider, 1)

        self.btn_detect_again = QPushButton("🔍 Re-Detect")
        self.btn_detect_again.setCursor(Qt.PointingHandCursor)
        self.btn_detect_again.setToolTip("Scan system again for Google Drive, Dropbox, OneDrive, or iCloud folders")
        self.btn_detect_again.clicked.connect(self._populate_providers)
        prov_row.addWidget(self.btn_detect_again)
        card_conn.add_layout(prov_row)

        self.panel_stack = QStackedWidget()

        # Stack 0: Local / Custom Sync Folder
        pg_local = QWidget()
        l_lay = QVBoxLayout(pg_local)
        l_lay.setContentsMargins(0, SPACING["xs"], 0, 0)
        l_lay.setSpacing(SPACING["sm"])
        path_row = QHBoxLayout()
        path_row.setSpacing(SPACING["sm"])
        self.edit_local_folder = QLineEdit()
        self.edit_local_folder.setReadOnly(True)
        self.edit_local_folder.setPlaceholderText("Select or detect a cloud-synced folder...")
        self.btn_pick_custom = QPushButton("📁 Choose Folder...")
        self.btn_pick_custom.setCursor(Qt.PointingHandCursor)
        self.btn_pick_custom.clicked.connect(self._choose_custom_folder)
        self.btn_open_local = QPushButton("📂 Open")
        self.btn_open_local.setCursor(Qt.PointingHandCursor)
        self.btn_open_local.clicked.connect(self._open_current_local_folder)
        path_row.addWidget(self.edit_local_folder, 1)
        path_row.addWidget(self.btn_pick_custom)
        path_row.addWidget(self.btn_open_local)
        l_lay.addLayout(path_row)
        self.lbl_local_hint = QLabel("")
        self.lbl_local_hint.setObjectName("CardSub")
        self.lbl_local_hint.setWordWrap(True)
        l_lay.addWidget(self.lbl_local_hint)
        self.panel_stack.addWidget(pg_local)

        # Stack 1: Google Drive API (OAuth PKCE / Token)
        pg_gd = QWidget()
        gd_lay = QVBoxLayout(pg_gd)
        gd_lay.setContentsMargins(0, SPACING["xs"], 0, 0)
        gd_lay.setSpacing(SPACING["sm"])
        gd_r1 = QHBoxLayout()
        gd_r1.setSpacing(SPACING["sm"])
        self.edit_gd_client_id = QLineEdit(self.cfg["google_drive"].get("client_id", ""))
        self.edit_gd_client_id.setPlaceholderText("Google OAuth Desktop Client ID (optional if pasting token)")
        self.edit_gd_secret = QLineEdit(self.cfg["google_drive"].get("client_secret", ""))
        self.edit_gd_secret.setEchoMode(QLineEdit.Password)
        self.edit_gd_secret.setPlaceholderText("Client Secret (if required by OAuth client)")
        self.btn_gd_oauth = QPushButton("🌐 Browser Sign-In")
        self.btn_gd_oauth.setCursor(Qt.PointingHandCursor)
        self.btn_gd_oauth.clicked.connect(lambda: self._start_oauth("google_drive"))
        gd_r1.addWidget(self.edit_gd_client_id, 2)
        gd_r1.addWidget(self.edit_gd_secret, 1)
        gd_r1.addWidget(self.btn_gd_oauth)
        gd_lay.addLayout(gd_r1)

        gd_r2 = QHBoxLayout()
        gd_r2.setSpacing(SPACING["sm"])
        self.edit_gd_token = QLineEdit(self.cfg["google_drive"].get("access_token", ""))
        self.edit_gd_token.setEchoMode(QLineEdit.Password)
        self.edit_gd_token.setPlaceholderText("Google Drive Access Token (auto-filled after Browser Sign-In or paste here)")
        self.edit_gd_folder = QLineEdit(self.cfg["google_drive"].get("folder_name", BACKUP_FOLDER_NAME))
        self.edit_gd_folder.setMaximumWidth(180)
        self.edit_gd_folder.setPlaceholderText("Drive Folder Name")
        btn_gd_save = QPushButton("💾 Save")
        btn_gd_save.setCursor(Qt.PointingHandCursor)
        btn_gd_save.clicked.connect(self._save_api_fields)
        gd_r2.addWidget(self.edit_gd_token, 1)
        gd_r2.addWidget(self.edit_gd_folder)
        gd_r2.addWidget(btn_gd_save)
        gd_lay.addLayout(gd_r2)
        self.panel_stack.addWidget(pg_gd)

        # Stack 2: Dropbox API v2 (OAuth PKCE / Token)
        pg_dbx = QWidget()
        dbx_lay = QVBoxLayout(pg_dbx)
        dbx_lay.setContentsMargins(0, SPACING["xs"], 0, 0)
        dbx_lay.setSpacing(SPACING["sm"])
        dbx_r1 = QHBoxLayout()
        dbx_r1.setSpacing(SPACING["sm"])
        self.edit_dbx_app_key = QLineEdit(self.cfg["dropbox"].get("app_key", ""))
        self.edit_dbx_app_key.setPlaceholderText("Dropbox App Key (optional if pasting token)")
        self.edit_dbx_folder = QLineEdit(self.cfg["dropbox"].get("folder_path", f"/{BACKUP_FOLDER_NAME}"))
        self.edit_dbx_folder.setMaximumWidth(200)
        self.edit_dbx_folder.setPlaceholderText("/HyperSetTools Backups")
        self.btn_dbx_oauth = QPushButton("🌐 Browser Sign-In")
        self.btn_dbx_oauth.setCursor(Qt.PointingHandCursor)
        self.btn_dbx_oauth.clicked.connect(lambda: self._start_oauth("dropbox"))
        dbx_r1.addWidget(self.edit_dbx_app_key, 1)
        dbx_r1.addWidget(self.edit_dbx_folder)
        dbx_r1.addWidget(self.btn_dbx_oauth)
        dbx_lay.addLayout(dbx_r1)

        dbx_r2 = QHBoxLayout()
        dbx_r2.setSpacing(SPACING["sm"])
        self.edit_dbx_token = QLineEdit(self.cfg["dropbox"].get("access_token", ""))
        self.edit_dbx_token.setEchoMode(QLineEdit.Password)
        self.edit_dbx_token.setPlaceholderText("Dropbox Access Token (auto-filled after Browser Sign-In or paste here)")
        btn_dbx_save = QPushButton("💾 Save")
        btn_dbx_save.setCursor(Qt.PointingHandCursor)
        btn_dbx_save.clicked.connect(self._save_api_fields)
        dbx_r2.addWidget(self.edit_dbx_token, 1)
        dbx_r2.addWidget(btn_dbx_save)
        dbx_lay.addLayout(dbx_r2)
        self.panel_stack.addWidget(pg_dbx)

        # Stack 3: WebDAV (Nextcloud / ownCloud / NAS)
        pg_wd = QWidget()
        wd_lay = QVBoxLayout(pg_wd)
        wd_lay.setContentsMargins(0, SPACING["xs"], 0, 0)
        wd_lay.setSpacing(SPACING["sm"])
        self.edit_wd_url = QLineEdit(self.cfg["webdav"].get("url", ""))
        self.edit_wd_url.setPlaceholderText("WebDAV folder URL (e.g. https://cloud.example.com/remote.php/dav/files/user/HyperSetTools)")
        wd_lay.addWidget(self.edit_wd_url)
        wd_r2 = QHBoxLayout()
        wd_r2.setSpacing(SPACING["sm"])
        self.edit_wd_user = QLineEdit(self.cfg["webdav"].get("username", ""))
        self.edit_wd_user.setPlaceholderText("Username")
        self.edit_wd_pass = QLineEdit(self.cfg["webdav"].get("password", ""))
        self.edit_wd_pass.setEchoMode(QLineEdit.Password)
        self.edit_wd_pass.setPlaceholderText("Password / App Password")
        btn_wd_save = QPushButton("💾 Save")
        btn_wd_save.setCursor(Qt.PointingHandCursor)
        btn_wd_save.clicked.connect(self._save_api_fields)
        wd_r2.addWidget(self.edit_wd_user, 1)
        wd_r2.addWidget(self.edit_wd_pass, 1)
        wd_r2.addWidget(btn_wd_save)
        wd_lay.addLayout(wd_r2)
        self.panel_stack.addWidget(pg_wd)

        card_conn.add_widget(self.panel_stack)
        card_conn.sub_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.combo_provider.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.lbl_local_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.panel_stack.setFixedHeight(88)
        root.addWidget(card_conn)

        # 2. Upload Snapshot Card
        card_up = FluentCard(
            "⬆️ Upload Unified Global Backup (All 6 Apps)",
            "Flushes active workspaces cleanly via SQLite WAL and uploads your full backup snapshot.",
        )
        card_up._layout.setContentsMargins(4, 4, 4, 4)
        card_up._layout.setSpacing(SPACING["xs"])
        up_row = QHBoxLayout()
        up_row.setSpacing(SPACING["sm"])
        self.combo_format = QComboBox()
        self.combo_format.addItem("SQLite Database Snapshot (.db) — Recommended", "db")
        self.combo_format.addItem("Portable JSON Archive (.json)", "json")
        up_row.addWidget(self.combo_format, 1)

        self.btn_upload = QPushButton("☁️ Upload Backup Now")
        self.btn_upload.setObjectName("PrimaryBtn")
        self.btn_upload.setCursor(Qt.PointingHandCursor)
        self.btn_upload.clicked.connect(self._on_upload_clicked)
        up_row.addWidget(self.btn_upload)
        card_up.sub_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.combo_format.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        card_up.add_layout(up_row)
        root.addWidget(card_up)

        # 2b. Auto-Backup & Retention Schedule Card
        card_sched = FluentCard(
            "⏱️ Scheduled Auto-Backup & Retention",
            "Automatically upload periodic or on-exit snapshots to your active cloud provider and prune older files.",
        )
        card_sched._layout.setContentsMargins(4, 4, 4, 4)
        card_sched._layout.setSpacing(SPACING["xs"])
        sched_row = QHBoxLayout()
        sched_row.setSpacing(SPACING["sm"])
        sched_cfg = self.cfg.get("auto_schedule") or {}

        self.chk_auto_backup = QCheckBox("Enable Auto-Backup every")
        self.chk_auto_backup.setChecked(bool(sched_cfg.get("enabled", False)))
        sched_row.addWidget(self.chk_auto_backup)

        self.spin_auto_interval = QSpinBox()
        self.spin_auto_interval.setRange(5, 1440)
        self.spin_auto_interval.setValue(int(sched_cfg.get("interval_minutes", 60) or 60))
        self.spin_auto_interval.setSuffix(" min")
        sched_row.addWidget(self.spin_auto_interval)

        self.chk_auto_on_exit = QCheckBox("Backup on App Exit")
        self.chk_auto_on_exit.setChecked(bool(sched_cfg.get("on_exit", False)))
        sched_row.addWidget(self.chk_auto_on_exit)

        sched_row.addWidget(QLabel("Keep latest:"))
        self.spin_keep_last_n = QSpinBox()
        self.spin_keep_last_n.setRange(0, 500)
        self.spin_keep_last_n.setSpecialValueText("All (No Prune)")
        self.spin_keep_last_n.setValue(int(sched_cfg.get("keep_last_n", 10) or 0))
        sched_row.addWidget(self.spin_keep_last_n)

        self.btn_save_schedule = QPushButton("💾 Save Schedule")
        self.btn_save_schedule.setCursor(Qt.PointingHandCursor)
        self.btn_save_schedule.clicked.connect(self._save_schedule_settings)
        sched_row.addWidget(self.btn_save_schedule)
        card_sched.sub_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        card_sched.add_layout(sched_row)
        root.addWidget(card_sched)

        # 3. Retrieve & Restore Card
        card_list = FluentCard(
            "⬇️ Retrieve Backup Snapshot from Cloud",
            "Select any remote snapshot below to verify integrity and restore across all 6 apps.",
        )
        card_list._layout.setContentsMargins(4, 4, 4, 4)
        card_list._layout.setSpacing(SPACING["xs"])
        list_top = QHBoxLayout()
        list_top.setSpacing(SPACING["sm"])
        self.lbl_status = QLabel("Ready.")
        self.lbl_status.setObjectName("CardSub")
        list_top.addWidget(self.lbl_status, 1)

        self.btn_refresh = QPushButton("🔄 Refresh Backups")
        self.btn_refresh.setCursor(Qt.PointingHandCursor)
        self.btn_refresh.clicked.connect(self.refresh_backups)
        list_top.addWidget(self.btn_refresh)
        card_list.add_layout(list_top)

        self.table_backups = QTableWidget(0, 4)
        self.table_backups.setHorizontalHeaderLabels(["Backup File", "Modified", "Size", "Target"])
        self.table_backups.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_backups.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_backups.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_backups.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table_backups.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table_backups.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table_backups.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table_backups.setMinimumHeight(110)
        card_list._layout.addWidget(self.table_backups, 1)

        restore_row = QHBoxLayout()
        restore_row.setSpacing(SPACING["sm"])
        lbl_mode = QLabel("Restore Mode:")
        lbl_mode.setStyleSheet("font-weight: 600;")
        self.combo_restore_mode = QComboBox()
        self.combo_restore_mode.addItem("Replace All 6 Apps Data (Clean Restore)", "replace")
        self.combo_restore_mode.addItem("Merge With Existing Data (Preserve Local)", "merge")
        self.btn_retrieve = QPushButton("📥 Retrieve & Restore Selected")
        self.btn_retrieve.setObjectName("PrimaryBtn")
        self.btn_retrieve.setCursor(Qt.PointingHandCursor)
        self.btn_retrieve.clicked.connect(self._on_retrieve_clicked)
        restore_row.addWidget(lbl_mode)
        restore_row.addWidget(self.combo_restore_mode, 1)
        restore_row.addWidget(self.btn_retrieve)
        card_list.sub_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.lbl_status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.combo_restore_mode.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        card_list.add_layout(restore_row)
        root.addWidget(card_list, 1)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        btn_close = QPushButton("Close")
        btn_close.setMinimumWidth(100)
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        outer.addLayout(foot)

    # ------------------------------------------------------------------
    # Provider Discovery & Config Persistence
    # ------------------------------------------------------------------

    def _populate_providers(self) -> None:
        custom = self.cfg.get("custom_folder", "")
        local_targets = detect_local_cloud_targets(custom_folder=custom)

        all_targets: List[CloudProviderTarget] = list(local_targets)
        all_targets.extend([
            CloudProviderTarget(
                provider_id="api_gdrive",
                label="Google Drive (Browser OAuth / API Token)",
                kind="google_drive_api",
                location=self.cfg["google_drive"].get("folder_name", BACKUP_FOLDER_NAME),
                detected=bool(self.cfg["google_drive"].get("access_token")),
                hint="Direct upload/download via Google Drive API v3 (no desktop sync client needed)",
            ),
            CloudProviderTarget(
                provider_id="api_dropbox",
                label="Dropbox (Browser OAuth / API Token)",
                kind="dropbox_api",
                location=self.cfg["dropbox"].get("folder_path", f"/{BACKUP_FOLDER_NAME}"),
                detected=bool(self.cfg["dropbox"].get("access_token")),
                hint="Direct upload/download via Dropbox API v2 (no desktop sync client needed)",
            ),
            CloudProviderTarget(
                provider_id="webdav",
                label="WebDAV Cloud (Nextcloud / ownCloud / NAS)",
                kind="webdav",
                location=self.cfg["webdav"].get("url", ""),
                detected=bool(self.cfg["webdav"].get("url")),
                hint="Standard HTTPS WebDAV sync folder",
            ),
        ])
        if not any(t.provider_id == "custom_folder" for t in all_targets):
            all_targets.append(
                CloudProviderTarget(
                    provider_id="custom_folder",
                    label="Custom Sync / Cloud Folder...",
                    kind="local_folder",
                    location="",
                    detected=False,
                    hint="Pick any local Google Drive / Dropbox / OneDrive / NAS folder manually",
                )
            )

        self.targets = all_targets
        last_id = self.cfg.get("last_provider", "")
        sel_idx = 0
        self.combo_provider.blockSignals(True)
        self.combo_provider.clear()
        for idx, t in enumerate(self.targets):
            badge = " [Connected]" if t.detected else ""
            self.combo_provider.addItem(f"{t.label}{badge}", t.provider_id)
            if t.provider_id == last_id:
                sel_idx = idx
        self.combo_provider.setCurrentIndex(sel_idx)
        self.combo_provider.blockSignals(False)
        self._on_provider_changed(sel_idx)

    def _current_target(self) -> Optional[CloudProviderTarget]:
        idx = self.combo_provider.currentIndex()
        if 0 <= idx < len(self.targets):
            return self.targets[idx]
        return None

    def _on_provider_changed(self, _idx: int) -> None:
        t = self._current_target()
        if t is None:
            return
        self.cfg["last_provider"] = t.provider_id
        save_cloud_config(self.db, self.cfg)

        if t.kind == "local_folder":
            self.panel_stack.setCurrentIndex(0)
            self.edit_local_folder.setText(t.location)
            self.lbl_local_hint.setText(t.hint or "Select any local cloud-synced folder.")
            if t.location and os.path.isdir(os.path.dirname(t.location) or t.location):
                self.refresh_backups()
            else:
                self.current_entries = []
                self.table_backups.setRowCount(0)
                self.lbl_status.setText("Choose a folder or pick another provider.")
        elif t.kind == "google_drive_api":
            self.panel_stack.setCurrentIndex(1)
            self.table_backups.setRowCount(0)
            if self.edit_gd_token.text().strip():
                self.refresh_backups()
            else:
                self.lbl_status.setText("Sign in via Browser or paste a Google Drive Access Token, then Refresh.")
        elif t.kind == "dropbox_api":
            self.panel_stack.setCurrentIndex(2)
            self.table_backups.setRowCount(0)
            if self.edit_dbx_token.text().strip():
                self.refresh_backups()
            else:
                self.lbl_status.setText("Sign in via Browser or paste a Dropbox Access Token, then Refresh.")
        elif t.kind == "webdav":
            self.panel_stack.setCurrentIndex(3)
            self.table_backups.setRowCount(0)
            if self.edit_wd_url.text().strip():
                self.refresh_backups()
            else:
                self.lbl_status.setText("Enter WebDAV URL & credentials, save, then click Refresh Backups.")

    def _choose_custom_folder(self) -> None:
        start_dir = self.cfg.get("custom_folder") or os.path.expanduser("~")
        chosen = QFileDialog.getExistingDirectory(self, "Select Cloud Sync Folder", start_dir)
        if not chosen:
            return
        self.cfg["custom_folder"] = chosen
        self.cfg["last_provider"] = "custom_folder"
        save_cloud_config(self.db, self.cfg)
        self._populate_providers()

    def _open_current_local_folder(self) -> None:
        loc = self.edit_local_folder.text().strip()
        if not loc:
            return
        os.makedirs(loc, exist_ok=True)
        open_path(loc)

    def _save_api_fields(self) -> None:
        self.cfg["google_drive"]["client_id"] = self.edit_gd_client_id.text().strip()
        self.cfg["google_drive"]["client_secret"] = self.edit_gd_secret.text().strip()
        self.cfg["google_drive"]["access_token"] = self.edit_gd_token.text().strip()
        self.cfg["google_drive"]["folder_name"] = self.edit_gd_folder.text().strip() or BACKUP_FOLDER_NAME
        self.cfg["dropbox"]["app_key"] = self.edit_dbx_app_key.text().strip()
        self.cfg["dropbox"]["access_token"] = self.edit_dbx_token.text().strip()
        self.cfg["dropbox"]["folder_path"] = self.edit_dbx_folder.text().strip() or f"/{BACKUP_FOLDER_NAME}"
        self.cfg["webdav"]["url"] = self.edit_wd_url.text().strip()
        self.cfg["webdav"]["username"] = self.edit_wd_user.text().strip()
        self.cfg["webdav"]["password"] = self.edit_wd_pass.text()
        sched = self.cfg.setdefault("auto_schedule", {})
        sched["enabled"] = bool(self.chk_auto_backup.isChecked())
        sched["interval_minutes"] = int(self.spin_auto_interval.value())
        sched["on_exit"] = bool(self.chk_auto_on_exit.isChecked())
        sched["keep_last_n"] = int(self.spin_keep_last_n.value())
        sched["format"] = str(self.combo_format.currentData() or "db")
        save_cloud_config(self.db, self.cfg)
        self.lbl_status.setText("Cloud credentials & settings saved cleanly.")

    def _save_schedule_settings(self) -> None:
        self._save_api_fields()
        sched = self.cfg.get("auto_schedule") or {}
        keep_txt = "all snapshots" if int(sched.get("keep_last_n", 0)) == 0 else f"latest {sched['keep_last_n']}"
        self.lbl_status.setText(
            f"Auto-backup schedule saved (enabled={sched.get('enabled')}, every {sched.get('interval_minutes')}m, keep {keep_txt})."
        )

    # ------------------------------------------------------------------
    # Async Worker Actions
    # ------------------------------------------------------------------

    def _set_busy(self, busy: bool, status_msg: str = "") -> None:
        self._busy = busy
        for btn in (self.btn_upload, self.btn_refresh, self.btn_retrieve, self.btn_gd_oauth, self.btn_dbx_oauth):
            btn.setEnabled(not busy)
        if status_msg:
            self.lbl_status.setText(status_msg)

    def _start_oauth(self, provider: str) -> None:
        if self._busy:
            return
        self._save_api_fields()
        if provider == "google_drive":
            cid = self.cfg["google_drive"]["client_id"]
            csec = self.cfg["google_drive"]["client_secret"]
        else:
            cid = self.cfg["dropbox"]["app_key"]
            csec = ""

        if not cid:
            QMessageBox.warning(
                self,
                "Client ID / App Key Needed",
                "Enter your OAuth Desktop Client ID / App Key first (or paste an Access Token directly below).",
            )
            return

        self._set_busy(True, "Waiting for OAuth sign-in confirmation in your browser...")

        def _do_auth() -> Dict[str, Any]:
            return run_browser_oauth_pkce(provider, cid, client_secret=csec, timeout_seconds=120.0)

        def _done(tok: Dict[str, Any]) -> None:
            now = datetime.datetime.now(datetime.timezone.utc).timestamp()
            sect = self.cfg["google_drive" if provider == "google_drive" else "dropbox"]
            sect["access_token"] = tok.get("access_token", "")
            if tok.get("refresh_token"):
                sect["refresh_token"] = tok["refresh_token"]
            if tok.get("expires_in"):
                sect["token_expiry"] = int(now + int(tok["expires_in"]))
            save_cloud_config(self.db, self.cfg)
            if provider == "google_drive":
                self.edit_gd_token.setText(sect["access_token"])
            else:
                self.edit_dbx_token.setText(sect["access_token"])
            self._set_busy(False, "Connected via Browser OAuth! Loading backups...")
            self.refresh_backups()

        def _err(msg: str) -> None:
            self._set_busy(False, f"OAuth sign-in failed: {msg}")
            QMessageBox.warning(self, "Browser OAuth Sign-In Failed", msg)

        self.worker_runner.submit(_do_auth, on_result=_done, on_error=_err)

    def refresh_backups(self) -> None:
        if self._busy:
            return
        t = self._current_target()
        if t is None:
            return
        self._save_api_fields()
        if t.kind == "local_folder" and not t.location:
            self.lbl_status.setText("Click 'Choose Folder...' first to select a cloud folder.")
            return

        self._set_busy(True, f"Listing backups from {t.label}...")

        def _do_list() -> List[CloudBackupEntry]:
            return CloudBackupManager.list_backups(t, self.cfg, db=self.db)

        def _done(entries: List[CloudBackupEntry]) -> None:
            self._set_busy(False)
            self.current_entries = entries
            self.table_backups.setRowCount(len(entries))
            for idx, ent in enumerate(entries):
                self.table_backups.setItem(idx, 0, QTableWidgetItem(ent.name))
                self.table_backups.setItem(idx, 1, QTableWidgetItem(ent.modified_iso or "-"))
                self.table_backups.setItem(idx, 2, QTableWidgetItem(_fmt_size(ent.size_bytes)))
                self.table_backups.setItem(idx, 3, QTableWidgetItem(t.label))
            if entries:
                self.table_backups.selectRow(0)
                self.lbl_status.setText(f"Found {len(entries)} cloud backup snapshot(s).")
            else:
                self.lbl_status.setText("No backups found in this cloud location yet.")

        def _err(msg: str) -> None:
            self._set_busy(False, f"List error: {msg}")

        self.worker_runner.submit(_do_list, on_result=_done, on_error=_err)

    def _on_upload_clicked(self) -> None:
        if self._busy:
            return
        t = self._current_target()
        if t is None:
            return
        self._save_api_fields()
        if t.kind == "local_folder" and not t.location:
            self._choose_custom_folder()
            t = self._current_target()
            if t is None or not t.location:
                return

        fmt = str(self.combo_format.currentData() or "db")
        filename = CloudBackupManager.build_backup_filename(fmt)
        stage_dir = tempfile.TemporaryDirectory(prefix="hst_cloud_up_")
        self._temp_dirs.append(stage_dir)
        staged_path = os.path.join(stage_dir.name, filename)

        try:
            self.stage_export_fn(staged_path, fmt)
        except Exception as exc:
            QMessageBox.warning(self, "Export Staging Failed", str(exc))
            return

        self._set_busy(True, f"Uploading {filename} to {t.label}...")

        def _do_upload() -> CloudBackupEntry:
            entry = CloudBackupManager.upload_from_stage_file(staged_path, filename, t, self.cfg, db=self.db)
            keep = int((self.cfg.get("auto_schedule") or {}).get("keep_last_n") or 0)
            if keep > 0:
                CloudBackupManager.prune_old_backups(t, self.cfg, keep_last_n=keep, db=self.db)
            return entry

        def _done(ent: CloudBackupEntry) -> None:
            self._set_busy(False, f"Uploaded {ent.name} ({_fmt_size(ent.size_bytes)}) successfully.")
            self.refresh_backups()

        def _err(msg: str) -> None:
            self._set_busy(False, f"Upload failed: {msg}")
            QMessageBox.warning(self, "Cloud Upload Failed", msg)

        self.worker_runner.submit(_do_upload, on_result=_done, on_error=_err)

    def _on_retrieve_clicked(self) -> None:
        if self._busy:
            return
        row = self.table_backups.currentRow()
        if not (0 <= row < len(self.current_entries)):
            QMessageBox.information(self, "Select a Backup", "Please select a cloud backup row to retrieve and restore.")
            return
        t = self._current_target()
        if t is None:
            return
        ent = self.current_entries[row]
        mode = str(self.combo_restore_mode.currentData() or "replace")
        self._save_api_fields()

        dl_dir = tempfile.TemporaryDirectory(prefix="hst_cloud_dl_")
        self._temp_dirs.append(dl_dir)

        self._set_busy(True, f"Retrieving {ent.name} from {t.label}...")

        def _do_download():
            return CloudBackupManager.retrieve_to_temp(ent, t, self.cfg, dl_dir.name, db=self.db)

        def _done(res_tuple) -> None:
            local_path, info = res_tuple
            self._set_busy(False)
            c = info["counts"]
            ans = QMessageBox.question(
                self,
                "Confirm Cloud Backup Restore",
                f"Downloaded & verified {info['format'].upper()} backup:\n\"{ent.name}\"\n\n"
                f"• Video Jobs: {c.get('jobs', 0)}\n"
                f"• Spreadsheets (HyperSheets): {c.get('spreadsheets', 0)}\n"
                f"• Settings / Notes / Mantra Jaap: {c.get('app_settings', 0)} records\n\n"
                f"Restore Mode: {mode.upper()}\n"
                "(A safety snapshot of your current DB will be saved first.)\n\nProceed?",
                QMessageBox.Yes | QMessageBox.No,
            )
            if ans != QMessageBox.Yes:
                self.lbl_status.setText("Restore cancelled.")
                return
            try:
                res = self.import_file_fn(local_path, mode)
                self.backup_restored.emit(res)
                self.lbl_status.setText(f"Restored {ent.name} across all 6 apps!")
                QMessageBox.information(
                    self,
                    "Cloud Backup Restored",
                    f"Successfully restored \"{ent.name}\" ({mode.upper()}) and reloaded all 6 workspaces!",
                )
            except Exception as exc:
                self.lbl_status.setText(f"Restore failed: {exc}")
                QMessageBox.warning(self, "Restore Failed", str(exc))

        def _err(msg: str) -> None:
            self._set_busy(False, f"Retrieve failed: {msg}")
            QMessageBox.warning(self, "Cloud Retrieve Failed", msg)

        self.worker_runner.submit(_do_download, on_result=_done, on_error=_err)
