"""Small shared widgets and Windows helpers."""
from __future__ import annotations

import datetime as dt
import sys

from PySide6.QtCore import QDate, QEvent, QObject, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QMouseEvent, QTextCursor
from PySide6.QtWidgets import (QApplication, QCalendarWidget, QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from .. import dates, themes
from ..parser import parse_day
from .icons import apply_icon, make_icon


def repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def set_prop(w: QWidget, name: str, value) -> None:
    if w.property(name) != value:
        w.setProperty(name, value)
        repolish(w)


def round_corners(w: QWidget) -> None:
    """Ask Windows 11 to round a frameless window's corners. Harmless elsewhere."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        pref = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(int(w.winId()), 33, ctypes.byref(pref),
                                                   ctypes.sizeof(pref))
    except Exception:
        pass


def _to_date(iso: str) -> dt.date | None:
    return dates.from_iso(iso)


def _day_text(d: dt.date) -> str:
    return f"{d:%a}, {dates.fmt(d)}, {d.year}"


class DayPicker(QFrame):
    """The calendar a DateField opens: type a date the way quick add takes it, or click a day.

    Nothing changes until a day is picked; Esc or clicking elsewhere leaves the date alone."""

    picked = Signal(str)          # ISO date, or "" for Clear

    def __init__(self, parent: QWidget, value: str, after: str = "", empty_text: str = "No date"):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("Popup")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.after = _to_date(after)          # the end of a range has to come after its start
        self._done = False
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(6)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Type a date: fri, dec 5, 12/5…")
        self.edit.textChanged.connect(self._typed)
        self.edit.returnPressed.connect(self._entered)
        v.addWidget(self.edit)
        self.hint = QLabel()
        self.hint.setObjectName("Hint")
        v.addWidget(self.hint)
        self.cal = QCalendarWidget()
        self.cal.setGridVisible(False)
        self.cal.setDateEditEnabled(False)    # typing goes in the box above
        self.cal.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        if self.after is not None:
            first = self.after + dates.ONE_DAY
            self.cal.setMinimumDate(QDate(first.year, first.month, first.day))
        self._current = _to_date(value)
        start = self._current or (self.after + dates.ONE_DAY if self.after else dt.date.today())
        self.cal.setSelectedDate(QDate(start.year, start.month, start.day))
        self.cal.clicked.connect(self._clicked)
        self.cal.activated.connect(self._clicked)
        v.addWidget(self.cal)
        row = QHBoxLayout()
        today = QPushButton("Today")
        today.clicked.connect(lambda: self._pick(dt.date.today()))
        clear = QPushButton("Clear")
        clear.clicked.connect(lambda: self._pick(None))
        for b in (today, clear):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        if not self._allowed(dt.date.today()):
            today.hide()
        if not value:
            clear.hide()
        self._empty_text = empty_text
        EscFilter(self.edit, self.close)
        self._typed("")

    def _allowed(self, day: dt.date) -> bool:
        return self.after is None or day > self.after

    def _read(self) -> dt.date | None:
        return parse_day(self.edit.text(), dt.date.today(), self.after)

    def _typed(self, _text: str) -> None:
        if not self.edit.text().strip():
            self.hint.setText(_day_text(self._current) if self._current else self._empty_text)
            return
        day = self._read()
        if day is None:
            self.hint.setText("Try fri, tomorrow, dec 5 or 12/5")
        elif not self._allowed(day):
            self.hint.setText(f"Pick a day after {dates.fmt(self.after)}")
        else:
            self.hint.setText(f"{_day_text(day)}: press Enter")
            self.cal.setSelectedDate(QDate(day.year, day.month, day.day))

    def _entered(self) -> None:
        if not self.edit.text().strip():
            self.close()
            return
        day = self._read()
        if day is not None and self._allowed(day):
            self._pick(day)

    def _clicked(self, d: QDate) -> None:
        self._pick(dt.date(d.year(), d.month(), d.day()))

    def _pick(self, day: dt.date | None) -> None:
        if self._done:                        # a double-click reports the day twice
            return
        self._done = True
        self.picked.emit(day.isoformat() if day else "")
        self.close()

    def show_under(self, anchor: QWidget) -> None:
        self.adjustSize()
        pos = anchor.mapToGlobal(QPoint(0, anchor.height() + 4))
        screen = anchor.screen().availableGeometry()
        pos.setX(max(screen.left() + 4, min(pos.x(), screen.right() - self.width() - 4)))
        if pos.y() + self.height() > screen.bottom():
            pos.setY(max(screen.top() + 4, anchor.mapToGlobal(QPoint(0, 0)).y() - self.height() - 4))
        self.move(pos)
        self.show()
        self.edit.setFocus()


class DateField(QPushButton):
    """A date box that can be empty. Clicking anywhere on it opens the calendar (DayPicker)."""

    dateChanged = Signal()

    def __init__(self, empty_text: str = "No date", after=None):
        super().__init__()
        self.setObjectName("DateField")
        self.empty_text = empty_text
        self.after = after                    # for the end of a range: returns the start's ISO date
        self._iso = ""
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to pick or type a date")
        self.setMinimumWidth(122)
        self.setProperty("iconName", "calendar")
        apply_icon(self)
        self.clicked.connect(self.open_picker)
        self._show()

    def iso(self) -> str:
        return self._iso

    def set_iso(self, value: str) -> None:
        """Set the date without announcing a change."""
        self._iso = value if _to_date(value) else ""
        self._show()

    def _show(self) -> None:
        d = _to_date(self._iso)
        self.setText(f"{dates.fmt(d)}, {d.year}" if d else self.empty_text)
        set_prop(self, "empty", d is None)

    def open_picker(self) -> None:
        picker = DayPicker(self, self._iso, self.after() if self.after is not None else "", self.empty_text)
        picker.picked.connect(self._picked)
        picker.show_under(self)

    def _picked(self, iso: str) -> None:
        if iso != self._iso:
            self.set_iso(iso)
            self.dateChanged.emit()


class ElideLabel(QLabel):
    """A label that either wraps onto more lines or stays on one line and shortens itself with …
    (hovering a shortened one shows the whole text)."""

    clicked = Signal()

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._full = text
        self._wrap = False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._refresh()

    def set_wrap(self, wrap: bool) -> None:
        if wrap == self._wrap:
            return
        self._wrap = wrap
        self.setWordWrap(wrap)
        policy = self.sizePolicy()
        policy.setHeightForWidth(wrap)
        self.setSizePolicy(policy)
        self._refresh()
        self.updateGeometry()

    def wraps(self) -> bool:
        return self._wrap

    def setFullText(self, text: str) -> None:
        self._full = text
        self._refresh()

    def fullText(self) -> str:
        return self._full

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if not self._wrap:
            self._refresh()

    def minimumSizeHint(self) -> QSize:
        if self._wrap:
            return QSize(24, self.fontMetrics().height())
        return QSize(24, super().minimumSizeHint().height())

    def needed_height(self, width: int) -> int:
        """Height the whole text needs at this width (wrapped)."""
        rect = self.fontMetrics().boundingRect(0, 0, max(16, width), 10_000,
                                               int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignLeft),
                                               self._full)
        return max(self.fontMetrics().height(), rect.height())

    def mousePressEvent(self, e) -> None:
        if getattr(self, "clickable", False) and e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            e.accept()
            return
        super().mousePressEvent(e)

    def _refresh(self) -> None:
        if self._wrap:
            super().setText(self._full)
            self.setToolTip("")
            return
        width = max(16, self.width())
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, width)
        super().setText(shown)
        self.setToolTip(self._full if shown != self._full else "")


class GrowEdit(QPlainTextEdit):
    """A text box that wraps long text and grows taller as you type (one line to start).

    Single-line kind (the default): Enter emits submitted(modifiers) instead of a new line, and
    pasted line breaks become spaces, unless on_paste is set to take a multi-line paste instead.
    Multi-line kind (notes): Enter makes a new line as usual."""

    submitted = Signal(object)        # the keyboard modifiers held with Enter
    editingFinished = Signal()

    def __init__(self, text: str = "", max_lines: int = 6, multiline: bool = False,
                 parent: QWidget | None = None):
        super().__init__()
        if parent is not None:
            self.setParent(parent)
        self.max_lines = max_lines
        self.multiline = multiline
        self.on_paste = None
        self.on_escape = None             # called on Esc (e.g. undo the typing and close the field)
        self.setTabChangesFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if text:
            self.setPlainText(text)
        self.textChanged.connect(self._fit)
        self._fit()

    # QLineEdit-style names, so it drops in where a QLineEdit was
    def text(self) -> str:
        text = self.toPlainText() or ""
        return text if self.multiline else text.replace("\n", " ")

    def setText(self, text: str) -> None:
        self.setPlainText(text or "")
        self.moveCursor(QTextCursor.MoveOperation.End)

    def insert(self, text: str) -> None:
        self.insertPlainText(text)

    def event(self, e) -> bool:
        # Ctrl+Z / Ctrl+Y: the box's own undo while it has typing to undo, otherwise Docket's undo.
        if e.type() == QEvent.Type.ShortcutOverride:
            from PySide6.QtGui import QKeySequence
            doc = self.document()
            if (e.matches(QKeySequence.StandardKey.Undo) and not doc.isUndoAvailable()) or \
                    (e.matches(QKeySequence.StandardKey.Redo) and not doc.isRedoAvailable()):
                e.ignore()
                return False
        return super().event(e)

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape and self.on_escape is not None:
            self.on_escape()
            e.accept()
            return
        if not self.multiline and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.submitted.emit(e.modifiers())
            e.accept()
            return
        super().keyPressEvent(e)

    def insertFromMimeData(self, source) -> None:
        text = source.text() if source is not None else ""
        if not self.multiline:
            if self.on_paste is not None and len([x for x in text.splitlines() if x.strip()]) > 1:
                self.on_paste(text)
                return
            self.insertPlainText(" ".join(text.split()))
            return
        super().insertFromMimeData(source)

    def focusOutEvent(self, e) -> None:
        super().focusOutEvent(e)
        self.editingFinished.emit()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit()

    def _fit(self) -> None:
        fm = self.fontMetrics()
        margin = int(self.document().documentMargin()) * 2 + self.frameWidth() * 2 + 6
        width = max(40, self.viewport().width() - int(self.document().documentMargin()) * 2)
        text = self.toPlainText() or "X"
        flags = int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignLeft)
        lines_h = fm.boundingRect(0, 0, width, 100_000, flags, text + ("X" if text.endswith("\n") else "")).height()
        one = fm.lineSpacing()
        height = min(max(one, lines_h), one * self.max_lines) + margin
        if self.height() != height:
            self.setFixedHeight(height)


class ActionToast(QFrame):
    """A small message at the bottom of a window, with an optional button (Undo). Fades after a while."""

    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setObjectName("ActionToast")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 6, 6, 6)
        h.setSpacing(8)
        self.text = QLabel()
        self.text.setObjectName("ActionToastText")
        h.addWidget(self.text)
        self.button = QPushButton()
        self.button.setObjectName("LinkBtn")
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.button.clicked.connect(self._clicked)
        h.addWidget(self.button)
        self._callback = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_message(self, message: str, action: str, callback, window: QWidget | None) -> None:
        self.text.setText(message)
        self._callback = callback
        self.button.setText(action)
        self.button.setVisible(bool(action and callback))
        self.adjustSize()
        if window is not None:
            g = window.frameGeometry()
            x = g.center().x() - self.width() // 2
            y = g.bottom() - self.height() - 36
            if g.height() < self.height() + 60:          # a pill: just below it
                y = g.bottom() + 6
            self.move(x, y)
        else:
            screen = QApplication.primaryScreen()
            if screen is not None:
                a = screen.availableGeometry()
                self.move(a.center().x() - self.width() // 2, a.bottom() - self.height() - 40)
        self.show()
        round_corners(self)
        self.raise_()
        self._timer.start(6000 if action else 2500)

    def _clicked(self) -> None:
        cb, self._callback = self._callback, None
        self.hide()
        if cb is not None:
            cb()


class ChevronButton(QToolButton):
    """A button that opens a list: a proper chevron icon at its right end. Its style has to leave
    CHEVRON_ROOM of padding on the right. (Rule: icons in the interface, never text arrows.)"""

    CHEVRON_ROOM = 24

    def __init__(self):
        super().__init__()
        self._chevron = QLabel(self)
        self._chevron.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._chevron.setFixedSize(14, 14)
        self.refresh_chevron()

    def refresh_chevron(self) -> None:
        self._chevron.setPixmap(make_icon("chevron_down", themes.current["muted"], 14).pixmap(14, 14))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._chevron.move(self.width() - 14 - 7, (self.height() - 14) // 2)


class EscFilter(QObject):
    """Calls on_escape when Esc is pressed in the widget it's installed on (plain QLineEdits)."""

    def __init__(self, widget: QWidget, on_escape):
        super().__init__(widget)
        self.on_escape = on_escape
        widget.installEventFilter(self)

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Type.KeyPress and e.key() == Qt.Key.Key_Escape:
            self.on_escape()
            return True
        return False


class ClickLabel(QLabel):
    """A label you can click (the Time cell, the pill's time). Set clickable = True to use it."""

    clicked = Signal()
    clickable = False

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and getattr(self, "clickable", False):
            self.clicked.emit()
            e.accept()
            return
        super().mousePressEvent(e)


class ClickableWidget(QWidget):
    """Click to activate; with draggable=True a press-and-drag emits drag_started instead."""

    clicked = Signal()
    drag_started = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.draggable = False
        self._press: QPoint | None = None

    def mousePressEvent(self, e: QMouseEvent) -> None:
        # Accept the press so the matching release comes back to this widget.
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = e.position().toPoint()
        e.accept()

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if (self.draggable and self._press is not None and e.buttons() & Qt.MouseButton.LeftButton
                and (e.position().toPoint() - self._press).manhattanLength() >= QApplication.startDragDistance()):
            self._press = None
            self.drag_started.emit()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        pressed, self._press = self._press, None
        if (e.button() == Qt.MouseButton.LeftButton and pressed is not None
                and self.rect().contains(e.position().toPoint())):
            self.clicked.emit()
        super().mouseReleaseEvent(e)


class TitleBar(QWidget):
    """Drag to move, double-click to collapse into a pill.

    The main window uses Windows' own move (so it snaps to screen edges). List
    windows use a manual move so they can be dropped onto the main tab bar.
    """

    drag_moved = Signal(QPoint)      # global cursor position (manual mode)
    drag_released = Signal(QPoint)

    def __init__(self, title: str, leading: QWidget, parent: QWidget | None = None, manual: bool = False):
        super().__init__(parent)
        self.setObjectName("TitleBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(40)
        self.manual = manual
        self._press: QPoint | None = None
        self._dragging = False
        self._offset = QPoint()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(2)
        self.strip = QWidget()           # the list's colour, shown on pills
        self.strip.setFixedWidth(5)
        self.strip.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.strip.hide()
        lay.addWidget(self.strip)
        lay.addSpacing(10)
        self.check = QCheckBox()         # tick the top item, on pills
        self.check.setToolTip("Tick off this item")
        self.check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.check.hide()
        lay.addWidget(self.check)
        self.leading = leading
        lay.addWidget(leading)
        lay.addSpacing(8)
        self.name = ElideLabel(title)
        self.name.setObjectName("TitleName")
        lay.addWidget(self.name, 1)
        lay.addSpacing(6)
        self.extra = QLabel()
        self.extra.setObjectName("TitleExtra")
        lay.addWidget(self.extra)
        lay.addSpacing(4)
        self._lay = lay

    def add(self, w: QWidget) -> None:
        self._lay.addWidget(w)

    def begin_manual_drag(self, offset: QPoint) -> None:
        """Keep moving the window with the mouse (used when a tab is torn off)."""
        self._offset = offset
        self._dragging = True
        self.grabMouse()

    def mousePressEvent(self, e: QMouseEvent) -> None:
        super().mousePressEvent(e)
        win = self.window()
        if hasattr(win, "stop_pulse"):
            win.stop_pulse()
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = e.position().toPoint()
            e.accept()   # keep the following move events coming here

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        gpos = e.globalPosition().toPoint()
        if self._dragging:
            win = self.window()
            if hasattr(win, "drag_to"):
                win.drag_to(gpos - self._offset)
            else:
                win.move(gpos - self._offset)
            self.drag_moved.emit(gpos)
            e.accept()
            return
        if self._press is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            if (e.position().toPoint() - self._press).manhattanLength() >= QApplication.startDragDistance():
                if self.manual:
                    self._offset = gpos - self.window().pos()
                    self._dragging = True
                    self._press = None
                    self.drag_moved.emit(gpos)
                else:
                    self._press = None
                    handle = self.window().windowHandle()
                    if handle is not None:
                        handle.startSystemMove()
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        self._press = None
        if self._dragging:
            self._dragging = False
            self.releaseMouse()
            self.drag_released.emit(e.globalPosition().toPoint())
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:
        win = self.window()
        if hasattr(win, "toggle_collapse"):
            win.toggle_collapse()


# Windows hit-test codes for resizing a frameless window from its edges.
_HT = {(True, False, False, False): 10, (False, True, False, False): 11,
       (False, False, True, False): 12, (True, False, True, False): 13,
       (False, True, True, False): 14, (False, False, False, True): 15,
       (True, False, False, True): 16, (False, True, False, True): 17}


WM_NCHITTEST, WM_NCLBUTTONDBLCLK = 0x0084, 0x00A3
SIDE_EDGES = {10, 11, 13, 14, 16, 17}       # left/right edges and corners


def win_message(event_type, message):
    """The Windows MSG behind a nativeEvent, or None."""
    if sys.platform != "win32":
        return None
    try:
        if bytes(event_type) != b"windows_generic_MSG":
            return None
        from ctypes import wintypes
        return wintypes.MSG.from_address(int(message))
    except Exception:
        return None


def edge_hit_test(widget: QWidget, event_type, message, margin: int = 6):
    """For nativeEvent: lets Windows resize a frameless window from any edge.
    Returns the hit-test code, or None to let Qt handle the event normally."""
    if sys.platform != "win32":
        return None
    try:
        if bytes(event_type) != b"windows_generic_MSG":
            return None
        import ctypes
        from ctypes import wintypes
        msg = wintypes.MSG.from_address(int(message))
        if msg.message != 0x0084:          # WM_NCHITTEST
            return None
        x = ctypes.c_short(msg.lParam & 0xFFFF).value
        y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
        rect = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(msg.hWnd, ctypes.byref(rect))
        m = max(4, int(margin * widget.devicePixelRatioF()))
        key = (x < rect.left + m, x >= rect.right - m, y < rect.top + m, y >= rect.bottom - m)
        return _HT.get(key)
    except Exception:
        return None
