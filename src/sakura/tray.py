"""The icon in the tray. The only part that needs PyQt6, which comes with the system; nothing else imports it."""

from datetime import datetime
from typing import Any

from .desk import glance, launcher, switch
from .ears import missing
from .focus import State, be_quiet

COLOURS = {"fine": "#e88fb0", "quiet": "#8a8a8a", "needs": "#e5a50a"}


def run(app: Any) -> int:
    try:
        from PyQt6.QtCore import QProcess, QTimer
        from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
        from PyQt6.QtWidgets import QApplication, QInputDialog, QMenu, QSystemTrayIcon
    except ImportError:
        print("The tray needs PyQt6: sudo apt install python3-pyqt6")
        return 1
    qt = QApplication(["sakura"])
    qt.setApplicationName("Sakura")
    qt.setQuitOnLastWindowClosed(False)
    icon, menu = QSystemTrayIcon(), QMenu()

    def picture(state: str) -> Any:
        """Five petals. Yellow when something needs the owner, grey while it is quiet."""
        image = QPixmap(64, 64)
        image.fill(QColor(0, 0, 0, 0))
        paint = QPainter(image)
        paint.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint.setPen(QColor(0, 0, 0, 0))
        paint.setBrush(QColor(COLOURS[state]))
        paint.translate(32, 32)
        for _ in range(5):
            paint.drawEllipse(-11, -30, 22, 27)
            paint.rotate(72)
        paint.end()
        return QIcon(image)

    def add(text: str, work: Any = None) -> None:
        action = QAction(text.replace("&", "&&"), menu)
        action.setEnabled(work is not None)
        if work is not None:
            action.triggered.connect(lambda _checked=False: work())
        menu.addAction(action)

    def capture() -> None:
        text, fine = QInputDialog.getText(None, "Sakura", "Note, todo: …, expense: …, reminder: … at 18:00")
        if fine and text.strip():
            try:
                app.captures.add(text.strip())
                icon.showMessage("Sakura", "Noted. To sort it: sakura capture inbox")
            except Exception as exc:
                icon.showMessage("Sakura", str(exc)[:200])

    def quiet(minutes: int | None) -> None:
        be_quiet(app.db, minutes) if minutes else State(app.db).set("quiet", None)
        show()

    def listen(on: bool) -> None:
        if problem := switch(app, "listen", on):
            icon.showMessage("Sakura", problem[:200])
        show()

    def show() -> None:
        try:
            now = glance(app)
        except Exception as exc:  # a locked database: the next look comes in a minute
            icon.setToolTip(f"Sakura: {exc}"[:200])
            return
        icon.setIcon(picture(now["state"]))
        icon.setToolTip("\n".join(["Sakura", *now["needs"], *now["lines"]]))
        menu.clear()
        for each in (*now["needs"], *now["lines"]):
            add(each)
        menu.addSeparator()
        add("Note something…", capture)
        add("Ask Sakura…", lambda: QProcess.startDetached(launcher()[0], [*launcher()[1:], "hotkey"]))
        if not missing():
            add("Talk to Sakura…", lambda: QProcess.startDetached(launcher()[0], [*launcher()[1:], "talk", "--once"]))
            add("Stop listening for my name" if now["listens"] else f"Listen for “Hey {app.config.voice_name.capitalize()}”", lambda: listen(not now["listens"]))
        if now["quiet_until"]:
            add(f"Quiet until {datetime.fromisoformat(now['quiet_until']).astimezone():%H:%M}. End it", lambda: quiet(None))
        else:
            add("Quiet for an hour", lambda: quiet(60))
            add("Quiet for four hours", lambda: quiet(240))
        menu.addSeparator()
        add("Close until the next login", qt.quit)

    show()
    icon.setContextMenu(menu)
    icon.activated.connect(lambda why: capture() if why == QSystemTrayIcon.ActivationReason.Trigger else None)
    icon.show()
    clock = QTimer()
    clock.timeout.connect(show)
    clock.start(60_000)
    return int(qt.exec())
