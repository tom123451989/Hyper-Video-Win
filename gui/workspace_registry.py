"""Static workspace registry and file-extension router for Hyper Set Tools v4 (Aurora Studio).

All entries in ``WORKSPACE_SPECS`` are pure metadata tuples/dataclasses so importing
this module executes zero heavy workspace or QtWebEngine imports at startup.
"""

from __future__ import annotations

import importlib
import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class WorkspaceSpec:
    """Static metadata describing one of the 11 Aurora Studio workspaces."""

    key: str
    title: str
    short_title: str
    subtitle: str
    category: str
    icon_name: str
    module_path: str
    class_name: str
    extensions: Tuple[str, ...]
    legacy_attr: str


CATEGORY_LABELS: Dict[str, str] = {
    "all": "All (11)",
    "media": "Video & Media",
    "docs": "Docs & Data",
    "grids": "Massive Grids",
    "practice": "Mantra Practice",
}


WORKSPACE_SPECS: Tuple[WorkspaceSpec, ...] = (
    WorkspaceSpec(
        key="hypervideo",
        title="HyperVideo Win",
        short_title="HyperVideo",
        subtitle="Multi-round GPU speedup, lossless concat & hardware scheduling",
        category="media",
        icon_name="hypervideo",
        module_path="gui.main_window",
        class_name="",
        extensions=(".mp4", ".mkv", ".mov", ".avi", ".webm", ".flv", ".wmv", ".m4v", ".ts"),
        legacy_attr="hypervideo_container",
    ),
    WorkspaceSpec(
        key="mp4auto",
        title="MP4Auto Processor",
        short_title="MP4Auto",
        subtitle="Cumulative folder suffix merger, Auto-Watch & retention",
        category="media",
        icon_name="mp4auto",
        module_path="gui.tab_mp4auto",
        class_name="MP4AutoWorkspace",
        extensions=(".mp4",),
        legacy_attr="mp4auto_workspace",
    ),
    WorkspaceSpec(
        key="renamer",
        title="HyperBatch Renamer",
        short_title="Renamer",
        subtitle="Regex & template batch renaming with atomic two-phase undo",
        category="docs",
        icon_name="renamer",
        module_path="gui.tab_renamer",
        class_name="RenamerWorkspace",
        extensions=(),
        legacy_attr="renamer_workspace",
    ),
    WorkspaceSpec(
        key="textwriter",
        title="Text Writer",
        short_title="Text Writer",
        subtitle="Multi-tab rolling Markdown notebook with async archival",
        category="docs",
        icon_name="textwriter",
        module_path="gui.tab_text_writer",
        class_name="TextWriterWorkspace",
        extensions=(".md", ".markdown", ".txt", ".log", ".html"),
        legacy_attr="textwriter_workspace",
    ),
    WorkspaceSpec(
        key="mantrajaap",
        title="Mantra Jaap",
        short_title="Mantra Jaap",
        subtitle="Daily Sankalp counter, streak analytics & custom shortcuts",
        category="practice",
        icon_name="mantrajaap",
        module_path="gui.tab_mantra_jaap",
        class_name="MantraJaapWorkspace",
        extensions=(".json",),
        legacy_attr="mantra_workspace",
    ),
    WorkspaceSpec(
        key="spreadsheet",
        title="HyperSheets Grid",
        short_title="HyperSheets",
        subtitle="Formulas, Auto-Fill, 4-quadrant Freeze Panes & SQLite workbooks",
        category="docs",
        icon_name="spreadsheet",
        module_path="gui.tab_spreadsheet",
        class_name="SpreadsheetWorkspace",
        extensions=(".xlsx", ".xlsm", ".csv", ".tsv", ".ods", ".json"),
        legacy_attr="spreadsheet_workspace",
    ),
    WorkspaceSpec(
        key="mc6",
        title="Hyper Mantra Counter",
        short_title="MC6",
        subtitle="Hyper-ops 1–10, Googolplex Turbo, Boost lock & daily analytics",
        category="practice",
        icon_name="mc6",
        module_path="gui.tab_hyper_mantra",
        class_name="HyperMantraWorkspace",
        extensions=(),
        legacy_attr="hyper_mantra_workspace",
    ),
    WorkspaceSpec(
        key="vl1",
        title="MP4 Grid Player (1–10K)",
        short_title="MP4 Grid",
        subtitle="Local video & YouTube/Shorts virtualized grid up to 10,000 tiles",
        category="grids",
        icon_name="vl1",
        module_path="gui.tab_vl1_grid",
        class_name="Vl1GridWorkspace",
        extensions=(".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"),
        legacy_attr="vl1_workspace",
    ),
    WorkspaceSpec(
        key="pdfviewer4",
        title="PDF Thumbnail Viewer",
        short_title="PDF Viewer",
        subtitle="Offline QtPdf eager-5 & lazy viewport thumbnail grid",
        category="grids",
        icon_name="pdfviewer4",
        module_path="gui.tab_pdf_viewer",
        class_name="PdfViewerWorkspace",
        extensions=(".pdf",),
        legacy_attr="pdf_workspace",
    ),
    WorkspaceSpec(
        key="500i",
        title="500x Image Grid",
        short_title="500x Grid",
        subtitle="60 FPS cached tile canvas rendering 500 bordered copies",
        category="grids",
        icon_name="500i",
        module_path="gui.tab_image_grid",
        class_name="ImageGridWorkspace",
        extensions=(".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff"),
        legacy_attr="image_grid_workspace",
    ),
    WorkspaceSpec(
        key="loop100",
        title="100x Audio Looper",
        short_title="100x Audio",
        subtitle="100 looping audio players with 10x batch range controls",
        category="grids",
        icon_name="loop100",
        module_path="gui.tab_loop100",
        class_name="Loop100Workspace",
        extensions=(".mp3", ".wav", ".ogg", ".flac", ".aac", ".m4a", ".opus"),
        legacy_attr="loop100_workspace",
    ),
)

_SPEC_BY_KEY: Dict[str, WorkspaceSpec] = {spec.key: spec for spec in WORKSPACE_SPECS}

WORKSPACE_ALIASES: Dict[str, str] = {
    "mantra": "mantrajaap",
    "hypersheets": "spreadsheet",
    "sheets": "spreadsheet",
    "excel": "spreadsheet",
    "hypermantra": "mc6",
    "mp4grid": "vl1",
    "pdf": "pdfviewer4",
    "imagegrid": "500i",
    "audioloop": "loop100",
}

_FOLDER_TARGET_KEYS: Tuple[str, ...] = ("mp4auto", "renamer", "vl1", "pdfviewer4")


def resolve_workspace_key(key: str) -> str:
    """Normalize a workspace key or legacy alias to its canonical key."""
    norm = (key or "").strip().lower()
    return WORKSPACE_ALIASES.get(norm, norm)


def get_workspace_spec(key: str) -> Optional[WorkspaceSpec]:
    """Look up a ``WorkspaceSpec`` by canonical key or legacy alias."""
    return _SPEC_BY_KEY.get(resolve_workspace_key(key))


def route_path_to_workspaces(path: str) -> List[WorkspaceSpec]:
    """Return matching workspaces ordered by relevance for a file path or existing folder."""
    raw = (path or "").strip()
    if not raw:
        return []
    if os.path.isdir(raw):
        return [_SPEC_BY_KEY[k] for k in _FOLDER_TARGET_KEYS if k in _SPEC_BY_KEY]
    ext = os.path.splitext(raw)[1].lower()
    if not ext:
        return []
    return [spec for spec in WORKSPACE_SPECS if ext in spec.extensions]


def load_workspace_class(key: str) -> Optional[type]:
    """Dynamically import and return the QWidget class for a workspace key."""
    spec = get_workspace_spec(key)
    if spec is None or not spec.module_path or not spec.class_name:
        return None
    module = importlib.import_module(spec.module_path)
    return getattr(module, spec.class_name, None)
