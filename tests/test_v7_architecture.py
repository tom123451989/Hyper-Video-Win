"""Tests for Hyper Set Tools v7.0.0 ('Prism Workspace OS') - Wave 1."""

from __future__ import annotations

import os
import sys
import types

import pytest
from PIL import Image


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def test_v7_prism_halo_icon_and_workspace_icos(qapp, tmp_path):
    import create_icon
    from gui import icons
    from gui.workspace_registry import WORKSPACE_SPECS

    # 1. Flagship v7 Prism Halo master icon (512x512 RGBA PNG + multi-res ICO)
    res = create_icon.create_app_icon(output_dir=str(tmp_path))
    assert os.path.isfile(res["png"])
    assert os.path.isfile(res["ico"])
    assert os.path.getsize(res["ico"]) > 0

    with Image.open(res["png"]) as im:
        assert im.size == (512, 512)
        assert im.mode == "RGBA"
        # Transparent rounded corner, opaque sculpted prism center
        assert im.getpixel((2, 2))[3] == 0
        assert im.getpixel((256, 256))[3] > 210

    expected_sizes = {(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)}
    with Image.open(res["ico"]) as ico:
        ico_sizes = set(ico.info.get("sizes") or ())
        assert expected_sizes.issubset(ico_sizes), f"Missing ICO sizes: {expected_sizes - ico_sizes}"

    # 2. All 11 canonical workspace keys get non-empty multi-res .ico files
    badges = create_icon.create_workspace_ico_badges(output_dir=str(tmp_path / "app_icons"))
    canonical_keys = {spec.key for spec in WORKSPACE_SPECS}
    assert len(canonical_keys) == 11
    assert set(badges.keys()) == canonical_keys
    for key in canonical_keys:
        ico_p = badges[key]
        assert os.path.isfile(ico_p), f"Missing badge .ico for {key}"
        assert os.path.getsize(ico_p) > 0, f"Empty badge .ico for {key}"

    # 3. Five new v7 spatial/scene/shelf SVG icons exist and render non-null pixmaps
    new_icons = ("layout_split_v", "layout_cockpit", "layout_quad", "shelf", "scene")
    welcome_body = icons.APP_ICON_KEYS["welcome"]
    for name in new_icons:
        defined_body = icons.APP_ICON_KEYS.get(name) or icons._EXTRA_SVG_PATHS.get(name)
        assert defined_body, f"Missing SVG definition for '{name}'"
        assert defined_body != welcome_body
        qicon = icons.get_svg_icon(name, "#38BDF8", 20)
        assert not qicon.isNull(), f"Null QIcon for '{name}'"
        pm = icons.render_svg_pixmap(name, "#38BDF8", 20)
        assert not pm.isNull() and pm.width() == 20 and pm.height() == 20


def test_dwm_mica_and_reduce_motion_token_budget(qapp, tmp_path):
    from gui.main_window import MainWindow
    from gui.theme import (
        THEME_CHOICES,
        apply_dwm_window_frame,
        compile_app_qss,
        effective_anim_ms,
        is_mica_enabled,
        is_reduced_motion,
        is_windows_11_22h2,
        set_mica_enabled,
        set_reduced_motion,
    )

    prev_mica = is_mica_enabled()
    prev_motion = is_reduced_motion()
    try:
        # 1. All 5 themes compile cleanly under 18,000 bytes with custom accent
        assert len(THEME_CHOICES) == 5
        for key, _label in THEME_CHOICES:
            qss = compile_app_qss(key, "#38BDF8")
            assert isinstance(qss, str) and len(qss) > 1000
            assert len(qss.encode("utf-8")) < 18000, f"QSS for '{key}' exceeded 18KB budget: {len(qss.encode('utf-8'))}"
            assert "#38BDF8" in qss

        # 2. OS check helper always returns bool safely
        assert isinstance(is_windows_11_22h2(), bool)

        # 3. Runtime flags for Mica and Reduce Motion
        set_mica_enabled(True)
        assert is_mica_enabled() is True
        set_mica_enabled(False)
        assert is_mica_enabled() is False

        set_reduced_motion(False)
        assert is_reduced_motion() is False
        assert effective_anim_ms(180) == 180
        assert effective_anim_ms(0) == 0
        assert effective_anim_ms(-12) == 0

        set_reduced_motion(True)
        assert is_reduced_motion() is True
        assert effective_anim_ms(180) == 0

        # 4. Offscreen safety for apply_dwm_window_frame
        win = MainWindow(db_path=str(tmp_path / "dwm_offscreen.db"))
        try:
            win.show()
            qapp.processEvents()
            set_mica_enabled(True)
            apply_dwm_window_frame(win)
            apply_dwm_window_frame(win, "liquid_glass")
            set_mica_enabled(False)
            apply_dwm_window_frame(win, "dark")
        finally:
            win.close()
    finally:
        set_mica_enabled(prev_mica)
        set_reduced_motion(prev_motion)


def test_apply_dwm_window_frame_backdrop_modes(qapp, monkeypatch):
    import ctypes
    from PySide6.QtWidgets import QWidget
    from gui import theme

    calls = []

    class _FakeDwmapi:
        def DwmSetWindowAttribute(self, hwnd, attr, pv_attr, cb_attr):
            calls.append((hwnd, attr, ctypes.cast(pv_attr, ctypes.POINTER(ctypes.c_int)).contents.value))
            return 0

    fake_windll = types.SimpleNamespace(dwmapi=_FakeDwmapi())
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    monkeypatch.setattr(ctypes, "windll", fake_windll, raising=False)
    monkeypatch.setattr(theme, "is_windows_11_22h2", lambda: True)

    class _FakeWin(QWidget):
        def isWindow(self):
            return True

        def isVisible(self):
            return True

        def winId(self):
            return 12345

    win = _FakeWin()
    prev_mica = theme.is_mica_enabled()
    try:
        # Mica enabled on dark -> DWMWA_SYSTEMBACKDROP_TYPE (38) = 2 (Mica)
        calls.clear()
        theme.set_mica_enabled(True)
        theme.apply_dwm_window_frame(win, "dark")
        assert (12345, 38, 2) in calls

        # Mica enabled on liquid_glass -> 3 (Acrylic)
        calls.clear()
        theme.apply_dwm_window_frame(win, "liquid_glass")
        assert (12345, 38, 3) in calls

        # Mica disabled -> 0 (Auto)
        calls.clear()
        theme.set_mica_enabled(False)
        theme.apply_dwm_window_frame(win, "dark")
        assert (12345, 38, 0) in calls

        # Non-Win11-22H2 build -> never sends attribute 38
        calls.clear()
        monkeypatch.setattr(theme, "is_windows_11_22h2", lambda: False)
        theme.set_mica_enabled(True)
        theme.apply_dwm_window_frame(win, "dark")
        assert not any(attr == 38 for _, attr, _ in calls)
    finally:
        theme.set_mica_enabled(prev_mica)


def test_mica_and_reduce_motion_settings_persistence(qapp, tmp_path):
    from gui.main_window import MainWindow
    from gui.theme import effective_anim_ms, is_mica_enabled, is_reduced_motion, set_mica_enabled, set_reduced_motion

    db_path = str(tmp_path / "v7_prefs.db")
    prev_mica = is_mica_enabled()
    prev_motion = is_reduced_motion()
    try:
        set_mica_enabled(False)
        set_reduced_motion(False)

        win = MainWindow(db_path=db_path)
        try:
            assert is_mica_enabled() is False
            assert is_reduced_motion() is False
            ts = win.tab_settings
            assert hasattr(ts, "chk_mica_backdrop")
            assert hasattr(ts, "chk_reduce_motion")
            ts.chk_mica_backdrop.setChecked(True)
            ts.chk_reduce_motion.setChecked(True)
            ts._save_settings(silent=True)
            assert win.db.get_setting("app_mica_backdrop") == "1"
            assert win.db.get_setting("app_reduce_motion") == "1"
            assert is_mica_enabled() is True
            assert is_reduced_motion() is True
            assert effective_anim_ms(180) == 0
        finally:
            win.close()

        # Reset runtime globals and confirm MainWindow restores them from SQLite on cold boot
        set_mica_enabled(False)
        set_reduced_motion(False)

        win2 = MainWindow(db_path=db_path)
        try:
            assert is_mica_enabled() is True
            assert is_reduced_motion() is True
            assert effective_anim_ms(180) == 0
            assert win2.tab_settings.chk_mica_backdrop.isChecked() is True
            assert win2.tab_settings.chk_reduce_motion.isChecked() is True
        finally:
            win2.close()
    finally:
        set_mica_enabled(prev_mica)
        set_reduced_motion(prev_motion)
