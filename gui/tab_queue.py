"""Queue & Job Creation View for Hyper Video Win."""

from __future__ import annotations
import os
import math
import tempfile
from typing import Optional, List, Dict, Any, Tuple
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QFileDialog, QSpinBox, QDoubleSpinBox, QCheckBox,
    QComboBox, QTableWidget, QTableWidgetItem, QHeaderView,
    QScrollArea, QFrame, QMessageBox, QInputDialog
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QPixmap, QPainter, QColor, QPen

from core.database import JobDatabase
from core.hardware import HardwareManager
from core.forecaster import DiskForecaster
from core.ffmpeg_engine import (
    VideoEngine,
    compute_target_video_bitrate_kbps,
    extract_preview_thumbnail,
    normalize_crop_preset,
)
from core.process_utils import open_path, find_ffmpeg_binary
from core.renamer_engine import RenamerEngine
from gui.components import FluentCard, StatusBadge, WorkerTaskRunner, format_number_human, get_current_theme

CROP_PRESET_ITEMS = [
    ("None", "none"),
    ("16:9 Landscape", "16:9"),
    ("9:16 Vertical", "9:16"),
    ("1:1 Square", "1:1"),
    ("4:3 Classic", "4:3"),
]

POST_QUEUE_ACTIONS = [
    ("Do Nothing", "none"),
    ("Play Notification Chime", "notify"),
    ("Open Output Folder", "open_folder"),
]

CHAIN_ACTIONS = [
    ("None", "none"),
    ("Auto-Rename Output (Renamer)", "renamer_preset"),
    ("Send to MP4Auto Folder", "mp4auto_drop"),
]


class _TrimTimelineWidget(QWidget):
    """Interactive visual trim scrubber bar: Left-click sets Trim In; Shift+Click or Right-click sets Trim Out."""
    trim_range_changed = Signal(float, float)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedHeight(22)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Click bar to set Trim In • Shift+Click or Right-Click to set Trim Out")
        self._total_sec: float = 60.0
        self._start_sec: float = 0.0
        self._end_sec: float = 0.0

    def set_range(self, start_sec: float, end_sec: float, total_sec: float = 0.0) -> None:
        base_total = max(1.0, float(total_sec or 0.0), float(end_sec or 0.0), float(start_sec or 0.0) + 1.0, 60.0)
        self._total_sec = base_total
        self._start_sec = max(0.0, min(base_total, float(start_sec or 0.0)))
        self._end_sec = max(0.0, min(base_total, float(end_sec or 0.0)))
        self.update()

    def mousePressEvent(self, event) -> None:
        w = max(1, self.width())
        ratio = max(0.0, min(1.0, float(event.position().x()) / float(w)))
        sec = round(ratio * self._total_sec, 2)
        is_end = (event.button() == Qt.RightButton) or bool(event.modifiers() & Qt.ShiftModifier)
        if is_end:
            new_start = min(self._start_sec, sec)
            new_end = max(sec, new_start + 0.1)
        else:
            new_start = sec
            new_end = self._end_sec if (self._end_sec <= 0 or self._end_sec > new_start) else 0.0
        self._start_sec = new_start
        self._end_sec = new_end
        self.update()
        self.trim_range_changed.emit(new_start, new_end)
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        r = self.rect().adjusted(1, 3, -1, -3)
        painter.setPen(QPen(QColor("#3C3C4A"), 1))
        painter.setBrush(QColor("#1B1D28"))
        painter.drawRoundedRect(r, 5, 5)
        span_end = self._end_sec if self._end_sec > self._start_sec else self._total_sec
        x1 = int(r.left() + (self._start_sec / self._total_sec) * r.width())
        x2 = int(r.left() + (span_end / self._total_sec) * r.width())
        sel_w = max(4, x2 - x1)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#38BDF8"))
        painter.drawRoundedRect(x1, r.top() + 1, sel_w, max(2, r.height() - 2), 4, 4)
        painter.end()


def _overlay_crop_guide(pm: QPixmap, crop_preset: str) -> QPixmap:
    """Draw visual target aspect crop reticle over preview pixmap without mutating the source."""
    if pm.isNull() or not crop_preset or crop_preset == "none":
        return pm
    ratios = {"16:9": 16.0 / 9.0, "9:16": 9.0 / 16.0, "1:1": 1.0, "4:3": 4.0 / 3.0}
    target_ar = ratios.get(crop_preset)
    if not target_ar:
        return pm
    out = QPixmap(pm)
    w, h = out.width(), out.height()
    if w <= 4 or h <= 4:
        return out
    cur_ar = w / float(h)
    if cur_ar > target_ar:
        ch = h - 4
        cw = max(8, int(round(ch * target_ar)))
    else:
        cw = w - 4
        ch = max(8, int(round(cw / target_ar)))
    cx = (w - cw) // 2
    cy = (h - ch) // 2
    p = QPainter(out)
    p.fillRect(0, 0, w, cy, QColor(0, 0, 0, 110))
    p.fillRect(0, cy + ch, w, h - (cy + ch), QColor(0, 0, 0, 110))
    p.fillRect(0, cy, cx, ch, QColor(0, 0, 0, 110))
    p.fillRect(cx + cw, cy, w - (cx + cw), ch, QColor(0, 0, 0, 110))
    p.setPen(QPen(QColor("#38BDF8"), 2, Qt.DashLine))
    p.drawRect(cx, cy, max(1, cw - 1), max(1, ch - 1))
    p.end()
    return out


class VideoDropLineEdit(QLineEdit):
    """File path input supporting drag-and-drop of single or multiple video files."""
    file_dropped = Signal(str)
    files_dropped = Signal(list)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setPlaceholderText("Select or drag & drop one or more video files here (MP4, MKV, MOV, AVI)...")

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent):
        urls = event.mimeData().urls()
        files = [u.toLocalFile() for u in urls if u.toLocalFile() and os.path.isfile(u.toLocalFile())]
        if len(files) == 1:
            self.setText(files[0])
            self.file_dropped.emit(files[0])
            self.files_dropped.emit(files)
        elif len(files) > 1:
            self.files_dropped.emit(files)

class TabQueue(QWidget):
    job_created = Signal(str, bool)  # (job_id, start_immediately)
    pause_requested = Signal(str)
    resume_requested = Signal(str)
    cancel_requested = Signal(str)
    retry_requested = Signal(str)
    delete_requested = Signal(str)
    inspect_requested = Signal(str)

    def __init__(
        self,
        db: JobDatabase,
        hardware_mgr: HardwareManager,
        parent: Optional[QWidget] = None
    ):
        super().__init__(parent)
        self.db = db
        self.hardware_mgr = hardware_mgr
        self._selected_files: List[str] = []
        self._presets_cache: List[Dict[str, Any]] = []
        self._active_chain_action: str = "none"
        self._chain_renamer_template: str = ""
        self._chain_mp4auto_folder: str = ""
        self._probed_input_duration: float = 0.0
        self._probed_input_path: str = ""
        self._disposed: bool = False
        self._preview_runner = WorkerTaskRunner(self)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 20, 20, 20)
        main_layout.setSpacing(16)

        # Scroll area for clean look on smaller screens
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll_content = QWidget()
        self.scroll_layout = QVBoxLayout(scroll_content)
        self.scroll_layout.setContentsMargins(0, 0, 0, 0)
        self.scroll_layout.setSpacing(16)

        self._build_job_creator_card()
        self._build_queue_card()

        scroll.setWidget(scroll_content)
        main_layout.addWidget(scroll)

        self.reload_from_db()
        self._update_effective_multiplier()

    def _build_job_creator_card(self) -> None:
        card = FluentCard("⚡ New Speed-Up & Concat Job", "Configure multi-round recursive speedup, join multiplier, audio limiter, and GPU acceleration")

        # 0. Saved Encoding Profiles Bar
        preset_row = QHBoxLayout()
        lbl_pr = QLabel("Encoding Profile:")
        lbl_pr.setStyleSheet("font-weight: 600; min-width: 95px;")
        self.combo_presets = QComboBox()
        self.combo_presets.currentIndexChanged.connect(self._on_preset_combo_changed)
        self.btn_save_preset = QPushButton("💾 Save Profile...")
        self.btn_save_preset.clicked.connect(self._prompt_save_preset)
        self.btn_delete_preset = QPushButton("🗑️ Delete")
        self.btn_delete_preset.clicked.connect(self._delete_selected_preset)
        preset_row.addWidget(lbl_pr)
        preset_row.addWidget(self.combo_presets, 1)
        preset_row.addWidget(self.btn_save_preset)
        preset_row.addWidget(self.btn_delete_preset)
        card.add_layout(preset_row)

        # 1. Input File(s) Picker
        file_layout = QHBoxLayout()
        lbl_in = QLabel("Input Video(s):")
        lbl_in.setStyleSheet("font-weight: 600; min-width: 95px;")
        self.input_edit = VideoDropLineEdit()
        self.input_edit.file_dropped.connect(self._on_file_selected)
        self.input_edit.files_dropped.connect(self.set_selected_input_files)
        self.input_edit.textChanged.connect(self._on_input_text_changed)

        btn_browse = QPushButton("📁 Browse Video(s)...")
        btn_browse.clicked.connect(self._browse_file)
        file_layout.addWidget(lbl_in)
        file_layout.addWidget(self.input_edit, 1)
        file_layout.addWidget(btn_browse)
        card.add_layout(file_layout)

        # 2. Output Folder Picker
        out_layout = QHBoxLayout()
        lbl_out = QLabel("Output Folder:")
        lbl_out.setStyleSheet("font-weight: 600; min-width: 95px;")
        self.output_edit = QLineEdit()
        self.output_edit.setPlaceholderText("Select destination folder for final video (Defaults to input folder)...")
        self.output_edit.textChanged.connect(self._on_output_text_changed)

        btn_browse_out = QPushButton("📂 Browse Folder...")
        btn_browse_out.clicked.connect(self._browse_output_dir)

        btn_open_out = QPushButton("↗️ Open Folder")
        btn_open_out.setToolTip("Open output directory in Windows Explorer")
        btn_open_out.clicked.connect(self._open_output_dir)

        out_layout.addWidget(lbl_out)
        out_layout.addWidget(self.output_edit, 1)
        out_layout.addWidget(btn_browse_out)
        out_layout.addWidget(btn_open_out)
        card.add_layout(out_layout)

        def_out = self.db.get_setting("default_output_dir", "")
        if def_out and os.path.isdir(def_out):
            self.output_edit.setText(def_out)

        # 2. Parameters Grid
        params_row1 = QHBoxLayout()
        params_row1.setSpacing(14)

        # Speed factor
        sp_layout = QVBoxLayout()
        lbl_sp = QLabel("Speed-Up Factor (e.g. 1000x):")
        lbl_sp.setStyleSheet("font-weight: 600;")
        self.spin_speed = QDoubleSpinBox()
        self.spin_speed.setRange(0.001, 1000000000000.0)
        self.spin_speed.setValue(1000.0)
        self.spin_speed.setDecimals(1)
        self.spin_speed.valueChanged.connect(self._update_effective_multiplier)
        sp_layout.addWidget(lbl_sp)
        sp_layout.addWidget(self.spin_speed)
        params_row1.addLayout(sp_layout)

        # Join times
        jn_layout = QVBoxLayout()
        lbl_jn = QLabel("Join Times (Copies per round):")
        lbl_jn.setStyleSheet("font-weight: 600;")
        self.spin_join = QSpinBox()
        self.spin_join.setRange(1, 2147483647)
        self.spin_join.setValue(10)
        self.spin_join.valueChanged.connect(self._update_effective_multiplier)
        jn_layout.addWidget(lbl_jn)
        jn_layout.addWidget(self.spin_join)
        params_row1.addLayout(jn_layout)

        # Full repeats
        rp_layout = QVBoxLayout()
        lbl_rp = QLabel("Full Repeats (Rounds):")
        lbl_rp.setStyleSheet("font-weight: 600;")
        self.spin_repeats = QSpinBox()
        self.spin_repeats.setRange(1, 2147483647)
        self.spin_repeats.setValue(2)
        self.spin_repeats.valueChanged.connect(self._update_effective_multiplier)
        rp_layout.addWidget(lbl_rp)
        rp_layout.addWidget(self.spin_repeats)
        params_row1.addLayout(rp_layout)

        card.add_layout(params_row1)

        # Effective calculation banner
        self.lbl_effective = QLabel("📊 Effective Multiplier: 100 copies (1.000 × 10²)")
        self.lbl_effective.setObjectName("EffectiveMultiplierBanner")
        card.add_widget(self.lbl_effective)

        # 3. Audio & GPU Options
        options_row = QHBoxLayout()
        options_row.setSpacing(14)

        # Audio settings group
        audio_frame = QFrame()
        audio_frame.setObjectName("NestedOptionsFrame")
        audio_vbox = QVBoxLayout(audio_frame)
        audio_vbox.setSpacing(8)

        lbl_audio_hdr = QLabel("🎵 Audio Processing & Limiter")
        lbl_audio_hdr.setStyleSheet("font-weight: 700; color: #0078D4;")
        audio_vbox.addWidget(lbl_audio_hdr)

        self.chk_audio = QCheckBox("Include Audio Track")
        self.chk_audio.setChecked(True)
        self.chk_audio.toggled.connect(self._update_target_bitrate_hint)
        audio_vbox.addWidget(self.chk_audio)

        boost_hbox = QHBoxLayout()
        lbl_boost = QLabel("Volume Boost:")
        self.spin_boost = QSpinBox()
        self.spin_boost.setRange(0, 2147483647)
        self.spin_boost.setValue(150)
        self.spin_boost.setSuffix("%")
        boost_hbox.addWidget(lbl_boost)
        boost_hbox.addWidget(self.spin_boost)
        audio_vbox.addLayout(boost_hbox)

        self.chk_limiter = QCheckBox("True-Peak Studio Limiter (0 dBFS Anti-Clip)")
        self.chk_limiter.setChecked(True)
        audio_vbox.addWidget(self.chk_limiter)

        self.chk_loudnorm = QCheckBox("EBU R128 Dynamic Loudness Leveling")
        self.chk_loudnorm.setChecked(False)
        audio_vbox.addWidget(self.chk_loudnorm)

        options_row.addWidget(audio_frame, 1)

        # Hardware & Acceleration group
        hw_frame = QFrame()
        hw_frame.setObjectName("NestedOptionsFrame")
        hw_vbox = QVBoxLayout(hw_frame)
        hw_vbox.setSpacing(8)

        lbl_hw_hdr = QLabel("🚀 Hardware Acceleration & Encoder")
        lbl_hw_hdr.setStyleSheet("font-weight: 700; color: #0078D4;")
        hw_vbox.addWidget(lbl_hw_hdr)

        # Device selector
        dev_hbox = QHBoxLayout()
        lbl_dev = QLabel("Target GPU:")
        self.combo_device = QComboBox()
        self.combo_device.addItem("Auto (Load-Balanced Multi-GPU)")
        for d in self.hardware_mgr.devices:
            self.combo_device.addItem(d.display_name)
        dev_hbox.addWidget(lbl_dev)
        dev_hbox.addWidget(self.combo_device, 1)
        hw_vbox.addLayout(dev_hbox)

        # Codec selector
        codec_hbox = QHBoxLayout()
        lbl_codec = QLabel("Codec:")
        self.combo_codec = QComboBox()
        self.combo_codec.addItems(["auto", "h264_nvenc", "hevc_nvenc", "h264_amf", "hevc_amf", "h264_qsv", "libx264", "libx265"])
        codec_hbox.addWidget(lbl_codec)
        codec_hbox.addWidget(self.combo_codec, 1)
        hw_vbox.addLayout(codec_hbox)

        # Preset & Quality
        preset_hbox = QHBoxLayout()
        lbl_preset = QLabel("Preset:")
        self.combo_preset = QComboBox()
        self.combo_preset.addItems(["ultrafast", "fast", "medium", "slow"])
        self.combo_preset.setCurrentText("fast")
        preset_hbox.addWidget(lbl_preset)
        preset_hbox.addWidget(self.combo_preset)

        lbl_crf = QLabel("CRF/CQ:")
        self.spin_crf = QSpinBox()
        self.spin_crf.setRange(0, 63)
        self.spin_crf.setValue(28)
        preset_hbox.addWidget(lbl_crf)
        preset_hbox.addWidget(self.spin_crf)
        hw_vbox.addLayout(preset_hbox)

        options_row.addWidget(hw_frame, 1)
        card.add_layout(options_row)

        # 3b. Pre-Queue Trim, Crop & Target Size Controls
        pre_frame = QFrame()
        pre_frame.setObjectName("NestedOptionsFrame")
        pre_hbox = QHBoxLayout(pre_frame)
        pre_hbox.setSpacing(14)

        pre_controls_col = QVBoxLayout()
        pre_controls_col.setSpacing(8)
        lbl_pre_hdr = QLabel("✂️ Pre-Queue Trim, Crop & Target Size")
        lbl_pre_hdr.setStyleSheet("font-weight: 700; color: #0078D4;")
        pre_controls_col.addWidget(lbl_pre_hdr)

        trim_crop_row = QHBoxLayout()
        trim_crop_row.setSpacing(10)

        trim_crop_row.addWidget(QLabel("Trim In:"))
        self.spin_trim_start = QDoubleSpinBox()
        self.spin_trim_start.setRange(0.0, 86400.0)
        self.spin_trim_start.setDecimals(2)
        self.spin_trim_start.setSingleStep(0.5)
        self.spin_trim_start.setSuffix(" s")
        self.spin_trim_start.setToolTip("Start timestamp in seconds (0 = from beginning)")
        self.spin_trim_start.valueChanged.connect(self._update_target_bitrate_hint)
        trim_crop_row.addWidget(self.spin_trim_start)

        trim_crop_row.addWidget(QLabel("Trim Out:"))
        self.spin_trim_end = QDoubleSpinBox()
        self.spin_trim_end.setRange(0.0, 86400.0)
        self.spin_trim_end.setDecimals(2)
        self.spin_trim_end.setSingleStep(0.5)
        self.spin_trim_end.setSuffix(" s")
        self.spin_trim_end.setSpecialValueText("End")
        self.spin_trim_end.setToolTip("End timestamp in seconds (0 / End = full video)")
        self.spin_trim_end.valueChanged.connect(self._update_target_bitrate_hint)
        trim_crop_row.addWidget(self.spin_trim_end)

        trim_crop_row.addWidget(QLabel("Crop:"))
        self.combo_crop_preset = QComboBox()
        for label, key in CROP_PRESET_ITEMS:
            self.combo_crop_preset.addItem(label, key)
        self.combo_crop_preset.currentIndexChanged.connect(self._refresh_preview_crop_overlay)
        trim_crop_row.addWidget(self.combo_crop_preset)

        self.btn_preview_frame = QPushButton("🎞️ Preview Frame")
        self.btn_preview_frame.setToolTip("Extract a thumbnail preview frame at the Trim In timestamp")
        self.btn_preview_frame.clicked.connect(self._preview_frame_clicked)
        trim_crop_row.addWidget(self.btn_preview_frame)

        pre_controls_col.addLayout(trim_crop_row)

        self.trim_timeline = _TrimTimelineWidget()
        self.trim_timeline.trim_range_changed.connect(self._on_timeline_trim_changed)
        self.spin_trim_start.valueChanged.connect(self._sync_timeline_from_spins)
        self.spin_trim_end.valueChanged.connect(self._sync_timeline_from_spins)
        pre_controls_col.addWidget(self.trim_timeline)

        smart_row = QHBoxLayout()
        smart_row.setSpacing(12)
        self.chk_lossless_cut = QCheckBox("Lossless Smart Cut (-c copy)")
        self.chk_lossless_cut.setToolTip("Zero re-encode stream copy when Speed = 1.0x, Crop = None, Target MB = 0, and Trim range is set")
        self.chk_use_hwaccel = QCheckBox("HW Decode (-hwaccel)")
        self.chk_use_hwaccel.setToolTip("Enable GPU hardware frame decoding (CUDA / D3D11VA / VideoToolbox) when matching GPU encoder is used")
        smart_row.addWidget(self.chk_lossless_cut)
        smart_row.addWidget(self.chk_use_hwaccel)
        smart_row.addStretch(1)
        pre_controls_col.addLayout(smart_row)

        self._raw_preview_pixmap: Optional[QPixmap] = None

        target_row = QHBoxLayout()
        target_row.setSpacing(10)
        target_row.addWidget(QLabel("Target Size MB:"))
        self.spin_target_mb = QDoubleSpinBox()
        self.spin_target_mb.setRange(0.0, 1000000.0)
        self.spin_target_mb.setDecimals(1)
        self.spin_target_mb.setSingleStep(5.0)
        self.spin_target_mb.setSuffix(" MB")
        self.spin_target_mb.setSpecialValueText("0 MB (CRF/CQ)")
        self.spin_target_mb.setToolTip("0 = Use CRF/CQ quality; > 0 = compute target video bitrate")
        self.spin_target_mb.valueChanged.connect(self._update_target_bitrate_hint)
        target_row.addWidget(self.spin_target_mb)

        self.lbl_target_bitrate_hint = QLabel("Rate Control: CRF/CQ quality mode (Target MB = 0)")
        self.lbl_target_bitrate_hint.setObjectName("CardSub")
        target_row.addWidget(self.lbl_target_bitrate_hint, 1)
        pre_controls_col.addLayout(target_row)

        pre_hbox.addLayout(pre_controls_col, 1)

        self.lbl_preview_thumb = QLabel("No preview")
        self.lbl_preview_thumb.setFixedSize(160, 90)
        self.lbl_preview_thumb.setAlignment(Qt.AlignCenter)
        self.lbl_preview_thumb.setStyleSheet(
            "border: 1px solid #3c3c3c; border-radius: 6px; font-size: 11px; color: #888888;"
        )
        pre_hbox.addWidget(self.lbl_preview_thumb)

        card.add_widget(pre_frame)

        # 4. Disk Space Forecasting Box
        self.lbl_forecast = QLabel("💾 Disk Space Forecast: Select an input file to preview required storage.")
        self.lbl_forecast.setStyleSheet("""
            background-color: #202020;
            border: 1px solid #3c3c3c;
            border-radius: 6px;
            color: #A6A6A6;
            padding: 8px 12px;
            font-size: 12px;
        """)
        card.add_widget(self.lbl_forecast)

        # 5. Per-Job After Encode Chain (Headless Auto-Chain)
        chain_row = QHBoxLayout()
        chain_row.setSpacing(8)
        lbl_chain = QLabel("After Encode Chain:")
        lbl_chain.setStyleSheet("font-weight: 600; min-width: 95px;")
        self.combo_chain_action = QComboBox()
        for label, key in CHAIN_ACTIONS:
            self.combo_chain_action.addItem(label, key)
        self.combo_chain_action.currentIndexChanged.connect(self._on_chain_action_changed)

        self.combo_chain_preset = QComboBox()
        self.combo_chain_preset.setToolTip("Select a saved HyperBatch Renamer preset (or Custom Template)")

        self.edit_chain_param = QLineEdit()
        self.edit_chain_param.textChanged.connect(self._on_chain_param_text_changed)
        self.btn_chain_browse = QPushButton("📂")
        self.btn_chain_browse.setToolTip("Browse MP4Auto target folder")
        self.btn_chain_browse.setFixedWidth(34)
        self.btn_chain_browse.clicked.connect(self._browse_chain_folder)

        self.chk_chain_trigger = QCheckBox("Auto-Merge Cycle")
        self.chk_chain_trigger.setToolTip("Run one headless MP4Auto cumulative merge cycle after copying output")

        chain_row.addWidget(lbl_chain)
        chain_row.addWidget(self.combo_chain_action)
        chain_row.addWidget(self.combo_chain_preset)
        chain_row.addWidget(self.edit_chain_param, 1)
        chain_row.addWidget(self.btn_chain_browse)
        chain_row.addWidget(self.chk_chain_trigger)
        card.add_layout(chain_row)
        self._on_chain_action_changed()

        # 6. Completion Action & Action Buttons
        btn_row = QHBoxLayout()
        lbl_post = QLabel("When Queue Finishes:")
        lbl_post.setStyleSheet("font-weight: 600;")
        self.combo_post_action = QComboBox()
        for label, key in POST_QUEUE_ACTIONS:
            self.combo_post_action.addItem(label, key)
        self.combo_post_action.currentIndexChanged.connect(self._on_post_action_changed)
        btn_row.addWidget(lbl_post)
        btn_row.addWidget(self.combo_post_action)
        btn_row.addStretch()

        self.btn_queue_only = QPushButton("➕ Add to Queue")
        self.btn_queue_only.clicked.connect(lambda: self._create_job_clicked(start_now=False))
        btn_row.addWidget(self.btn_queue_only)

        self.btn_start_now = QPushButton("⚡ Start Processing Now")
        self.btn_start_now.setObjectName("PrimaryBtn")
        self.btn_start_now.setFixedHeight(34)
        self.btn_start_now.clicked.connect(lambda: self._create_job_clicked(start_now=True))
        btn_row.addWidget(self.btn_start_now)

        card.add_layout(btn_row)
        self.scroll_layout.addWidget(card)

    def _build_queue_card(self) -> None:
        card = FluentCard("📋 Processing Queue & Recent Jobs", "Active, queued, and historical job execution pipeline")

        # Top controls row: Clear Finished Jobs & Refresh
        tbl_ctrls = QHBoxLayout()
        tbl_ctrls.addStretch()

        btn_clear_finished = QPushButton("🗑️ Clear Finished Jobs")
        btn_clear_finished.setObjectName("TableActionBtnDanger")
        btn_clear_finished.setToolTip("Remove all completed, failed, and cancelled entries from the table")
        btn_clear_finished.clicked.connect(self._clear_finished_jobs)
        tbl_ctrls.addWidget(btn_clear_finished)

        btn_refresh_q = QPushButton("🔄 Refresh")
        btn_refresh_q.setObjectName("TableActionBtn")
        btn_refresh_q.setToolTip("Refresh job queue list")
        btn_refresh_q.clicked.connect(self.refresh_queue)
        tbl_ctrls.addWidget(btn_refresh_q)
        card.add_layout(tbl_ctrls)

        self.table = QTableWidget()
        self.table.setColumnCount(7)
        self.table.setHorizontalHeaderLabels([
            "Job Name", "Rounds", "Multiplier", "Assigned GPU", "Progress", "Status", "Actions"
        ])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeToContents)
        self.table.setMinimumHeight(240)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.itemDoubleClicked.connect(self._on_table_double_clicked)
        card.add_widget(self.table)

        self.scroll_layout.addWidget(card)

    def _clear_finished_jobs(self) -> None:
        self.db.clear_all_history()
        self.refresh_queue()

    def _on_table_double_clicked(self, item: QTableWidgetItem) -> None:
        row = item.row()
        jobs = self.db.get_all_jobs()
        if 0 <= row < len(jobs):
            self.inspect_requested.emit(jobs[row]["id"])

    def _browse_file(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Video File(s)",
            "",
            "Video Files (*.mp4 *.mkv *.mov *.avi *.webm *.ts *.flv);;All Files (*.*)"
        )
        if paths:
            self.set_selected_input_files(paths)

    def set_selected_input_files(self, paths: List[str]) -> None:
        valid = [p for p in paths if p and os.path.isfile(p)]
        self._selected_files = valid
        if len(valid) == 1:
            self.input_edit.blockSignals(True)
            self.input_edit.setText(valid[0])
            self.input_edit.blockSignals(False)
            self._on_file_selected(valid[0])
        elif len(valid) > 1:
            names = ", ".join(os.path.basename(p) for p in valid[:2])
            extra = f" (+{len(valid) - 2} more)" if len(valid) > 2 else ""
            self.input_edit.blockSignals(True)
            self.input_edit.setText(f"[{len(valid)} files selected] {names}{extra}")
            self.input_edit.blockSignals(False)
            if not self.output_edit.text().strip():
                self.output_edit.setText(os.path.dirname(valid[0]))
            self._update_forecast()

    def get_selected_input_files(self) -> List[str]:
        if len(self._selected_files) > 1:
            return [p for p in self._selected_files if os.path.isfile(p)]
        raw = self.input_edit.text().strip()
        if os.path.isfile(raw):
            return [raw]
        if self._selected_files:
            return [p for p in self._selected_files if os.path.isfile(p)]
        return []

    def reload_presets(self) -> None:
        self._presets_cache = self.db.list_video_presets()
        self.combo_presets.blockSignals(True)
        cur_id = self.combo_presets.currentData()
        self.combo_presets.clear()
        self.combo_presets.addItem("-- Custom / Current Settings --", "")
        for p in self._presets_cache:
            self.combo_presets.addItem(p["name"], p["id"])
        if cur_id:
            idx = self.combo_presets.findData(cur_id)
            if idx >= 0:
                self.combo_presets.setCurrentIndex(idx)
        self.combo_presets.blockSignals(False)

    def reload_chain_presets(self) -> None:
        presets = RenamerEngine.load_presets(self.db)
        cur_name = self.combo_chain_preset.currentData() if hasattr(self, "combo_chain_preset") else ""
        self.combo_chain_preset.blockSignals(True)
        self.combo_chain_preset.clear()
        self.combo_chain_preset.addItem("-- Custom Template --", "")
        for p in presets:
            pname = str(p.get("name", "")).strip()
            if pname:
                self.combo_chain_preset.addItem(pname, pname)
        if cur_name:
            idx = self.combo_chain_preset.findData(cur_name)
            if idx >= 0:
                self.combo_chain_preset.setCurrentIndex(idx)
        self.combo_chain_preset.blockSignals(False)

    def _on_chain_param_text_changed(self, text: str) -> None:
        if self._active_chain_action == "renamer_preset":
            self._chain_renamer_template = text.strip()
        elif self._active_chain_action == "mp4auto_drop":
            self._chain_mp4auto_folder = text.strip()

    def _on_chain_action_changed(self) -> None:
        prev_action = self._active_chain_action
        if prev_action == "renamer_preset":
            self._chain_renamer_template = self.edit_chain_param.text().strip()
        elif prev_action == "mp4auto_drop":
            self._chain_mp4auto_folder = self.edit_chain_param.text().strip()

        action = str(self.combo_chain_action.currentData() or "none")
        self._active_chain_action = action
        is_renamer = action == "renamer_preset"
        is_mp4auto = action == "mp4auto_drop"
        self.combo_chain_preset.setVisible(is_renamer)
        self.edit_chain_param.setVisible(is_renamer or is_mp4auto)
        self.btn_chain_browse.setVisible(is_mp4auto)
        self.chk_chain_trigger.setVisible(is_mp4auto)

        self.edit_chain_param.blockSignals(True)
        if is_renamer:
            self.edit_chain_param.setPlaceholderText("Optional template override (e.g. {prefix}{name})")
            self.edit_chain_param.setText(self._chain_renamer_template)
        elif is_mp4auto:
            self.edit_chain_param.setPlaceholderText("Target MP4Auto folder (defaults to MP4Auto setting)...")
            if not self._chain_mp4auto_folder:
                self._chain_mp4auto_folder = (
                    self.db.get_setting("mp4auto_source_folder", "")
                    or self.db.get_setting("mp4auto_folder", "")
                ).strip()
            self.edit_chain_param.setText(self._chain_mp4auto_folder)
        else:
            self.edit_chain_param.clear()
        self.edit_chain_param.blockSignals(False)

    def _browse_chain_folder(self) -> None:
        start_dir = self.edit_chain_param.text().strip()
        if not start_dir or not os.path.isdir(start_dir):
            start_dir = self.output_edit.text().strip()
        chosen = QFileDialog.getExistingDirectory(self, "Select MP4Auto Target Folder", start_dir)
        if chosen:
            self.edit_chain_param.setText(chosen)

    def get_chain_config(self) -> Tuple[str, Dict[str, Any]]:
        action = str(self.combo_chain_action.currentData() or "none")
        if action == "renamer_preset":
            cfg: Dict[str, Any] = {}
            preset_name = str(self.combo_chain_preset.currentData() or "").strip()
            param_text = self._chain_renamer_template if self._active_chain_action != "renamer_preset" else self.edit_chain_param.text().strip()
            if preset_name:
                cfg["preset_name"] = preset_name
            if param_text:
                cfg["template"] = param_text
            return action, cfg
        if action == "mp4auto_drop":
            cfg = {}
            target_dir = self._chain_mp4auto_folder if self._active_chain_action != "mp4auto_drop" else self.edit_chain_param.text().strip()
            if target_dir:
                cfg["target_folder"] = target_dir
            if self.chk_chain_trigger.isChecked():
                cfg["trigger_cycle"] = True
            return action, cfg
        return "none", {}

    def reload_from_db(self) -> None:
        self.reload_presets()
        self.reload_chain_presets()
        post_act = (self.db.get_setting("post_queue_action", "none") or "none").lower()
        self.combo_post_action.blockSignals(True)
        idx = self.combo_post_action.findData(post_act)
        self.combo_post_action.setCurrentIndex(idx if idx >= 0 else 0)
        self.combo_post_action.blockSignals(False)
        self.refresh_queue()

    def _on_post_action_changed(self, index: int) -> None:
        act = (self.combo_post_action.itemData(index) or "none").lower()
        self.db.set_setting("post_queue_action", act)

    def save_current_preset(self, name: str, preset_id: Optional[str] = None) -> str:
        cfg = {
            "speed_factor": float(self.spin_speed.value()),
            "join_times": int(self.spin_join.value()),
            "full_repeats": int(self.spin_repeats.value()),
            "include_audio": bool(self.chk_audio.isChecked()),
            "audio_boost_percent": int(self.spin_boost.value()),
            "audio_limiter": bool(self.chk_limiter.isChecked()),
            "audio_loudnorm": bool(self.chk_loudnorm.isChecked()),
            "assigned_gpu": self.combo_device.currentText(),
            "codec": self.combo_codec.currentText(),
            "preset": self.combo_preset.currentText(),
            "crf": int(self.spin_crf.value()),
            "trim_start_sec": float(self.spin_trim_start.value()),
            "trim_end_sec": float(self.spin_trim_end.value()),
            "crop_preset": str(self.combo_crop_preset.currentData() or "none"),
            "target_size_mb": float(self.spin_target_mb.value()),
            "lossless_cut": bool(self.chk_lossless_cut.isChecked()),
            "use_hwaccel": bool(self.chk_use_hwaccel.isChecked()),
        }
        pid = self.db.save_video_preset(preset_id, name, cfg)
        self.reload_presets()
        idx = self.combo_presets.findData(pid)
        if idx >= 0:
            self.combo_presets.blockSignals(True)
            self.combo_presets.setCurrentIndex(idx)
            self.combo_presets.blockSignals(False)
        return pid

    def apply_preset(self, cfg: Dict[str, Any]) -> None:
        """Apply a preset config dictionary to Queue controls."""
        if "speed_factor" in cfg:
            self.spin_speed.setValue(float(cfg["speed_factor"]))
        if "join_times" in cfg:
            self.spin_join.setValue(int(cfg["join_times"]))
        if "full_repeats" in cfg:
            self.spin_repeats.setValue(int(cfg["full_repeats"]))
        if "include_audio" in cfg:
            self.chk_audio.setChecked(bool(cfg["include_audio"]))
        if "audio_boost_percent" in cfg:
            self.spin_boost.setValue(int(cfg["audio_boost_percent"]))
        if "audio_limiter" in cfg:
            self.chk_limiter.setChecked(bool(cfg["audio_limiter"]))
        if "audio_loudnorm" in cfg:
            self.chk_loudnorm.setChecked(bool(cfg["audio_loudnorm"]))
        if cfg.get("assigned_gpu"):
            idx = self.combo_device.findText(str(cfg["assigned_gpu"]))
            if idx >= 0:
                self.combo_device.setCurrentIndex(idx)
        if cfg.get("codec"):
            self.combo_codec.setCurrentText(str(cfg["codec"]))
        if cfg.get("preset"):
            self.combo_preset.setCurrentText(str(cfg["preset"]))
        if "crf" in cfg:
            self.spin_crf.setValue(int(cfg["crf"]))
        if "trim_start_sec" in cfg:
            self.spin_trim_start.setValue(max(0.0, float(cfg["trim_start_sec"] or 0.0)))
        if "trim_end_sec" in cfg:
            self.spin_trim_end.setValue(max(0.0, float(cfg["trim_end_sec"] or 0.0)))
        if "crop_preset" in cfg:
            crop_key = normalize_crop_preset(cfg.get("crop_preset"))
            cidx = self.combo_crop_preset.findData(crop_key)
            if cidx >= 0:
                self.combo_crop_preset.setCurrentIndex(cidx)
        if "target_size_mb" in cfg:
            self.spin_target_mb.setValue(max(0.0, float(cfg["target_size_mb"] or 0.0)))
        if "lossless_cut" in cfg:
            self.chk_lossless_cut.setChecked(bool(cfg["lossless_cut"]))
        if "use_hwaccel" in cfg:
            self.chk_use_hwaccel.setChecked(bool(cfg["use_hwaccel"]))
        self._sync_timeline_from_spins()
        self._update_target_bitrate_hint()

    def apply_preset_by_id(self, preset_id: str) -> bool:
        match = next((p for p in self._presets_cache if p["id"] == preset_id), None)
        if not match:
            self._presets_cache = self.db.list_video_presets()
            match = next((p for p in self._presets_cache if p["id"] == preset_id), None)
        if not match:
            return False
        self.apply_preset(match.get("config", {}))
        return True

    def _on_preset_combo_changed(self, index: int) -> None:
        pid = self.combo_presets.itemData(index)
        if pid:
            self.apply_preset_by_id(str(pid))

    def _prompt_save_preset(self) -> None:
        cur_name = ""
        if self.combo_presets.currentData():
            cur_name = self.combo_presets.currentText()
        name, ok = QInputDialog.getText(self, "Save Encoding Profile", "Profile name:", text=cur_name)
        if ok and name.strip():
            self.save_current_preset(name.strip())

    def _delete_selected_preset(self) -> None:
        pid = self.combo_presets.currentData()
        if pid and self.db.delete_video_preset(str(pid)):
            self.reload_presets()

    def _browse_output_dir(self) -> None:
        start_dir = self.output_edit.text().strip()
        if not start_dir or not os.path.isdir(start_dir):
            in_file = self.input_edit.text().strip()
            start_dir = os.path.dirname(in_file) if os.path.isfile(in_file) else ""

        dir_path = QFileDialog.getExistingDirectory(self, "Select Output Directory", start_dir)
        if dir_path:
            self.output_edit.setText(dir_path)
            self._update_forecast()

    def _open_output_dir(self) -> None:
        d = self.output_edit.text().strip()
        if not d or not os.path.isdir(d):
            in_file = self.input_edit.text().strip()
            d = os.path.dirname(in_file) if os.path.isfile(in_file) else ""
        if d and os.path.isdir(d):
            open_path(d)
        else:
            QMessageBox.information(self, "Output Folder", "Output folder does not exist or has not been chosen yet.")

    def _on_output_text_changed(self, text: str) -> None:
        self._update_forecast()

    def _on_file_selected(self, path: str) -> None:
        if not self.output_edit.text().strip():
            self.output_edit.setText(os.path.dirname(path))
        self._probe_duration_async(path)
        self._update_forecast()

    def _on_input_text_changed(self, text: str) -> None:
        if os.path.isfile(text):
            self._selected_files = [text]
            if not self.output_edit.text().strip():
                self.output_edit.setText(os.path.dirname(text))
            self._probe_duration_async(text)
            self._update_forecast()
        elif not text.startswith("["):
            self._selected_files = []
            self._probed_input_duration = 0.0
            self._probed_input_path = ""
            self._update_target_bitrate_hint()

    def _probe_duration_async(self, path: str) -> None:
        if not path or not os.path.isfile(path) or path == self._probed_input_path:
            return
        self._probed_input_path = path

        def _probe() -> Tuple[str, float]:
            eng = VideoEngine(db=self.db)
            return path, eng.probe_video_duration(path, db=self.db)

        def _on_ok(res: Tuple[str, float]) -> None:
            if getattr(self, "_disposed", False):
                return
            p, dur = res
            if p == self._probed_input_path:
                self._probed_input_duration = float(dur or 0.0)
                self._update_target_bitrate_hint()

        self._preview_runner.submit(_probe, on_result=_on_ok, track_activity=False)

    def _estimate_effective_output_duration_sec(self) -> float:
        trim_in = float(self.spin_trim_start.value()) if hasattr(self, "spin_trim_start") else 0.0
        trim_out = float(self.spin_trim_end.value()) if hasattr(self, "spin_trim_end") else 0.0
        if trim_out > trim_in:
            base_dur = trim_out - trim_in
        elif self._probed_input_duration > trim_in:
            base_dur = self._probed_input_duration - trim_in
        else:
            base_dur = 60.0

        speed = max(0.001, float(self.spin_speed.value()))
        join_times = max(1, int(self.spin_join.value()))
        repeats = max(1, int(self.spin_repeats.value()))
        try:
            eff_mult = float(join_times ** repeats) if repeats * math.log10(join_times) < 9 else 1e9
        except Exception:
            eff_mult = 1.0
        return max(0.1, (base_dur / speed) * eff_mult)

    def _update_target_bitrate_hint(self) -> None:
        if not hasattr(self, "lbl_target_bitrate_hint"):
            return
        target_mb = float(self.spin_target_mb.value())
        if target_mb <= 0.0:
            self.lbl_target_bitrate_hint.setText("Rate Control: CRF/CQ quality mode (Target MB = 0)")
            return
        eff_dur = self._estimate_effective_output_duration_sec()
        audio_kbps = 192 if self.chk_audio.isChecked() else 0
        kbps = compute_target_video_bitrate_kbps(target_mb, eff_dur, audio_kbps=audio_kbps)
        self.lbl_target_bitrate_hint.setText(
            f"Est. Video Bitrate: ~{kbps:,} kbps (output ~{eff_dur:.1f}s)"
        )

    def _preview_frame_clicked(self) -> None:
        files = self.get_selected_input_files()
        if not files:
            QMessageBox.information(self, "Preview Frame", "Please select a valid video file first.")
            return
        video_path = files[0]
        timestamp_sec = float(self.spin_trim_start.value())
        out_img = os.path.join(tempfile.gettempdir(), f"hv_preview_{os.getpid()}.jpg")
        ffmpeg_bin = find_ffmpeg_binary("ffmpeg")

        self.btn_preview_frame.setEnabled(False)
        self.lbl_preview_thumb.setPixmap(QPixmap())
        self.lbl_preview_thumb.setText("Extracting...")

        def _extract() -> str:
            return extract_preview_thumbnail(ffmpeg_bin, video_path, timestamp_sec, out_img)

        def _on_ok(img_path: str) -> None:
            if getattr(self, "_disposed", False):
                return
            self.btn_preview_frame.setEnabled(True)
            pm = QPixmap(img_path)
            if pm.isNull():
                self._raw_preview_pixmap = None
                self.lbl_preview_thumb.setText("Invalid frame")
                return
            self._raw_preview_pixmap = pm
            self._refresh_preview_crop_overlay()

        def _on_err(_err: str) -> None:
            if getattr(self, "_disposed", False):
                return
            self.btn_preview_frame.setEnabled(True)
            self.lbl_preview_thumb.setText("Preview failed")

        self._preview_runner.submit(_extract, on_result=_on_ok, on_error=_on_err, track_activity=False)

    def closeEvent(self, event) -> None:
        self._disposed = True
        super().closeEvent(event)

    def _update_effective_multiplier(self) -> None:
        join_times = self.spin_join.value()
        repeats = self.spin_repeats.value()
        try:
            if repeats <= 0 or join_times <= 1:
                human_str = str(join_times)
            else:
                total_log = repeats * math.log10(join_times)
                if total_log < 6:
                    eff = join_times ** repeats
                    human_str = f"{eff:,}"
                else:
                    exp = int(math.floor(total_log))
                    mantissa = 10 ** (total_log - exp)
                    human_str = f"{mantissa:.3f} × 10^{exp}"
        except Exception:
            human_str = "∞"
        self.lbl_effective.setText(f"📊 Effective Repetition Multiplier: {human_str} total copies of original")
        self._update_forecast()
        self._update_target_bitrate_hint()

    def _update_forecast(self) -> None:
        files = self.get_selected_input_files()
        path = files[0] if files else self.input_edit.text().strip()
        if not path or not os.path.isfile(path):
            self.lbl_forecast.setText("💾 Disk Space Forecast: Select an input file to preview required storage.")
            is_dark = (get_current_theme() == "dark")
            bg = "#202020" if is_dark else "#F8F8F8"
            bd = "#3c3c3c" if is_dark else "#DCDCDC"
            fg = "#A6A6A6" if is_dark else "#555555"
            self.lbl_forecast.setStyleSheet(f"background-color: {bg}; border: 1px solid {bd}; color: {fg}; border-radius: 6px; padding: 8px 12px;")
            return

        size = sum(os.path.getsize(f) for f in files) if files else os.path.getsize(path)
        out_dir = self.output_edit.text().strip()
        if not out_dir or not os.path.isdir(out_dir):
            out_dir = os.path.dirname(path)
        temp_dir = os.environ.get("TEMP", "C:\\Temp")

        res = DiskForecaster.forecast(
            input_size_bytes=size,
            input_duration_sec=60.0,
            speed_factor=self.spin_speed.value(),
            join_times=self.spin_join.value(),
            full_repeats=self.spin_repeats.value(),
            temp_dir=temp_dir,
            output_dir=out_dir
        )

        is_dark = (get_current_theme() == "dark")
        if res.status == "SAFE":
            color = "#6CCB5F" if is_dark else "#107C41"
            bg = "#112616" if is_dark else "#DFF6DD"
            border = "#1E4A25" if is_dark else "#B4E4B2"
        elif res.status == "WARNING":
            color = "#FFB900" if is_dark else "#8A6100"
            bg = "#2a2415" if is_dark else "#FFF4CE"
            border = "#4D3B00" if is_dark else "#FFDE8A"
        else:
            color = "#FF99A4" if is_dark else "#A80000"
            bg = "#331619" if is_dark else "#FDE7E9"
            border = "#5C1E23" if is_dark else "#F6AAB1"

        self.lbl_forecast.setText(
            f"💾 Storage Forecast: [{res.status}] Estimated Peak Temp: {res.peak_temp_gb:.2f} GB | "
            f"Final File: {res.final_size_gb:.2f} GB | Free on Temp: {res.temp_free_gb:.1f} GB"
        )
        self.lbl_forecast.setStyleSheet(f"background-color: {bg}; border: 1px solid {border}; color: {color}; border-radius: 6px; padding: 8px 12px;")

    def build_job_payload(self, path: str, out_dir: Optional[str] = None) -> Dict[str, Any]:
        """Build a complete queue job payload dictionary including pre-queue trim/crop/target-MB fields."""
        resolved_out = (out_dir or self.output_edit.text().strip() or os.path.dirname(path))
        repeats = self.spin_repeats.value()
        base_name = os.path.splitext(os.path.basename(path))[0]
        final_file = os.path.join(resolved_out, f"{base_name}_final_{repeats}x.mp4")
        chain_action, chain_cfg = self.get_chain_config()
        return {
            "name": base_name,
            "input_file": path,
            "output_dir": resolved_out,
            "final_file": final_file,
            "speed_factor": self.spin_speed.value(),
            "join_times": self.spin_join.value(),
            "full_repeats": repeats,
            "include_audio": self.chk_audio.isChecked(),
            "audio_boost_percent": float(self.spin_boost.value()),
            "audio_limiter": self.chk_limiter.isChecked(),
            "audio_loudnorm": self.chk_loudnorm.isChecked(),
            "codec": self.combo_codec.currentText(),
            "preset": self.combo_preset.currentText(),
            "crf": self.spin_crf.value(),
            "assigned_gpu": self.combo_device.currentText(),
            "chain_action": chain_action,
            "chain_config_json": chain_cfg,
            "trim_start_sec": float(self.spin_trim_start.value()),
            "trim_end_sec": float(self.spin_trim_end.value()),
            "crop_preset": str(self.combo_crop_preset.currentData() or "none"),
            "target_size_mb": float(self.spin_target_mb.value()),
            "lossless_cut": bool(self.chk_lossless_cut.isChecked()),
            "use_hwaccel": bool(self.chk_use_hwaccel.isChecked()),
            "status": "queued",
        }

    def _on_timeline_trim_changed(self, start_sec: float, end_sec: float) -> None:
        self.spin_trim_start.blockSignals(True)
        self.spin_trim_end.blockSignals(True)
        self.spin_trim_start.setValue(max(0.0, float(start_sec)))
        self.spin_trim_end.setValue(max(0.0, float(end_sec)))
        self.spin_trim_start.blockSignals(False)
        self.spin_trim_end.blockSignals(False)
        self._update_target_bitrate_hint()

    def _sync_timeline_from_spins(self) -> None:
        if not hasattr(self, "trim_timeline"):
            return
        dur = float(getattr(self, "_probe_duration_sec", 0.0) or 0.0)
        total = max(dur if dur > 0 else 60.0, float(self.spin_trim_end.value()), 60.0)
        self.trim_timeline.set_range(float(self.spin_trim_start.value()), float(self.spin_trim_end.value()), total)

    def _refresh_preview_crop_overlay(self) -> None:
        pm = getattr(self, "_raw_preview_pixmap", None)
        if pm is None or pm.isNull():
            return
        crop_key = str(self.combo_crop_preset.currentData() or "none")
        scaled = pm.scaled(
            self.lbl_preview_thumb.size(),
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
        self.lbl_preview_thumb.setText("")
        self.lbl_preview_thumb.setPixmap(_overlay_crop_guide(scaled, crop_key))

    def _create_job_clicked(self, start_now: bool) -> None:
        files = self.get_selected_input_files()
        if not files:
            QMessageBox.warning(self, "Invalid Video", "Please select at least one valid input video file.")
            return

        custom_out = self.output_edit.text().strip()
        created_ids: List[str] = []

        for path in files:
            out_dir = custom_out or os.path.dirname(path)
            try:
                os.makedirs(out_dir, exist_ok=True)
            except Exception as e:
                QMessageBox.critical(self, "Invalid Output Directory", f"Failed to access or create output folder:\n{e}")
                return

            params = self.build_job_payload(path, out_dir)
            created_ids.append(self.db.create_job(params))

        self.refresh_queue()
        for idx, jid in enumerate(created_ids):
            self.job_created.emit(jid, start_now and idx == 0)

    def refresh_queue(self) -> None:
        jobs = self.db.get_all_jobs()
        self.table.setRowCount(len(jobs))

        for row_idx, j in enumerate(jobs):
            jid = j["id"]
            self.table.setItem(row_idx, 0, QTableWidgetItem(j["name"]))
            self.table.setItem(row_idx, 1, QTableWidgetItem(f"{j['current_round']}/{j['total_rounds']}"))
            self.table.setItem(row_idx, 2, QTableWidgetItem(format_number_human(j["effective_repeats"])))
            self.table.setItem(row_idx, 3, QTableWidgetItem(j["assigned_gpu"].split(":")[0]))

            # Progress item
            pct = j["progress"]
            self.table.setItem(row_idx, 4, QTableWidgetItem(f"{pct:.1f}%"))

            # Status badge
            badge = StatusBadge(j["status"])
            self.table.setCellWidget(row_idx, 5, badge)

            # Action buttons
            actions_frame = QWidget()
            act_layout = QHBoxLayout(actions_frame)
            act_layout.setContentsMargins(4, 2, 4, 2)
            act_layout.setSpacing(4)

            status = j["status"]
            if status in ("running", "queued"):
                btn_p = QPushButton("⏸️ Pause")
                btn_p.setObjectName("TableActionBtn")
                btn_p.setToolTip("Pause current transcoding job")
                btn_p.setFixedHeight(26)
                btn_p.clicked.connect(lambda _, x=jid: self.pause_requested.emit(x))
                act_layout.addWidget(btn_p)

                btn_c = QPushButton("⏹️ Cancel")
                btn_c.setObjectName("TableActionBtnDanger")
                btn_c.setToolTip("Cancel and abort transcoding")
                btn_c.setFixedHeight(26)
                btn_c.clicked.connect(lambda _, x=jid: self.cancel_requested.emit(x))
                act_layout.addWidget(btn_c)

            elif status == "paused":
                btn_r = QPushButton("▶️ Resume")
                btn_r.setObjectName("TableActionBtnPrimary")
                btn_r.setToolTip("Resume paused transcoding job")
                btn_r.setFixedHeight(26)
                btn_r.clicked.connect(lambda _, x=jid: self.resume_requested.emit(x))
                act_layout.addWidget(btn_r)

                btn_c = QPushButton("⏹️ Cancel")
                btn_c.setObjectName("TableActionBtnDanger")
                btn_c.setToolTip("Cancel and abort transcoding")
                btn_c.setFixedHeight(26)
                btn_c.clicked.connect(lambda _, x=jid: self.cancel_requested.emit(x))
                act_layout.addWidget(btn_c)

            elif status == "completed":
                final_file = j.get("final_file")
                btn_v = QPushButton("🎬 Open")
                btn_v.setObjectName("TableActionBtnPrimary")
                btn_v.setToolTip("Open & play output video in media player")
                btn_v.setFixedHeight(26)
                btn_v.clicked.connect(lambda _, f=final_file: self._open_file(f))
                act_layout.addWidget(btn_v)

                btn_f = QPushButton("📂 Folder")
                btn_f.setObjectName("TableActionBtn")
                btn_f.setToolTip("Open containing folder in File Explorer")
                btn_f.setFixedHeight(26)
                btn_f.clicked.connect(lambda _, f=final_file: self._open_folder(f))
                act_layout.addWidget(btn_f)

                btn_del = QPushButton("🗑️ Remove")
                btn_del.setObjectName("TableActionBtnDanger")
                btn_del.setToolTip("Remove this completed entry from the list")
                btn_del.setFixedHeight(26)
                btn_del.clicked.connect(lambda _, x=jid: self.delete_requested.emit(x))
                act_layout.addWidget(btn_del)

            elif status in ("failed", "cancelled"):
                btn_retry = QPushButton("🔄 Retry")
                btn_retry.setObjectName("TableActionBtn")
                btn_retry.setToolTip("Retry & resume job from last valid round")
                btn_retry.setFixedHeight(26)
                btn_retry.clicked.connect(lambda _, x=jid: self.retry_requested.emit(x))
                act_layout.addWidget(btn_retry)

                btn_del = QPushButton("🗑️ Delete")
                btn_del.setObjectName("TableActionBtnDanger")
                btn_del.setToolTip("Delete job from queue and database")
                btn_del.setFixedHeight(26)
                btn_del.clicked.connect(lambda _, x=jid: self.delete_requested.emit(x))
                act_layout.addWidget(btn_del)

            self.table.setCellWidget(row_idx, 6, actions_frame)

    def _open_file(self, path: Optional[str]) -> None:
        if path and os.path.isfile(path):
            open_path(path)
        else:
            QMessageBox.information(self, "Open Video", "Output video file does not exist or has been moved.")

    def _open_folder(self, path: Optional[str]) -> None:
        if path:
            folder = os.path.dirname(path) if os.path.isfile(path) else path
            if os.path.isdir(folder):
                open_path(folder)
                return
        QMessageBox.information(self, "Open Folder", "Output folder does not exist.")
