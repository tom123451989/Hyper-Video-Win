"""Windows 11 Fluent Design theme system supporting both Dark and Light modes
for Hyper Video Win.
"""

# ==============================================================================
# DARK THEME STYLESHEET
# ==============================================================================
FLUENT_DARK_STYLE = """
/* Global Styles */
QWidget {
    background-color: #1e1e1e;
    color: #FFFFFF;
    font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;
    font-size: 13px;
    selection-background-color: #0078D4;
    selection-color: #FFFFFF;
}

/* Sidebar */
#Sidebar {
    background-color: #181818;
    border-right: 1px solid #2d2d2d;
}

#SidebarTitle {
    font-size: 16px;
    font-weight: 700;
    color: #FFFFFF;
}

#SidebarSub {
    font-size: 11px;
    color: #A6A6A6;
    padding-left: 12px;
    padding-bottom: 8px;
}

QPushButton#NavBtn {
    text-align: left;
    padding: 10px 16px;
    border: none;
    border-radius: 6px;
    background-color: transparent;
    color: #D0D0D0;
    font-size: 13px;
    font-weight: 500;
    margin: 2px 8px;
}

QPushButton#NavBtn:hover {
    background-color: #272727;
    color: #FFFFFF;
}

QPushButton#NavBtn:checked, QPushButton#NavBtn[active="true"] {
    background-color: #2b2b2b;
    color: #60CDFF;
    border-left: 3px solid #60CDFF;
    font-weight: 600;
}

QPushButton#ThemeToggleBtn {
    background-color: #252525;
    border: 1px solid #383838;
    border-radius: 6px;
    color: #D0D0D0;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 500;
    margin: 4px 12px;
}

QPushButton#ThemeToggleBtn:hover {
    background-color: #333333;
    color: #FFFFFF;
    border-color: #505050;
}

/* Cards & Panels */
QFrame#Card {
    background-color: #272727;
    border: 1px solid #383838;
    border-radius: 8px;
    padding: 14px;
}

QFrame#Card:hover {
    border: 1px solid #484848;
}

QLabel#CardTitle {
    font-size: 14px;
    font-weight: 600;
    color: #FFFFFF;
    margin-bottom: 4px;
}

QLabel#CardSub {
    font-size: 12px;
    color: #A6A6A6;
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
    background-color: #323232;
    border: 1px solid #3c3c3c;
    border-radius: 6px;
    color: #FFFFFF;
    padding: 7px 16px;
    font-weight: 500;
    font-size: 13px;
}

QPushButton:hover {
    background-color: #3d3d3d;
    border-color: #4c4c4c;
}

QPushButton:pressed {
    background-color: #292929;
}

QPushButton:disabled {
    background-color: #222222;
    border-color: #2d2d2d;
    color: #666666;
}

QPushButton#PrimaryBtn {
    background-color: #0078D4;
    border: 1px solid #1084d9;
    color: #FFFFFF;
    font-weight: 600;
}

QPushButton#PrimaryBtn:hover {
    background-color: #1084d9;
}

QPushButton#PrimaryBtn:pressed {
    background-color: #006cbe;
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
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background-color: #202020;
    border: 1px solid #3c3c3c;
    border-radius: 6px;
    color: #FFFFFF;
    padding: 6px 10px;
    font-size: 13px;
}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid #0078D4;
    background-color: #242424;
}

QComboBox::drop-down {
    border: none;
    padding-right: 8px;
}

QComboBox QAbstractItemView {
    background-color: #272727;
    border: 1px solid #383838;
    border-radius: 6px;
    selection-background-color: #0078D4;
    color: #FFFFFF;
    padding: 4px;
}

/* Sliders */
QSlider::groove:horizontal {
    height: 4px;
    background: #3c3c3c;
    border-radius: 2px;
}

QSlider::sub-page:horizontal {
    background: #0078D4;
    border-radius: 2px;
}

QSlider::handle:horizontal {
    background: #0078D4;
    border: 2px solid #FFFFFF;
    width: 14px;
    margin-top: -6px;
    margin-bottom: -6px;
    border-radius: 8px;
}

QSlider::handle:horizontal:hover {
    background: #60CDFF;
    border: 2px solid #FFFFFF;
}

/* Progress Bar */
QProgressBar {
    background-color: #202020;
    border: 1px solid #383838;
    border-radius: 6px;
    text-align: center;
    color: #FFFFFF;
    font-weight: 600;
    height: 16px;
}

QProgressBar::chunk {
    background-color: #0078D4;
    border-radius: 5px;
}

/* Tables */
QTableWidget, QTableView {
    background-color: #222222;
    border: 1px solid #333333;
    border-radius: 6px;
    gridline-color: #2d2d2d;
    color: #FFFFFF;
    selection-background-color: #005a9e;
    selection-color: #FFFFFF;
}

QHeaderView::section {
    background-color: #1a1a1a;
    color: #A6A6A6;
    padding: 6px;
    border: none;
    border-bottom: 1px solid #333333;
    font-weight: 600;
}

/* Scrollbars */
QScrollBar:vertical {
    border: none;
    background: #1e1e1e;
    width: 8px;
    margin: 0px;
}

QScrollBar::handle:vertical {
    background: #3e3e3e;
    min-height: 20px;
    border-radius: 4px;
}

QScrollBar::handle:vertical:hover {
    background: #505050;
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
    background-color: #252526;
    border: 1px solid #3c3c3c;
    border-radius: 12px;
    padding: 22px;
}

QFrame#WelcomeCard:hover {
    background-color: #2b2b2e;
    border: 1px solid #0078D4;
}

QLabel#WelcomeHeroTitle {
    font-size: 26px;
    font-weight: 700;
    color: #FFFFFF;
}

QLabel#WelcomeHeroSub {
    font-size: 14px;
    color: #A6A6A6;
}

QLabel#WelcomeCardTitle {
    font-size: 18px;
    font-weight: 700;
    color: #FFFFFF;
}

QLabel#WelcomeCardTag {
    font-size: 12px;
    font-weight: 600;
    color: #60CDFF;
}

QLabel#WelcomeCardDesc {
    font-size: 13px;
    color: #CCCCCC;
    line-height: 1.4;
}

QPushButton#HomeSwitchBtn {
    text-align: left;
    padding: 8px 14px;
    background-color: #252525;
    border: 1px solid #3c3c3c;
    border-radius: 6px;
    color: #60CDFF;
    font-size: 12px;
    font-weight: 600;
    margin: 4px 8px 10px 8px;
}

QPushButton#HomeSwitchBtn:hover {
    background-color: #303030;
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
    background-color: #E8E8E8;
    border-right: 1px solid #D5D5D5;
}

#SidebarTitle {
    font-size: 16px;
    font-weight: 700;
    color: #0F0F0F;
}

#SidebarSub {
    font-size: 11px;
    color: #5E5E5E;
    padding-left: 12px;
    padding-bottom: 8px;
}

QPushButton#NavBtn {
    text-align: left;
    padding: 10px 16px;
    border: none;
    border-radius: 6px;
    background-color: transparent;
    color: #2B2B2B;
    font-size: 13px;
    font-weight: 500;
    margin: 2px 8px;
}

QPushButton#NavBtn:hover {
    background-color: #DCDCDC;
    color: #000000;
}

QPushButton#NavBtn:checked, QPushButton#NavBtn[active="true"] {
    background-color: #FFFFFF;
    color: #0067B8;
    border-left: 3px solid #0067B8;
    font-weight: 600;
}

QPushButton#ThemeToggleBtn {
    background-color: #FFFFFF;
    border: 1px solid #CCCCCC;
    border-radius: 6px;
    color: #333333;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 500;
    margin: 4px 12px;
}

QPushButton#ThemeToggleBtn:hover {
    background-color: #F0F0F0;
    color: #000000;
    border-color: #AAAAAA;
}

/* Cards & Panels */
QFrame#Card {
    background-color: #FFFFFF;
    border: 1px solid #E5E5E5;
    border-radius: 8px;
    padding: 14px;
}

QFrame#Card:hover {
    border: 1px solid #D0D0D0;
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

def get_theme_stylesheet(theme_name: str) -> str:
    """Return QSS stylesheet for given theme name ('dark' or 'light')."""
    if theme_name.lower() == "light":
        return FLUENT_LIGHT_STYLE
    return FLUENT_DARK_STYLE
