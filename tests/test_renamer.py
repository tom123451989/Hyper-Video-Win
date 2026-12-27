import os
import json
import tempfile
import pytest

from core.database import JobDatabase
from core.renamer_engine import RenamerEngine


def test_renamer_sequential_and_template_preview():
    temp_dir = tempfile.mkdtemp()
    f1 = os.path.join(temp_dir, "b_clip.mp4")
    f2 = os.path.join(temp_dir, "a_clip.mp4")
    for p in (f1, f2):
        with open(p, "wb") as f:
            f.write(b"123")

    rows = RenamerEngine.build_preview(
        files=[f1, f2],
        mode="Sequential",
        prefix="CLIP_",
        suffix="_HD",
        start_num=10,
        step_num=5,
        digits=3,
        sort_mode="Name (A-Z)",
    )
    assert len(rows) == 2
    assert rows[0].old_name == "a_clip.mp4"
    assert rows[0].new_name == "CLIP_010_HD.mp4"
    assert rows[0].status == "Ready"
    assert rows[1].old_name == "b_clip.mp4"
    assert rows[1].new_name == "CLIP_015_HD.mp4"

    # Custom template test
    tpl_rows = RenamerEngine.build_preview(
        files=[f2],
        mode="Custom Template",
        prefix="NEW_",
        suffix="",
        start_num=1,
        step_num=1,
        digits=2,
        template="{prefix}{name}_{number}_{ext}",
    )
    assert tpl_rows[0].new_name == "NEW_a_clip_01_mp4.mp4"


def test_renamer_conflict_detection_and_two_phase_swap_undo():
    temp_dir = tempfile.mkdtemp()
    fa = os.path.join(temp_dir, "A.txt")
    fb = os.path.join(temp_dir, "B.txt")
    fc = os.path.join(temp_dir, "EXTERNAL.txt")
    with open(fa, "w") as f:
        f.write("content_A")
    with open(fb, "w") as f:
        f.write("content_B")
    with open(fc, "w") as f:
        f.write("content_EXT")

    # 1. Swap cycle: A.txt -> B.txt and B.txt -> A.txt cleanly!
    completed = RenamerEngine.execute_rename([(fa, fb), (fb, fa)])
    assert len(completed) == 2
    assert open(fa).read() == "content_B"
    assert open(fb).read() == "content_A"

    # 2. Undo swap cleanly restores original contents!
    RenamerEngine.execute_undo(completed)
    assert open(fa).read() == "content_A"
    assert open(fb).read() == "content_B"

    # 3. External collision raises FileExistsError
    with pytest.raises(FileExistsError):
        RenamerEngine.execute_rename([(fa, fc)])

    # 4. Duplicate target collision marks CONFLICT in preview and raises ValueError on execute
    dup_rows = RenamerEngine.build_preview(
        files=[fa, fb],
        mode="Custom Template",
        template="SAME",
    )
    assert all(r.status == "CONFLICT" for r in dup_rows)
    with pytest.raises(ValueError):
        RenamerEngine.execute_rename([(r.old_path, r.new_path) for r in dup_rows])


def test_renamer_db_history_and_csv_export():
    temp_dir = tempfile.mkdtemp()
    db = JobDatabase(os.path.join(temp_dir, "renamer.db"))
    history = [{"timestamp": "2026-12-01T12:00:00", "pairs": [["a.mp4", "b.mp4"]]}]
    RenamerEngine.save_history(history, db=db)

    loaded = RenamerEngine.load_history(db=db)
    assert loaded == history

    csv_path = os.path.join(temp_dir, "preview.csv")
    rows = [
        type("R", (), {"old_path": "old.mp4", "new_path": "new.mp4"})()
    ]
    RenamerEngine.export_csv(rows, csv_path)
    assert os.path.isfile(csv_path)
    content = open(csv_path, encoding="utf-8-sig").read()
    assert "Current Path,New Path" in content
    assert "old.mp4,new.mp4" in content
    db.close()


def test_renamer_regex_case_tokens_and_presets(tmp_path):
    assert "snake_case" in RenamerEngine.CASE_MODES
    sub = tmp_path / "ShootDay1"
    sub.mkdir()
    f_raw = sub / "01_Raw  Clip.txt"
    f_raw.write_text("x", encoding="utf-8")

    # 1. Regex capture + Title Case + {parent} & {date} tokens
    rows = RenamerEngine.build_preview(
        files=[str(f_raw)],
        mode="Custom Template",
        template="{parent}_{name}",
        regex_pattern=r"(\d+)_(.+)",
        regex_replace=r"\2_\1",
        case_mode="Title Case",
    )
    assert len(rows) == 1
    assert rows[0].new_name == "Shootday1_Raw Clip_01.txt"
    assert rows[0].status == "Ready"

    # 2. Case-only rename on Windows must report Ready & actually rename via two-phase swap
    f_case = sub / "hello world.txt"
    f_case.write_text("case", encoding="utf-8")
    case_rows = RenamerEngine.build_preview(
        files=[str(f_case)],
        mode="Custom Template",
        template="{name}",
        case_mode="Title Case",
    )
    assert case_rows[0].new_name == "Hello World.txt"
    assert case_rows[0].status == "Ready"
    completed = RenamerEngine.execute_rename([(case_rows[0].old_path, case_rows[0].new_path)])
    assert len(completed) == 1
    assert "Hello World.txt" in os.listdir(sub)

    # 3. Invalid regex raises clear ValueError
    with pytest.raises(ValueError):
        RenamerEngine.make_new_name(
            str(f_raw), 0, mode="Custom Template", template="{name}", regex_pattern="[unclosed"
        )

    # 4. snake_case + {date} token + media metadata substitution
    sn_rows = RenamerEngine.build_preview(
        files=[str(f_raw)],
        mode="Custom Template",
        template="{date}_{name}_{resolution}_{duration_s}_{fps}",
        case_mode="snake_case",
        media_meta_by_path={str(f_raw): {"resolution": "1920x1080", "duration_s": "12s", "fps": "60fps"}},
    )
    assert "1920x1080_12s_60fps" in sn_rows[0].new_name
    assert "__" not in sn_rows[0].new_name

    # 5. Preset save/load persistence in JobDatabase
    db = JobDatabase(str(tmp_path / "ren_presets.db"))
    presets = [{"name": "YouTube Clean", "mode": "Custom Template", "template": "{name}", "case_mode": "Title Case"}]
    RenamerEngine.save_presets(presets, db=db)
    assert RenamerEngine.load_presets(db=db) == presets
    db.close()


def test_renamer_media_probe_signal_updates_preview_from_thread(tmp_path, monkeypatch):
    import sys, time
    from PySide6.QtWidgets import QApplication
    from gui.tab_renamer import RenamerWorkspace

    app = QApplication.instance() or QApplication(sys.argv)
    f1 = tmp_path / "demo_clip.mp4"
    f1.write_bytes(b"fake")
    monkeypatch.setattr(
        RenamerEngine,
        "probe_media_tokens",
        staticmethod(lambda _p: {"duration_s": "9s", "resolution": "1280x720", "fps": "30fps"}),
    )

    rw = RenamerWorkspace(db=None)
    rw.files = [str(f1)]
    rw.combo_mode.setCurrentText("Custom Template")
    rw.edit_template.setText("{name}_{resolution}_{fps}")
    rw.refresh_preview()

    deadline = time.monotonic() + 2.0
    while rw.table_preview.rowCount() > 0 and "1280x720_30fps" not in rw.table_preview.item(0, 1).text() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.02)
    assert "1280x720_30fps" in rw.table_preview.item(0, 1).text()
    rw.close()


def test_renamer_posix_case_insensitive_samefile_allows_case_only_rename(tmp_path, monkeypatch):
    """Simulate macOS APFS where os.path.normcase is a no-op but samefile(old, new) is True."""
    import core.renamer_engine as re_mod

    f1 = tmp_path / "hello world.txt"
    f1.write_text("apfs", encoding="utf-8")

    monkeypatch.setattr(re_mod.os.path, "normcase", lambda p: p)
    monkeypatch.setattr(re_mod.sys, "platform", "darwin")
    monkeypatch.setattr(re_mod.os.path, "exists", lambda _p: True)
    monkeypatch.setattr(re_mod.os.path, "samefile", lambda a, b: os.path.abspath(a).lower() == os.path.abspath(b).lower())

    rows = RenamerEngine.build_preview(
        files=[str(f1)],
        mode="Custom Template",
        template="{name}",
        case_mode="Title Case",
    )
    assert rows[0].new_name == "Hello World.txt"
    assert rows[0].status == "Ready"


def test_v7_batch_rollback_timeline_and_preset_chaining(tmp_path):
    from PySide6.QtWidgets import QApplication
    from gui.tab_renamer import RenamerWorkspace

    app = QApplication.instance() or QApplication([])
    db = JobDatabase(str(tmp_path / "ren_v7.db"))
    try:
        # 1. Sequential multi-batch execution + DB rollback timeline
        f1 = tmp_path / "alpha_raw.txt"
        f2 = tmp_path / "beta_raw.txt"
        f3 = tmp_path / "gamma_clip.mp4"
        f4 = tmp_path / "delta_clip.mp4"
        for p, body in ((f1, "A"), (f2, "B"), (f3, "C"), (f4, "D")):
            p.write_text(body, encoding="utf-8")

        b1_targets = [
            (str(f1), str(tmp_path / "doc_01.txt")),
            (str(f2), str(tmp_path / "doc_02.txt")),
        ]
        b2_targets = [
            (str(f3), str(tmp_path / "vid_01.mp4")),
            (str(f4), str(tmp_path / "vid_02.mp4")),
        ]
        b1 = RenamerEngine.execute_batch(b1_targets, db=db, label="Docs Clean")
        b2 = RenamerEngine.execute_batch(b2_targets, db=db, label="Videos Seq")

        assert (tmp_path / "doc_01.txt").is_file()
        assert (tmp_path / "vid_02.mp4").is_file()

        timeline = RenamerEngine.load_history(db=db)
        assert len(timeline) == 2
        assert timeline[0]["id"] == b1["id"]
        assert timeline[1]["id"] == b2["id"]
        assert timeline[0]["rolled_back"] is False

        # Roll back the EARLIER batch by ID without touching Batch 2
        res = RenamerEngine.undo_batch_by_id(b1["id"], db=db)
        assert res["rolled_back"] is True
        assert f1.read_text(encoding="utf-8") == "A"
        assert f2.read_text(encoding="utf-8") == "B"
        assert not (tmp_path / "doc_01.txt").exists()
        assert (tmp_path / "vid_01.mp4").is_file()
        assert (tmp_path / "vid_02.mp4").is_file()

        timeline2 = RenamerEngine.load_history(db=db)
        assert timeline2[0]["rolled_back"] is True
        assert timeline2[1]["rolled_back"] is False

        with pytest.raises(ValueError):
            RenamerEngine.undo_batch_by_id(b1["id"], db=db)

        # 2. Rule Preset Chaining (regex clean -> prefix/suffix + numbering -> case transform)
        chain = [
            {"mode": "Custom Template", "template": "{name}", "regex_pattern": r"_raw$", "regex_replace": ""},
            {"mode": "Custom Template", "prefix": "v7_", "suffix": "_ok", "template": "{prefix}{name}_{number}{suffix}", "start_num": 5, "digits": 2},
            {"mode": "Custom Template", "template": "{name}", "case_mode": "UPPER"},
        ]
        chained_rows = RenamerEngine.apply_rule_chain([str(f1), str(f2)], chain, sort_mode="Name (A-Z)")
        assert [r.new_name for r in chained_rows] == ["V7_ALPHA_05_OK.txt", "V7_BETA_06_OK.txt"]
        assert all(r.status == "Ready" for r in chained_rows)

        # 3. GUI Rollback Timeline & Rule Chain builder controls
        rw = RenamerWorkspace(db=db)
        rw.files = [str(f1), str(f2)]
        rw.set_rule_chain(chain, enabled=True)
        app.processEvents()
        assert rw.table_preview.rowCount() == 2
        assert rw.table_preview.item(0, 1).text() == "V7_ALPHA_05_OK.txt"
        assert hasattr(rw, "btn_timeline")
        dlg = rw.create_rollback_timeline_dialog()
        assert dlg.table.rowCount() == 2
        dlg.close()
        rw.close()
    finally:
        db.close()
