"""Status marks for tabs and the chat list, like a browser tab: spinner while running, “!” when the
assistant waits for you, ✓ when a reply arrived that you have not read, ✕ on an error."""
from __future__ import annotations

COLORS = {'running': '#4C8DF6', 'approval': '#E8A33D', 'queued': '#9AA0A6', 'done': '#3BB273',
          'error': '#E5534B', 'idle': '#9AA0A6'}
TEXT = {'running': 'Working', 'approval': 'Needs your answer', 'queued': 'Waiting for a free model',
        'done': 'Reply ready', 'error': 'Error', 'idle': 'Idle'}


def state_color(state: str) -> str:
    return COLORS.get(state, COLORS['idle'])


def state_text(state: str) -> str:
    return TEXT.get(state, state)


_cache = {}


def state_icon(state: str, frame: int = 0, unread: bool = True):
    """QIcon for a state; ``frame`` animates the running spinner (0–11)."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
    key = (state, frame % 12 if state == 'running' else 0, unread)
    if key in _cache:
        return _cache[key]
    size = 32
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    color = QColor(state_color(state))
    rect = QRectF(5, 5, size - 10, size - 10)
    if state == 'running':
        pen = QPen(QColor(color.red(), color.green(), color.blue(), 60), 4)
        p.setPen(pen)
        p.drawEllipse(rect)
        pen.setColor(color)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(rect, int(-(frame % 12) * 30 * 16), 110 * 16)
    elif state in ('approval', 'error', 'queued') or (state == 'done' and unread):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawEllipse(rect)
        mark = {'approval': '!', 'error': '✕', 'queued': '…', 'done': '✓'}[state]
        p.setPen(QColor('#FFFFFF'))
        font = QFont()
        font.setBold(True)
        font.setPixelSize(16)
        p.setFont(font)
        p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), mark)
    else:
        p.setPen(QPen(QColor(state_color('idle')), 2))
        p.drawEllipse(QRectF(11, 11, 10, 10))
    p.end()
    icon = QIcon(pix)
    _cache[key] = icon
    return icon
