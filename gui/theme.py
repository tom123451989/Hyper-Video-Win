"""Unified Multi-Theme Design System for Hyper Set Tools:
Supports Fluent Dark, Fluent Light, Liquid Glass, and Neumorphism Soft-UI.
"""

from __future__ import annotations
from typing import Tuple, List
from PySide6.QtWidgets import QWidget, QFrame, QGraphicsDropShadowEffect
from PySide6.QtGui import QColor


THEME_CHOICES: List[Tuple[str, str]] = [
    ("dark", "🌑 Dark Fluent"),
    ("light", "☀️ Light Fluent"),
    ("liquid_glass", "💎 Liquid Glass"),
    ("neumorphism", "🫧 Neumorphism"),
]


def is_dark_theme(theme_name: str) -> bool:
    """Return True when theme uses a dark / nocturnal canvas."""
    return (theme_name or "dark").lower() in ("dark", "liquid_glass")

# ==============================================================================
# DARK THEME STYLESHEET
# ==============================================================================
FLUENT_DARK_STYLE = """
/* Global Styles — Aligned with Hyper Set Tools Windows 11 Installer Aesthetic */
QWidget {
    background-color: #0E131F;
    color: #F1F5F9;
    font-family: 'Segoe UI Variable', 'Segoe UI', sans-serif;
    font-size: 13px;
    selection-background-color: #0078D4;
    selection-color: #FFFFFF;
}

/* Sidebar */
#Sidebar {
    background-color: #0B0F1A;
    border-right: 1px solid #1E293B;
}

#SidebarTitle {
    font-size: 16px;
    font-weight: 700;
    color: #F1F5F9;
}

#SidebarSub {
    font-size: 11px;
    color: #94A3B8;
    padding-left: 12px;
    padding-bottom: 8px;
}

QPushButton#NavBtn {
    text-align: left;
    padding: 8px 16px;
    border: 1px solid transparent;
    border-radius: 8px;
    background-color: transparent;
    color: #CBD5E1;
    font-size: 13px;
    font-weight: 500;
    margin: 2px 8px;
}

QPushButton#NavBtn:hover {
    background-color: #161D2E;
    border-color: #28344B;
    color: #FFFFFF;
}

QPushButton#NavBtn:checked, QPushButton#NavBtn[active="true"] {
    background-color: #161D2E;
    color: #38BDF8;
    border: 1px solid #28344B;
    border-left: 3px solid #38BDF8;
    font-weight: 600;
}

QPushButton#ThemeToggleBtn {
    background-color: #161D2E;
    border: 1px solid #2B364D;
    border-radius: 8px;
    color: #E2E8F0;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 600;
    margin: 4px 12px;
}

QPushButton#ThemeToggleBtn:hover {
    background-color: #1E293B;
    color: #FFFFFF;
    border-color: #38BDF8;
}

/* Cards & Panels */
QFrame#Card {
    background-color: #161D2E;
    border: 1px solid #28344B;
    border-radius: 12px;
    padding: 16px;
}

QFrame#Card:hover {
    border: 1px solid #384968;
}

QLabel#CardTitle {
    font-size: 14px;
    font-weight: 700;
    color: #F1F5F9;
    margin-bottom: 4px;
}

QLabel#CardSub {
    font-size: 12px;
    color: #94A3B8;
}

/* Nested Frames & Chips */
QFrame#NestedOptionsFrame {
    background-color: #202020;
    border: 1px solid #333333;
    border-radius: 6px;
    padding: 10px;
}

QFrame#TelemetryChip {
    background-color: #202020;
    border: 1px solid #333333;
    border-radius: 6px;
    padding: 6px 12px;
}

QLabel#ChipTitle {
    font-size: 10px;
    color: #888888;
    font-weight: 700;
}

QLabel#ChipValue {
    font-size: 15px;
    font-weight: 700;
    color: #FFFFFF;
}

QLabel#EffectiveMultiplierBanner {
    background-color: #1a2733;
    border: 1px solid #005a9e;
    border-radius: 6px;
    color: #60CDFF;
    padding: 8px 12px;
    font-weight: 600;
}

QLabel#ForecastBox {
    background-color: #202020;
    border: 1px solid #3c3c3c;
    border-radius: 6px;
    color: #A6A6A6;
    padding: 8px 12px;
    font-size: 12px;
}

QLabel#ActiveJobTitle {
    font-size: 16px;
    font-weight: 700;
    color: #FFFFFF;
}

QLabel#ActiveRoundInfo {
    color: #60CDFF;
    font-weight: 600;
    font-size: 13px;
}

QLabel#HistoryJobTitle {
    font-size: 16px;
    font-weight: 700;
    color: #FFFFFF;
}

QLabel#HistoryJobMeta {
    color: #A6A6A6;
    font-size: 12px;
}

QLabel#GaugeTitle {
    font-size: 11px;
    font-weight: 700;
    color: #888888;
    letter-spacing: 0.5px;
}

QLabel#GaugeValue {
    font-size: 24px;
    font-weight: 700;
    color: #FFFFFF;
}

QLabel#GaugeSub {
    font-size: 11px;
    color: #A6A6A6;
}

/* Buttons */
QPushButton {
    background-color: #1E293B;
    border: 1px solid #334155;
    border-radius: 8px;
    color: #E2E8F0;
    padding: 7px 16px;
    font-weight: 600;
    font-size: 13px;
}

QPushButton:hover {
    background-color: #293548;
    border-color: #475569;
    color: #FFFFFF;
}

QPushButton:pressed {
    background-color: #162032;
}

QPushButton:disabled {
    background-color: #131A2B;
    border-color: #1E293B;
    color: #475569;
}

QPushButton#PrimaryBtn {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0078D4, stop:1 #0EA5E9);
    border: 1px solid #38BDF8;
    border-radius: 9px;
    color: #FFFFFF;
    font-weight: 700;
}

QPushButton#PrimaryBtn:hover {
    background: #0284C7;
    border-color: #7DD3FC;
}

QPushButton#PrimaryBtn:pressed {
    background: #0369A1;
}

QPushButton#DangerBtn {
    background-color: #A80000;
    border: 1px solid #C41C1C;
    color: #FFFFFF;
}

QPushButton#DangerBtn:hover {
    background-color: #C41C1C;
}

/* Table Inline Action Buttons */
QPushButton#TableActionBtn {
    background-color: #2e2e2e;
    border: 1px solid #444444;
    border-radius: 4px;
    color: #E0E0E0;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#TableActionBtn:hover {
    background-color: #3d3d3d;
    border-color: #60CDFF;
    color: #FFFFFF;
}

QPushButton#TableActionBtnPrimary {
    background-color: #0078D4;
    border: 1px solid #1084d9;
    border-radius: 4px;
    color: #FFFFFF;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#TableActionBtnPrimary:hover {
    background-color: #1084d9;
}

QPushButton#TableActionBtnDanger {
    background-color: #4a1c1c;
    border: 1px solid #6b2222;
    border-radius: 4px;
    color: #FFB3B3;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#TableActionBtnDanger:hover {
    background-color: #731e1e;
    border-color: #8c2626;
    color: #FFFFFF;
}

/* Input Fields */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTextEdit, QPlainTextEdit {
    background-color: #0B101B;
    border: 1px solid #334155;
    border-radius: 7px;
    color: #E2E8F0;
    padding: 6px 10px;
    font-size: 13px;
}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QTextEdit:focus, QPlainTextEdit:focus {
    border: 1px solid #38BDF8;
    background-color: #0E1525;
}

QComboBox::drop-down {
    border: none;
    padding-right: 8px;
}

QComboBox QAbstractItemView {
    background-color: #161D2E;
    border: 1px solid #2B364D;
    border-radius: 8px;
    selection-background-color: #0284C7;
    color: #F1F5F9;
    padding: 4px;
}

/* Sliders */
QSlider::groove:horizontal {
    height: 4px;
    background: #28344B;
    border-radius: 2px;
}

QSlider::sub-page:horizontal {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0078D4, stop:1 #0EA5E9);
    border-radius: 2px;
}

QSlider::handle:horizontal {
    background: #38BDF8;
    border: 2px solid #FFFFFF;
    width: 14px;
    margin-top: -6px;
    margin-bottom: -6px;
    border-radius: 8px;
}

QSlider::handle:horizontal:hover {
    background: #7DD3FC;
    border: 2px solid #FFFFFF;
}

/* Progress Bar */
QProgressBar {
    background-color: #1A2234;
    border: 1px solid #2B3750;
    border-radius: 6px;
    text-align: center;
    color: #FFFFFF;
    font-weight: 600;
    height: 14px;
}

QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0078D4, stop:1 #38BDF8);
    border-radius: 5px;
}

/* Tables */
QTableWidget, QTableView {
    background-color: #131A2B;
    border: 1px solid #28344B;
    border-radius: 8px;
    gridline-color: #1E293B;
    color: #F1F5F9;
    selection-background-color: #0369A1;
    selection-color: #FFFFFF;
}

QHeaderView::section {
    background-color: #0B0F1A;
    color: #94A3B8;
    padding: 6px;
    border: none;
    border-bottom: 1px solid #28344B;
    font-weight: 700;
}

/* Scrollbars */
QScrollBar:vertical {
    border: none;
    background: #0E131F;
    width: 8px;
    margin: 0px;
}

QScrollBar::handle:vertical {
    background: #28344B;
    min-height: 20px;
    border-radius: 4px;
}

QScrollBar::handle:vertical:hover {
    background: #3B4D70;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

/* Checkbox */
QCheckBox {
    spacing: 8px;
    font-size: 13px;
    color: #FFFFFF;
}

QCheckBox::indicator {
    width: 18px;
    height: 18px;
    border: 1px solid #505050;
    border-radius: 4px;
    background-color: #202020;
}

QCheckBox::indicator:hover {
    border-color: #0078D4;
}

QCheckBox::indicator:checked {
    background-color: #0078D4;
    border-color: #0078D4;
}

/* Log View */
QPlainTextEdit#LogView {
    background-color: #141414;
    border: 1px solid #2d2d2d;
    border-radius: 6px;
    color: #60CDFF;
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 11px;
    padding: 8px;
}

/* Welcome Screen & App Switcher */
QFrame#WelcomeCard {
    background-color: #161D2E;
    border: 1px solid #28344B;
    border-radius: 13px;
    padding: 20px;
}

QFrame#WelcomeCard:hover {
    background-color: #1B2438;
    border: 1px solid #38BDF8;
}

QLabel#WelcomeHeroTitle {
    font-size: 26px;
    font-weight: 800;
    color: #F1F5F9;
}

QLabel#WelcomeHeroSub {
    font-size: 13px;
    color: #94A3B8;
}

QLabel#WelcomeVersionBadge {
    background: rgba(56, 189, 248, 0.14);
    color: #38BDF8;
    border: 1px solid rgba(56, 189, 248, 0.35);
    border-radius: 10px;
    padding: 3px 12px;
    font-size: 11px;
    font-weight: 700;
}

QLabel#WelcomeCardTitle {
    font-size: 18px;
    font-weight: 700;
    color: #F1F5F9;
}

QLabel#WelcomeCardTag {
    font-size: 11px;
    font-weight: 700;
    color: #38BDF8;
}

QLabel#WelcomeCardDesc {
    font-size: 13px;
    color: #CBD5E1;
    line-height: 1.4;
}

QPushButton#HomeSwitchBtn {
    text-align: left;
    padding: 8px 14px;
    background-color: #161D2E;
    border: 1px solid #2B364D;
    border-radius: 8px;
    color: #38BDF8;
    font-size: 12px;
    font-weight: 600;
    margin: 4px 8px 10px 8px;
}

QPushButton#HomeSwitchBtn:hover {
    background-color: #1E293B;
    border-color: #38BDF8;
    border-color: #60CDFF;
    color: #FFFFFF;
}

/* Tabs & Browsers (About / Documentation) */
QTabWidget::pane {
    border: 1px solid #383838;
    border-radius: 6px;
    background-color: #202020;
    top: -1px;
}

QTabBar::tab {
    background-color: #272727;
    border: 1px solid #383838;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 7px 14px;
    margin-right: 4px;
    color: #B8B8B8;
    font-weight: 600;
}

QTabBar::tab:selected {
    background-color: #202020;
    color: #60CDFF;
    border-bottom: 2px solid #60CDFF;
}

QTextBrowser {
    background-color: #202020;
    border: none;
    color: #EAEAEA;
    padding: 10px;
}
"""

# ==============================================================================
# LIGHT THEME STYLESHEET
# ==============================================================================
FLUENT_LIGHT_STYLE = """
/* Global Styles */
QWidget {
    background-color: #F3F3F3;
    color: #1C1C1C;
    font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;
    font-size: 13px;
    selection-background-color: #C7E0F4;
    selection-color: #000000;
}

/* Sidebar */
#Sidebar {
    background-color: #EAECEF;
    border-right: 1px solid #DCE1EA;
}

#SidebarTitle {
    font-size: 16px;
    font-weight: 700;
    color: #14181F;
}

#SidebarSub {
    font-size: 11px;
    color: #525C6E;
    padding-left: 12px;
    padding-bottom: 8px;
}

QPushButton#NavBtn {
    text-align: left;
    padding: 8px 16px;
    border: none;
    border-radius: 6px;
    background-color: transparent;
    color: #27303F;
    font-size: 13px;
    font-weight: 500;
    margin: 2px 8px;
}

QPushButton#NavBtn:hover {
    background-color: #DFE4EC;
    color: #0D1117;
}

QPushButton#NavBtn:checked, QPushButton#NavBtn[active="true"] {
    background-color: #FFFFFF;
    color: #0067B8;
    border-left: 3px solid #0067B8;
    font-weight: 600;
}

QPushButton#ThemeToggleBtn {
    background-color: #FFFFFF;
    border: 1px solid #CFD6E2;
    border-radius: 6px;
    color: #27303F;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 500;
    margin: 4px 12px;
}

QPushButton#ThemeToggleBtn:hover {
    background-color: #F4F6FA;
    color: #14181F;
    border-color: #B4BECB;
}

/* Cards & Panels */
QFrame#Card {
    background-color: #FFFFFF;
    border: 1px solid #DCE1EA;
    border-radius: 8px;
    padding: 16px;
}

QFrame#Card:hover {
    border: 1px solid #C2CBD8;
}

QLabel#CardTitle {
    font-size: 14px;
    font-weight: 600;
    color: #111111;
    margin-bottom: 4px;
}

QLabel#CardSub {
    font-size: 12px;
    color: #5E5E5E;
}

/* Nested Frames & Chips */
QFrame#NestedOptionsFrame {
    background-color: #F9F9F9;
    border: 1px solid #E5E5E5;
    border-radius: 6px;
    padding: 10px;
}

QFrame#TelemetryChip {
    background-color: #F8F8F8;
    border: 1px solid #E2E2E2;
    border-radius: 6px;
    padding: 6px 12px;
}

QLabel#ChipTitle {
    font-size: 10px;
    color: #5E5E5E;
    font-weight: 700;
}

QLabel#ChipValue {
    font-size: 15px;
    font-weight: 700;
    color: #111111;
}

QLabel#EffectiveMultiplierBanner {
    background-color: #EBF3FC;
    border: 1px solid #B8D6F5;
    border-radius: 6px;
    color: #005A9E;
    padding: 8px 12px;
    font-weight: 600;
}

QLabel#ForecastBox {
    background-color: #F8F8F8;
    border: 1px solid #DCDCDC;
    border-radius: 6px;
    color: #444444;
    padding: 8px 12px;
    font-size: 12px;
}

QLabel#ActiveJobTitle {
    font-size: 16px;
    font-weight: 700;
    color: #111111;
}

QLabel#ActiveRoundInfo {
    color: #0067B8;
    font-weight: 600;
    font-size: 13px;
}

QLabel#HistoryJobTitle {
    font-size: 16px;
    font-weight: 700;
    color: #111111;
}

QLabel#HistoryJobMeta {
    color: #555555;
    font-size: 12px;
}

QLabel#GaugeTitle {
    font-size: 11px;
    font-weight: 700;
    color: #5E5E5E;
    letter-spacing: 0.5px;
}

QLabel#GaugeValue {
    font-size: 24px;
    font-weight: 700;
    color: #111111;
}

QLabel#GaugeSub {
    font-size: 11px;
    color: #767676;
}

/* Buttons */
QPushButton {
    background-color: #FFFFFF;
    border: 1px solid #D1D1D1;
    border-radius: 6px;
    color: #1C1C1C;
    padding: 7px 16px;
    font-weight: 500;
    font-size: 13px;
}

QPushButton:hover {
    background-color: #F5F5F5;
    border-color: #BEBEBE;
}

QPushButton:pressed {
    background-color: #EAEAEA;
}

QPushButton:disabled {
    background-color: #F0F0F0;
    border-color: #E0E0E0;
    color: #9E9E9E;
}

QPushButton#PrimaryBtn {
    background-color: #0067B8;
    border: 1px solid #005A9E;
    color: #FFFFFF;
    font-weight: 600;
}

QPushButton#PrimaryBtn:hover {
    background-color: #1075C6;
}

QPushButton#PrimaryBtn:pressed {
    background-color: #005A9E;
}

QPushButton#DangerBtn {
    background-color: #C41C1C;
    border: 1px solid #A80000;
    color: #FFFFFF;
}

QPushButton#DangerBtn:hover {
    background-color: #D32F2F;
}

/* Table Inline Action Buttons */
QPushButton#TableActionBtn {
    background-color: #F3F3F3;
    border: 1px solid #CECECE;
    border-radius: 4px;
    color: #1C1C1C;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#TableActionBtn:hover {
    background-color: #E5E5E5;
    border-color: #0067B8;
    color: #000000;
}

QPushButton#TableActionBtnPrimary {
    background-color: #0067B8;
    border: 1px solid #005A9E;
    border-radius: 4px;
    color: #FFFFFF;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#TableActionBtnPrimary:hover {
    background-color: #1075C6;
}

QPushButton#TableActionBtnDanger {
    background-color: #FDE7E9;
    border: 1px solid #F19EA6;
    border-radius: 4px;
    color: #A80000;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#TableActionBtnDanger:hover {
    background-color: #D83B01;
    border-color: #A80000;
    color: #FFFFFF;
}

/* Input Fields */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background-color: #FFFFFF;
    border: 1px solid #CECECE;
    border-radius: 6px;
    color: #1C1C1C;
    padding: 6px 10px;
    font-size: 13px;
}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid #0067B8;
    background-color: #FFFFFF;
}

QComboBox::drop-down {
    border: none;
    padding-right: 8px;
}

QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    border: 1px solid #D5D5D5;
    border-radius: 6px;
    selection-background-color: #E5F1FB;
    selection-color: #000000;
    color: #1C1C1C;
    padding: 4px;
}

/* Sliders */
QSlider::groove:horizontal {
    height: 4px;
    background: #CECECE;
    border-radius: 2px;
}

QSlider::sub-page:horizontal {
    background: #0067B8;
    border-radius: 2px;
}

QSlider::handle:horizontal {
    background: #0067B8;
    border: 2px solid #FFFFFF;
    width: 14px;
    margin-top: -6px;
    margin-bottom: -6px;
    border-radius: 8px;
}

QSlider::handle:horizontal:hover {
    background: #1075C6;
    border: 2px solid #FFFFFF;
}

/* Progress Bar */
QProgressBar {
    background-color: #E6E6E6;
    border: 1px solid #D5D5D5;
    border-radius: 6px;
    text-align: center;
    color: #1C1C1C;
    font-weight: 600;
    height: 16px;
}

QProgressBar::chunk {
    background-color: #0067B8;
    border-radius: 5px;
}

/* Tables */
QTableWidget, QTableView {
    background-color: #FFFFFF;
    border: 1px solid #DCDCDC;
    border-radius: 6px;
    gridline-color: #EDEDED;
    color: #1C1C1C;
    selection-background-color: #E5F1FB;
    selection-color: #000000;
}

QHeaderView::section {
    background-color: #F8F8F8;
    color: #555555;
    padding: 6px;
    border: none;
    border-bottom: 1px solid #DCDCDC;
    font-weight: 600;
}

/* Scrollbars */
QScrollBar:vertical {
    border: none;
    background: #F3F3F3;
    width: 8px;
    margin: 0px;
}

QScrollBar::handle:vertical {
    background: #C0C0C0;
    min-height: 20px;
    border-radius: 4px;
}

QScrollBar::handle:vertical:hover {
    background: #A0A0A0;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

/* Checkbox */
QCheckBox {
    spacing: 8px;
    font-size: 13px;
    color: #1C1C1C;
}

QCheckBox::indicator {
    width: 18px;
    height: 18px;
    border: 1px solid #A0A0A0;
    border-radius: 4px;
    background-color: #FFFFFF;
}

QCheckBox::indicator:hover {
    border-color: #0067B8;
}

QCheckBox::indicator:checked {
    background-color: #0067B8;
    border-color: #0067B8;
}

/* Log View */
QPlainTextEdit#LogView {
    background-color: #FAFAFA;
    border: 1px solid #D8D8D8;
    border-radius: 6px;
    color: #004E8C;
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 11px;
    padding: 8px;
}

/* Welcome Screen & App Switcher */
QFrame#WelcomeCard {
    background-color: #FFFFFF;
    border: 1px solid #DCDCDC;
    border-radius: 12px;
    padding: 22px;
}

QFrame#WelcomeCard:hover {
    background-color: #F8FBFF;
    border: 1px solid #0067B8;
}

QLabel#WelcomeHeroTitle {
    font-size: 26px;
    font-weight: 700;
    color: #111111;
}

QLabel#WelcomeHeroSub {
    font-size: 14px;
    color: #555555;
}

QLabel#WelcomeCardTitle {
    font-size: 18px;
    font-weight: 700;
    color: #111111;
}

QLabel#WelcomeCardTag {
    font-size: 12px;
    font-weight: 600;
    color: #0067B8;
}

QLabel#WelcomeCardDesc {
    font-size: 13px;
    color: #333333;
    line-height: 1.4;
}

QPushButton#HomeSwitchBtn {
    text-align: left;
    padding: 8px 14px;
    background-color: #FFFFFF;
    border: 1px solid #C8C8C8;
    border-radius: 6px;
    color: #0067B8;
    font-size: 12px;
    font-weight: 600;
    margin: 4px 8px 10px 8px;
}

QPushButton#HomeSwitchBtn:hover {
    background-color: #EBF3FC;
    border-color: #0067B8;
    color: #004E8C;
}

/* Tabs & Browsers (About / Documentation) */
QTabWidget::pane {
    border: 1px solid #DCDCDC;
    border-radius: 6px;
    background-color: #FFFFFF;
    top: -1px;
}

QTabBar::tab {
    background-color: #EAEAEA;
    border: 1px solid #DCDCDC;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 7px 14px;
    margin-right: 4px;
    color: #555555;
    font-weight: 600;
}

QTabBar::tab:selected {
    background-color: #FFFFFF;
    color: #0067B8;
    border-bottom: 2px solid #0067B8;
}

QTextBrowser {
    background-color: #FFFFFF;
    border: none;
    color: #1C1C1C;
    padding: 10px;
}
"""

# ==============================================================================
# LIQUID GLASS STYLESHEET (Translucent Crystal Frost & Cosmic Depth)
# ==============================================================================
LIQUID_GLASS_STYLE = """
/* Deep Aurora Cosmic Backdrop */
QMainWindow, QDialog {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #061022, stop:0.42 #0D1E3B, stop:0.78 #0A2542, stop:1 #061326);
    color: #F2F7FF;
    font-family: 'Segoe UI Variable Text', 'SF Pro Text', 'Segoe UI', sans-serif;
    font-size: 13px;
}

QWidget {
    background-color: transparent;
    color: #F2F7FF;
    font-family: 'Segoe UI Variable Text', 'SF Pro Text', 'Segoe UI', sans-serif;
    font-size: 13px;
    selection-background-color: rgba(56, 210, 255, 190);
    selection-color: #031122;
}

QScrollArea, QScrollArea > QWidget > QWidget, QSplitter, QStackedWidget {
    background: transparent;
    border: none;
}

/* Frosted Translucent Glass Sidebar */
#Sidebar {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(255, 255, 255, 34), stop:0.5 rgba(145, 210, 255, 20), stop:1 rgba(90, 175, 255, 16));
    border-right: 1px solid rgba(255, 255, 255, 85);
}

#SidebarTitle {
    font-size: 16px;
    font-weight: 700;
    color: #FFFFFF;
    background: transparent;
}

#SidebarSub {
    font-size: 11px;
    color: #B4D7F5;
    padding-left: 12px;
    padding-bottom: 8px;
    background: transparent;
}

QPushButton#NavBtn {
    text-align: left;
    padding: 10px 16px;
    border: 1px solid transparent;
    border-radius: 12px;
    background-color: rgba(255, 255, 255, 8);
    color: #DAE9FF;
    font-size: 13px;
    font-weight: 500;
    margin: 2px 8px;
}

QPushButton#NavBtn:hover {
    background-color: rgba(255, 255, 255, 34);
    border: 1px solid rgba(255, 255, 255, 95);
    color: #FFFFFF;
}

QPushButton#NavBtn:checked, QPushButton#NavBtn[active="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 rgba(62, 222, 255, 78), stop:1 rgba(45, 140, 255, 42));
    color: #FFFFFF;
    border-top: 1px solid rgba(255, 255, 255, 150);
    border-left: 3px solid #4AE8FF;
    border-right: 1px solid rgba(110, 225, 255, 90);
    border-bottom: 1px solid rgba(70, 200, 255, 65);
    font-weight: 700;
}

QPushButton#ThemeToggleBtn {
    background-color: rgba(255, 255, 255, 26);
    border-top: 1px solid rgba(255, 255, 255, 130);
    border-left: 1px solid rgba(255, 255, 255, 90);
    border-right: 1px solid rgba(140, 210, 255, 65);
    border-bottom: 1px solid rgba(110, 195, 255, 55);
    border-radius: 12px;
    color: #F2F7FF;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 600;
    margin: 4px 12px;
}

QPushButton#ThemeToggleBtn:hover {
    background-color: rgba(255, 255, 255, 48);
    border-color: rgba(130, 235, 255, 190);
}

/* Prismatic Liquid Glass Cards */
QFrame#Card {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(255, 255, 255, 42), stop:0.35 rgba(185, 225, 255, 22), stop:1 rgba(110, 185, 255, 16));
    border-top: 1.5px solid rgba(255, 255, 255, 165);
    border-left: 1px solid rgba(255, 255, 255, 110);
    border-right: 1px solid rgba(145, 215, 255, 65);
    border-bottom: 1px solid rgba(90, 180, 255, 50);
    border-radius: 16px;
    padding: 14px;
}

QFrame#Card:hover {
    border-top: 1.5px solid rgba(180, 242, 255, 215);
    border-left: 1px solid rgba(160, 232, 255, 150);
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(255, 255, 255, 52), stop:0.4 rgba(190, 232, 255, 28), stop:1 rgba(110, 195, 255, 22));
}

QLabel#CardTitle {
    font-size: 14px;
    font-weight: 700;
    color: #FFFFFF;
    margin-bottom: 4px;
}

QLabel#CardSub {
    font-size: 12px;
    color: #B8D5F2;
}

QFrame#NestedOptionsFrame, QFrame#TelemetryChip {
    background-color: rgba(10, 24, 48, 125);
    border-top: 1px solid rgba(255, 255, 255, 90);
    border-left: 1px solid rgba(255, 255, 255, 65);
    border-right: 1px solid rgba(135, 210, 255, 45);
    border-bottom: 1px solid rgba(90, 180, 255, 40);
    border-radius: 12px;
    padding: 10px;
}

QLabel#ChipTitle {
    font-size: 10px;
    color: #8FC4F0;
    font-weight: 700;
}

QLabel#ChipValue {
    font-size: 15px;
    font-weight: 700;
    color: #FFFFFF;
}

QLabel#EffectiveMultiplierBanner {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 rgba(0, 195, 255, 58), stop:1 rgba(38, 115, 255, 48));
    border: 1px solid rgba(110, 230, 255, 145);
    border-radius: 12px;
    color: #8CF0FF;
    padding: 8px 12px;
    font-weight: 700;
}

QLabel#ForecastBox {
    background-color: rgba(8, 22, 44, 140);
    border: 1px solid rgba(150, 220, 255, 80);
    border-radius: 10px;
    color: #BFE0FF;
    padding: 8px 12px;
    font-size: 12px;
}

QLabel#ActiveJobTitle, QLabel#HistoryJobTitle, QLabel#GaugeValue {
    font-size: 18px;
    font-weight: 700;
    color: #FFFFFF;
}

QLabel#ActiveRoundInfo {
    color: #5CE8FF;
    font-weight: 700;
    font-size: 13px;
}

QLabel#HistoryJobMeta, QLabel#GaugeSub {
    color: #B4D4F2;
    font-size: 12px;
}

QLabel#GaugeTitle {
    font-size: 11px;
    font-weight: 700;
    color: #9AD2FF;
    letter-spacing: 0.6px;
}

/* Liquid Crystal Buttons */
QPushButton {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(255, 255, 255, 42), stop:1 rgba(160, 210, 255, 20));
    border-top: 1px solid rgba(255, 255, 255, 145);
    border-left: 1px solid rgba(255, 255, 255, 95);
    border-right: 1px solid rgba(130, 210, 255, 65);
    border-bottom: 1px solid rgba(90, 175, 255, 55);
    border-radius: 11px;
    color: #F4F9FF;
    padding: 7px 16px;
    font-weight: 600;
    font-size: 13px;
}

QPushButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(255, 255, 255, 65), stop:1 rgba(120, 220, 255, 38));
    border-color: rgba(160, 240, 255, 210);
}

QPushButton:pressed {
    background-color: rgba(80, 170, 255, 42);
}

QPushButton:disabled {
    background-color: rgba(255, 255, 255, 12);
    border: 1px solid rgba(255, 255, 255, 28);
    color: rgba(210, 230, 255, 95);
}

QPushButton#PrimaryBtn {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(48, 224, 255, 228), stop:0.55 rgba(12, 165, 255, 232), stop:1 rgba(38, 102, 255, 238));
    border-top: 1.5px solid rgba(255, 255, 255, 225);
    border-left: 1px solid rgba(255, 255, 255, 160);
    border-right: 1px solid rgba(90, 225, 255, 180);
    border-bottom: 1px solid rgba(20, 120, 255, 180);
    color: #FFFFFF;
    font-weight: 700;
}

QPushButton#PrimaryBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(95, 238, 255, 245), stop:1 rgba(58, 132, 255, 245));
}

QPushButton#DangerBtn {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(255, 85, 110, 210), stop:1 rgba(195, 30, 62, 220));
    border-top: 1px solid rgba(255, 210, 220, 180);
    color: #FFFFFF;
    font-weight: 700;
}

QPushButton#TableActionBtn {
    background-color: rgba(255, 255, 255, 26);
    border: 1px solid rgba(255, 255, 255, 95);
    border-radius: 7px;
    color: #EAF5FF;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}

QPushButton#TableActionBtnPrimary {
    background-color: rgba(18, 175, 255, 215);
    border: 1px solid rgba(160, 240, 255, 190);
    border-radius: 7px;
    color: #FFFFFF;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}

QPushButton#TableActionBtnDanger {
    background-color: rgba(215, 50, 75, 185);
    border: 1px solid rgba(255, 165, 175, 150);
    border-radius: 7px;
    color: #FFFFFF;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}

/* Smoked Crystal Input Controls */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background-color: rgba(8, 20, 42, 165);
    border-top: 1px solid rgba(255, 255, 255, 80);
    border-left: 1px solid rgba(255, 255, 255, 60);
    border-right: 1px solid rgba(135, 210, 255, 60);
    border-bottom: 1px solid rgba(120, 205, 255, 70);
    border-radius: 10px;
    color: #F4F9FF;
    padding: 6px 10px;
    font-size: 13px;
}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1.5px solid #4AE8FF;
    background-color: rgba(10, 28, 56, 205);
}

QComboBox::drop-down { border: none; padding-right: 8px; }

QComboBox QAbstractItemView {
    background-color: #0D1E3B;
    border: 1px solid rgba(135, 225, 255, 145);
    border-radius: 10px;
    selection-background-color: rgba(52, 205, 255, 110);
    selection-color: #FFFFFF;
    color: #F2F7FF;
    padding: 4px;
}

/* Sliders & Progress Bars */
QSlider::groove:horizontal {
    height: 5px;
    background: rgba(255, 255, 255, 38);
    border-radius: 2px;
}

QSlider::sub-page:horizontal {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #45F0FF, stop:1 #2A88FF);
    border-radius: 2px;
}

QSlider::handle:horizontal {
    background: #6AF2FF;
    border: 2px solid #FFFFFF;
    width: 15px;
    margin-top: -5px;
    margin-bottom: -5px;
    border-radius: 8px;
}

QProgressBar {
    background-color: rgba(8, 20, 42, 165);
    border: 1px solid rgba(255, 255, 255, 85);
    border-radius: 8px;
    text-align: center;
    color: #FFFFFF;
    font-weight: 700;
    height: 16px;
}

QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3CEFFF, stop:1 #2B7BFF);
    border-radius: 7px;
}

/* Glass Tables */
QTableWidget, QTableView {
    background-color: rgba(9, 22, 44, 145);
    border: 1px solid rgba(255, 255, 255, 90);
    border-radius: 12px;
    gridline-color: rgba(190, 230, 255, 28);
    color: #F2F7FF;
    selection-background-color: rgba(56, 210, 255, 75);
    selection-color: #FFFFFF;
}

QHeaderView::section {
    background-color: rgba(255, 255, 255, 24);
    color: #BEE4FF;
    padding: 7px;
    border: none;
    border-bottom: 1px solid rgba(255, 255, 255, 70);
    font-weight: 700;
}

/* Scrollbars */
QScrollBar:vertical {
    border: none;
    background: rgba(255, 255, 255, 10);
    width: 8px;
    border-radius: 4px;
}

QScrollBar::handle:vertical {
    background: rgba(175, 230, 255, 95);
    min-height: 24px;
    border-radius: 4px;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }

/* Checkboxes & Log */
QCheckBox { spacing: 8px; font-size: 13px; color: #F2F7FF; }
QCheckBox::indicator {
    width: 18px; height: 18px;
    border: 1px solid rgba(255, 255, 255, 130);
    border-radius: 5px;
    background-color: rgba(8, 22, 44, 170);
}
QCheckBox::indicator:checked {
    background-color: #29D8FF;
    border-color: #FFFFFF;
}

QPlainTextEdit#LogView {
    background-color: rgba(6, 16, 34, 180);
    border: 1px solid rgba(255, 255, 255, 85);
    border-radius: 12px;
    color: #9EEFFF;
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 11px;
    padding: 8px;
}

/* Welcome Screen Crystal Cards */
QFrame#WelcomeCard {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(255, 255, 255, 50), stop:0.35 rgba(185, 228, 255, 26), stop:1 rgba(95, 175, 255, 20));
    border-top: 1.5px solid rgba(255, 255, 255, 195);
    border-left: 1.5px solid rgba(255, 255, 255, 135);
    border-right: 1px solid rgba(135, 215, 255, 75);
    border-bottom: 1px solid rgba(85, 175, 255, 65);
    border-radius: 20px;
    padding: 20px;
}

QFrame#WelcomeCard:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(255, 255, 255, 68), stop:0.4 rgba(170, 232, 255, 38), stop:1 rgba(75, 185, 255, 32));
    border-top: 1.5px solid #96F2FF;
    border-left: 1.5px solid rgba(180, 245, 255, 210);
}

QLabel#WelcomeHeroTitle { font-size: 27px; font-weight: 800; color: #FFFFFF; }
QLabel#WelcomeHeroSub { font-size: 14px; color: #BDDDFC; }
QLabel#WelcomeCardTitle { font-size: 18px; font-weight: 700; color: #FFFFFF; }
QLabel#WelcomeCardTag { font-size: 12px; font-weight: 700; color: #5BE8FF; }
QLabel#WelcomeCardDesc { font-size: 13px; color: #DCEBFF; line-height: 1.42; }

QPushButton#HomeSwitchBtn {
    text-align: left;
    padding: 8px 14px;
    background-color: rgba(255, 255, 255, 28);
    border: 1px solid rgba(255, 255, 255, 120);
    border-radius: 11px;
    color: #7AEBFF;
    font-size: 12px;
    font-weight: 700;
    margin: 4px 8px 10px 8px;
}

QPushButton#HomeSwitchBtn:hover {
    background-color: rgba(70, 225, 255, 58);
    border-color: #8CF2FF;
    color: #FFFFFF;
}

/* Tabs & Browsers */
QTabWidget::pane {
    border: 1px solid rgba(255, 255, 255, 95);
    border-radius: 12px;
    background-color: rgba(10, 24, 48, 165);
    top: -1px;
}
QTabBar::tab {
    background-color: rgba(255, 255, 255, 20);
    border: 1px solid rgba(255, 255, 255, 70);
    border-bottom: none;
    border-top-left-radius: 10px;
    border-top-right-radius: 10px;
    padding: 7px 14px;
    margin-right: 4px;
    color: #C2DFFF;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: rgba(55, 210, 255, 52);
    color: #FFFFFF;
    border-bottom: 2px solid #5AE8FF;
}
QTextBrowser {
    background-color: rgba(8, 20, 42, 165);
    border: none;
    color: #F2F7FF;
    padding: 10px;
}
"""

# ==============================================================================
# NEUMORPHISM STYLESHEET (Tactile Soft-UI Molded Clay & Dual Studio Bevels)
# ==============================================================================
NEUMORPHISM_STYLE = """
/* Unified Matte Soft-Clay Canvas */
QWidget {
    background-color: #E3E8F0;
    color: #232D3F;
    font-family: 'Segoe UI Variable Text', 'SF Pro Text', 'Segoe UI', sans-serif;
    font-size: 13px;
    selection-background-color: #4D74F9;
    selection-color: #FFFFFF;
}

QScrollArea, QScrollArea > QWidget > QWidget, QSplitter, QStackedWidget {
    background-color: #E3E8F0;
    border: none;
}

/* Soft Extruded Sidebar */
#Sidebar {
    background-color: #DFE5EE;
    border-right: 2px solid #C8D1DF;
}

#SidebarTitle {
    font-size: 16px;
    font-weight: 800;
    color: #1D2636;
    background: transparent;
}

#SidebarSub {
    font-size: 11px;
    color: #5C6A82;
    padding-left: 12px;
    padding-bottom: 8px;
    background: transparent;
}

QPushButton#NavBtn {
    text-align: left;
    padding: 10px 16px;
    border: 1px solid transparent;
    border-radius: 12px;
    background-color: transparent;
    color: #3D4A5F;
    font-size: 13px;
    font-weight: 600;
    margin: 3px 8px;
}

QPushButton#NavBtn:hover {
    background-color: #E8EDF5;
    border-top: 1.5px solid #FFFFFF;
    border-left: 1.5px solid #FFFFFF;
    border-right: 1.5px solid #C6CFD9;
    border-bottom: 1.5px solid #BDC7D6;
    color: #1D2636;
}

QPushButton#NavBtn:checked, QPushButton#NavBtn[active="true"] {
    /* Debossed active pill inside soft clay */
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #D4DCE8, stop:1 #EAEEF5);
    border-top: 2px solid #BFC8D7;
    border-left: 3px solid #4D74F9;
    border-right: 1.5px solid #FFFFFF;
    border-bottom: 1.5px solid #FFFFFF;
    color: #3358D4;
    font-weight: 700;
}

QPushButton#ThemeToggleBtn {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #EDF1F7, stop:1 #DBE2EC);
    border-top: 2px solid #FFFFFF;
    border-left: 2px solid #FFFFFF;
    border-right: 2px solid #C0CAD8;
    border-bottom: 2px solid #B7C2D1;
    border-radius: 12px;
    color: #2B364B;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 600;
    margin: 4px 12px;
}

QPushButton#ThemeToggleBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #F3F6FA, stop:1 #E1E7F0);
    color: #3358D4;
}

/* Raised Extruded Neumorphic Cards */
QFrame#Card {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ECEFF5, stop:1 #DCE2EC);
    border-top: 2px solid #FFFFFF;
    border-left: 2px solid #FFFFFF;
    border-right: 2px solid #C1CBD9;
    border-bottom: 2px solid #B6C1D1;
    border-radius: 16px;
    padding: 14px;
}

QFrame#Card:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #F0F3F8, stop:1 #DFE5EE);
}

QLabel#CardTitle {
    font-size: 14px;
    font-weight: 700;
    color: #1D2636;
    margin-bottom: 4px;
    background: transparent;
}

QLabel#CardSub {
    font-size: 12px;
    color: #5C6A82;
    background: transparent;
}

/* Debossed Nested Wells & Telemetry Chips */
QFrame#NestedOptionsFrame, QFrame#TelemetryChip {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #D6DEE9, stop:0.25 #DFE5EF, stop:1 #EAEFF6);
    border-top: 2px solid #BFC8D7;
    border-left: 2px solid #BFC8D7;
    border-right: 1.5px solid #FFFFFF;
    border-bottom: 1.5px solid #FFFFFF;
    border-radius: 12px;
    padding: 10px;
}

QLabel#ChipTitle { font-size: 10px; color: #5D6B82; font-weight: 700; background: transparent; }
QLabel#ChipValue { font-size: 15px; font-weight: 700; color: #1E283A; background: transparent; }

QLabel#EffectiveMultiplierBanner {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #DCE6FA, stop:1 #CFDDF7);
    border-top: 1.5px solid #FFFFFF;
    border-left: 1.5px solid #FFFFFF;
    border-right: 1.5px solid #AEC0E4;
    border-bottom: 1.5px solid #A4B7DE;
    border-radius: 12px;
    color: #2B52D1;
    padding: 8px 12px;
    font-weight: 700;
}

QLabel#ForecastBox {
    background-color: #DCE3EE;
    border-top: 1.5px solid #BCC6D6;
    border-left: 1.5px solid #BCC6D6;
    border-right: 1.5px solid #FFFFFF;
    border-bottom: 1.5px solid #FFFFFF;
    border-radius: 10px;
    color: #46536A;
    padding: 8px 12px;
    font-size: 12px;
}

QLabel#ActiveJobTitle, QLabel#HistoryJobTitle, QLabel#GaugeValue {
    font-size: 18px;
    font-weight: 800;
    color: #1D2636;
    background: transparent;
}

QLabel#ActiveRoundInfo { color: #365DE0; font-weight: 700; font-size: 13px; background: transparent; }
QLabel#HistoryJobMeta, QLabel#GaugeSub { color: #5B6980; font-size: 12px; background: transparent; }
QLabel#GaugeTitle { font-size: 11px; font-weight: 700; color: #5B6980; letter-spacing: 0.5px; background: transparent; }

/* Sculpted Pill Buttons (Extruded -> Depressed on click) */
QPushButton {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #EFF3F8, stop:1 #DCE2EC);
    border-top: 2px solid #FFFFFF;
    border-left: 2px solid #FFFFFF;
    border-right: 2px solid #C0CAD8;
    border-bottom: 2px solid #B5C0D0;
    border-radius: 12px;
    color: #232D3F;
    padding: 7px 16px;
    font-weight: 600;
    font-size: 13px;
}

QPushButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #F4F7FB, stop:1 #E2E8F1);
    color: #3156D6;
}

QPushButton:pressed {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #D4DCE8, stop:1 #E8EDF5);
    border-top: 2px solid #B8C2D2;
    border-left: 2px solid #B8C2D2;
    border-right: 2px solid #FFFFFF;
    border-bottom: 2px solid #FFFFFF;
}

QPushButton:disabled {
    background-color: #DCE2EB;
    border: 1px solid #CFD7E3;
    color: #9AA5B8;
}

QPushButton#PrimaryBtn {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #6E93FF, stop:1 #4169EE);
    border-top: 2px solid #A4BEFF;
    border-left: 2px solid #96B3FF;
    border-right: 2px solid #2D50C8;
    border-bottom: 2px solid #2545B5;
    color: #FFFFFF;
    font-weight: 700;
}

QPushButton#PrimaryBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #7DA0FF, stop:1 #4E76F5);
}

QPushButton#PrimaryBtn:pressed {
    background: #3A60DB;
    border-top: 2px solid #2545B5;
    border-left: 2px solid #2545B5;
    border-right: 2px solid #96B3FF;
    border-bottom: 2px solid #96B3FF;
}

QPushButton#DangerBtn {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #FF6B7E, stop:1 #D9384F);
    border-top: 2px solid #FFA8B3;
    border-left: 2px solid #FFA8B3;
    border-right: 2px solid #A82336;
    border-bottom: 2px solid #961D2F;
    color: #FFFFFF;
    font-weight: 700;
}

QPushButton#TableActionBtn {
    background-color: #E7ECF3;
    border-top: 1.5px solid #FFFFFF;
    border-left: 1.5px solid #FFFFFF;
    border-right: 1.5px solid #BDC7D6;
    border-bottom: 1.5px solid #B5C0D0;
    border-radius: 7px;
    color: #243044;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}

QPushButton#TableActionBtnPrimary {
    background-color: #4D74F9;
    border-top: 1.5px solid #96B3FF;
    border-bottom: 1.5px solid #2A4DC2;
    border-radius: 7px;
    color: #FFFFFF;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}

QPushButton#TableActionBtnDanger {
    background-color: #E25166;
    border-top: 1.5px solid #FF9FAD;
    border-bottom: 1.5px solid #A62639;
    border-radius: 7px;
    color: #FFFFFF;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}

/* Debossed Pressed-In Input Fields */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #D4DCE8, stop:0.22 #DDE4EE, stop:1 #EDF1F8);
    border-top: 2px solid #BCC6D6;
    border-left: 2px solid #BCC6D6;
    border-right: 1.5px solid #FFFFFF;
    border-bottom: 1.5px solid #FFFFFF;
    border-radius: 10px;
    color: #1D2636;
    padding: 6px 10px;
    font-size: 13px;
}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 2px solid #4D74F9;
    background: #EAEEF6;
}

QComboBox::drop-down { border: none; padding-right: 8px; }

QComboBox QAbstractItemView {
    background-color: #E8EDF4;
    border: 1.5px solid #C2CCD9;
    border-radius: 10px;
    selection-background-color: #4D74F9;
    selection-color: #FFFFFF;
    color: #1D2636;
    padding: 4px;
}

/* Sliders & Recessed Progress Bars */
QSlider::groove:horizontal {
    height: 6px;
    background: #CFD8E5;
    border-top: 1px solid #B5C0D0;
    border-bottom: 1px solid #FFFFFF;
    border-radius: 3px;
}

QSlider::sub-page:horizontal {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6E93FF, stop:1 #4169EE);
    border-radius: 3px;
}

QSlider::handle:horizontal {
    background: #EFF3F9;
    border-top: 2px solid #FFFFFF;
    border-bottom: 2px solid #96A8C4;
    border-left: 2px solid #FFFFFF;
    border-right: 2px solid #A8B8D0;
    width: 16px;
    margin-top: -5px;
    margin-bottom: -5px;
    border-radius: 9px;
}

QProgressBar {
    background-color: #D7DFE9;
    border-top: 2px solid #B9C3D3;
    border-left: 2px solid #B9C3D3;
    border-right: 1.5px solid #FFFFFF;
    border-bottom: 1.5px solid #FFFFFF;
    border-radius: 9px;
    text-align: center;
    color: #1D2636;
    font-weight: 700;
    height: 16px;
}

QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6E93FF, stop:1 #3F68ED);
    border-radius: 7px;
}

/* Debossed Table Surface */
QTableWidget, QTableView {
    background-color: #E7ECF3;
    border-top: 2px solid #BCC6D6;
    border-left: 2px solid #BCC6D6;
    border-right: 2px solid #FFFFFF;
    border-bottom: 2px solid #FFFFFF;
    border-radius: 12px;
    gridline-color: #D1D9E6;
    color: #1D2636;
    selection-background-color: #DCE6FB;
    selection-color: #1A3A9C;
}

QHeaderView::section {
    background-color: #DFE5EE;
    color: #425068;
    padding: 7px;
    border: none;
    border-bottom: 1.5px solid #C2CCD9;
    font-weight: 700;
}

/* Scrollbars */
QScrollBar:vertical {
    border: none;
    background: #DAE1EC;
    width: 8px;
    border-radius: 4px;
}

QScrollBar::handle:vertical {
    background: #B4C0D2;
    min-height: 24px;
    border-radius: 4px;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }

/* Checkboxes & Log */
QCheckBox { spacing: 8px; font-size: 13px; color: #232D3F; background: transparent; }
QCheckBox::indicator {
    width: 18px; height: 18px;
    border-top: 2px solid #B8C2D2;
    border-left: 2px solid #B8C2D2;
    border-right: 1.5px solid #FFFFFF;
    border-bottom: 1.5px solid #FFFFFF;
    border-radius: 5px;
    background-color: #DCE3EE;
}
QCheckBox::indicator:checked {
    background-color: #4D74F9;
    border-color: #365CE0;
}

QPlainTextEdit#LogView {
    background-color: #DCE3EE;
    border-top: 2px solid #BAC4D4;
    border-left: 2px solid #BAC4D4;
    border-right: 1.5px solid #FFFFFF;
    border-bottom: 1.5px solid #FFFFFF;
    border-radius: 12px;
    color: #1F449C;
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 11px;
    padding: 8px;
}

/* Welcome Screen Tactile Clay Cards */
QFrame#WelcomeCard {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #EEF2F8, stop:1 #DCE2EC);
    border-top: 2px solid #FFFFFF;
    border-left: 2px solid #FFFFFF;
    border-right: 2px solid #BFC9D8;
    border-bottom: 2px solid #B4BFCF;
    border-radius: 20px;
    padding: 20px;
}

QFrame#WelcomeCard:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #F3F6FB, stop:1 #E0E7F2);
    border-top: 2px solid #FFFFFF;
    border-left: 2px solid #FFFFFF;
    border-right: 2px solid #9DB4EE;
    border-bottom: 2px solid #8DA7E8;
}

QLabel#WelcomeHeroTitle { font-size: 27px; font-weight: 800; color: #192232; background: transparent; }
QLabel#WelcomeHeroSub { font-size: 14px; color: #526078; background: transparent; }
QLabel#WelcomeCardTitle { font-size: 18px; font-weight: 800; color: #1A2334; background: transparent; }
QLabel#WelcomeCardTag { font-size: 12px; font-weight: 700; color: #3D65E8; background: transparent; }
QLabel#WelcomeCardDesc { font-size: 13px; color: #39465B; line-height: 1.42; background: transparent; }

QPushButton#HomeSwitchBtn {
    text-align: left;
    padding: 8px 14px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #EEF2F8, stop:1 #DCE2EC);
    border-top: 2px solid #FFFFFF;
    border-left: 2px solid #FFFFFF;
    border-right: 2px solid #BDC7D6;
    border-bottom: 2px solid #B4BFCF;
    border-radius: 12px;
    color: #365CE0;
    font-size: 12px;
    font-weight: 700;
    margin: 4px 8px 10px 8px;
}

QPushButton#HomeSwitchBtn:hover {
    color: #2042BC;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #F4F7FB, stop:1 #E2E8F1);
}

/* Tabs & Browsers */
QTabWidget::pane {
    border-top: 2px solid #FFFFFF;
    border-left: 2px solid #FFFFFF;
    border-right: 2px solid #C0CAD8;
    border-bottom: 2px solid #B6C1D1;
    border-radius: 12px;
    background-color: #E7ECF3;
    top: -1px;
}
QTabBar::tab {
    background-color: #DCE2EC;
    border: 1.5px solid #C6CFD9;
    border-bottom: none;
    border-top-left-radius: 10px;
    border-top-right-radius: 10px;
    padding: 7px 14px;
    margin-right: 4px;
    color: #4D5B72;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #EDF1F8;
    color: #365CE0;
    border-bottom: 2px solid #4D74F9;
}
QTextBrowser {
    background-color: #E9EEF5;
    border: none;
    color: #1D2636;
    padding: 10px;
}
"""


def _build_shell_header_qss(
    header_bg: str,
    border: str,
    title_fg: str,
    sub_fg: str,
    pill_bg: str,
    pill_hover: str,
    pill_border: str,
    accent: str,
    worker_idle_bg: str,
    worker_active_bg: str,
) -> str:
    """Shared Fluent chrome rules for TopHeaderBar and CollapsibleNavRail."""
    return f"""
QFrame#TopHeaderBar {{
    background-color: {header_bg};
    border-bottom: 1px solid {border};
}}
QLabel#HeaderAppTitle {{
    font-size: 15px;
    font-weight: 700;
    color: {title_fg};
    background: transparent;
    border: none;
}}
QLabel#HeaderSubtitle {{
    font-size: 12px;
    color: {sub_fg};
    background: transparent;
    border: none;
}}
QPushButton#RailToggleBtn, QPushButton#HeaderPillBtn {{
    background-color: {pill_bg};
    border: 1px solid {pill_border};
    border-radius: 6px;
    color: {title_fg};
    font-size: 12px;
    font-weight: 600;
    padding: 6px 12px;
}}
QPushButton#RailToggleBtn:hover, QPushButton#HeaderPillBtn:hover {{
    background-color: {pill_hover};
    border-color: {accent};
}}
QPushButton#RailToggleBtn {{
    padding: 4px;
    font-size: 15px;
}}
QLabel#WorkerStatusPill {{
    background-color: {worker_idle_bg};
    border: 1px solid {pill_border};
    border-radius: 12px;
    color: {sub_fg};
    font-size: 11px;
    font-weight: 600;
    padding: 4px 10px;
}}
QLabel#WorkerStatusPill[busy="true"] {{
    background-color: {worker_active_bg};
    border-color: {accent};
    color: {accent};
}}
QFrame#Sidebar[collapsed="true"] QPushButton#NavBtn {{
    text-align: center;
    padding: 8px 4px;
    margin: 2px 6px;
    font-size: 15px;
}}
QFrame#Sidebar[collapsed="true"] QPushButton#HomeSwitchBtn,
QFrame#Sidebar[collapsed="true"] QPushButton#ThemeToggleBtn {{
    text-align: center;
    padding: 8px 4px;
    margin: 4px 6px;
    font-size: 14px;
}}
"""


_SHELL_HEADER_QSS = {
    "dark": _build_shell_header_qss(
        header_bg="#0B0F1A",
        border="#1E293B",
        title_fg="#F1F5F9",
        sub_fg="#94A3B8",
        pill_bg="#161D2E",
        pill_hover="#1E293B",
        pill_border="#2B364D",
        accent="#38BDF8",
        worker_idle_bg="#131A2B",
        worker_active_bg="#0C2D48",
    ),
    "light": _build_shell_header_qss(
        header_bg="#EAECEF",
        border="#DCE1EA",
        title_fg="#14181F",
        sub_fg="#525C6E",
        pill_bg="#FFFFFF",
        pill_hover="#F4F6FA",
        pill_border="#CFD6E2",
        accent="#0067B8",
        worker_idle_bg="#FFFFFF",
        worker_active_bg="#E6F2FB",
    ),
    "liquid_glass": _build_shell_header_qss(
        header_bg="rgba(12, 24, 48, 210)",
        border="rgba(120, 200, 255, 85)",
        title_fg="#F2F7FF",
        sub_fg="#A6C4EA",
        pill_bg="rgba(255, 255, 255, 24)",
        pill_hover="rgba(255, 255, 255, 42)",
        pill_border="rgba(160, 215, 255, 90)",
        accent="#3CEFFF",
        worker_idle_bg="rgba(18, 36, 68, 175)",
        worker_active_bg="rgba(18, 86, 130, 195)",
    ),
    "neumorphism": _build_shell_header_qss(
        header_bg="#DCE2EC",
        border="#C4CEDB",
        title_fg="#1A2334",
        sub_fg="#526078",
        pill_bg="#E7ECF3",
        pill_hover="#F2F5FA",
        pill_border="#C6CFD9",
        accent="#365CE0",
        worker_idle_bg="#E3E8F0",
        worker_active_bg="#DCE6FB",
    ),
}


def get_theme_stylesheet(theme_name: str) -> str:
    """Return QSS stylesheet for 'dark', 'light', 'liquid_glass', or 'neumorphism'."""
    key = (theme_name or "dark").lower()
    if key == "light":
        return FLUENT_LIGHT_STYLE + _SHELL_HEADER_QSS["light"]
    if key in ("liquid_glass", "glass", "liquid"):
        return LIQUID_GLASS_STYLE + _SHELL_HEADER_QSS["liquid_glass"]
    if key in ("neumorphism", "neumorphic", "soft"):
        return NEUMORPHISM_STYLE + _SHELL_HEADER_QSS["neumorphism"]
    return FLUENT_DARK_STYLE + _SHELL_HEADER_QSS["dark"]


def _apply_windows_dwm_frame(root: QWidget, theme_name: str) -> None:
    """Apply matching Windows 11 DWM titlebar caption, border & rounded corner attributes."""
    import sys
    if sys.platform != "win32" or not root.isWindow() or not root.isVisible():
        return
    try:
        import ctypes
        hwnd = int(root.winId())
        if not hwnd:
            return
        dwmapi = ctypes.windll.dwmapi
        key = (theme_name or "dark").lower()
        dark_val = ctypes.c_int(0 if key in ("light", "neumorphism") else 1)
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_val), ctypes.sizeof(dark_val))
        # DWMWA_WINDOW_CORNER_PREFERENCE = 33 -> DWMWCP_ROUND (2)
        corner = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner), ctypes.sizeof(corner))
        # COLORREF format is 0x00BBGGRR
        cap_map = {
            "dark": 0x001A0F0B,         # #0B0F1A
            "light": 0x00EFECE8,        # #E8ECEF
            "liquid_glass": 0x0030180C, # #0C1830
            "neumorphism": 0x00ECE2DC,  # #DCE2EC
        }
        bdr_map = {
            "dark": 0x004B3628,         # #28364B
            "light": 0x00EADCD2,        # #D2DCEA
            "liquid_glass": 0x00885A34, # #345A88
            "neumorphism": 0x00DBCEC4,  # #C4CEDB
        }
        caption_col = ctypes.c_uint32(cap_map.get(key, 0x001A0F0B))
        border_col = ctypes.c_uint32(bdr_map.get(key, 0x004B3628))
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_col), ctypes.sizeof(caption_col))
        dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border_col), ctypes.sizeof(border_col))
    except Exception:
        pass


def apply_theme_effects(root: QWidget, theme_name: str) -> None:
    """Apply or remove dynamic soft shadows for Liquid Glass & Neumorphism cards."""
    _apply_windows_dwm_frame(root, theme_name)
    key = (theme_name or "dark").lower()
    target_names = {"WelcomeCard", "Card"}
    for frame in root.findChildren(QFrame):
        if frame.objectName() not in target_names:
            continue
        if key in ("liquid_glass", "glass", "liquid"):
            eff = QGraphicsDropShadowEffect(frame)
            eff.setBlurRadius(28)
            eff.setOffset(0, 10)
            eff.setColor(QColor(0, 14, 38, 155))
            frame.setGraphicsEffect(eff)
        elif key in ("neumorphism", "neumorphic", "soft"):
            eff = QGraphicsDropShadowEffect(frame)
            eff.setBlurRadius(22)
            eff.setOffset(6, 6)
            eff.setColor(QColor(158, 172, 194, 175))
            frame.setGraphicsEffect(eff)
        else:
            if frame.graphicsEffect() is not None:
                frame.setGraphicsEffect(None)
