"""Restore detachable receiver views after an output disappears."""
from PyQt5 import QtCore as C, QtWidgets as W


def _desktop():
    return [s.availableGeometry() for s in W.QApplication.screens()]


class DockRecovery(C.QObject):
    """The same check runs after restoreState and after Qt has removed a screen."""

    def __init__(self, window, docks, redock, desktop=_desktop):
        super().__init__(window)
        self.window, self.docks, self.redock = window, docks, redock
        self.desktop = desktop
        self.previous = self.topology()
        self.pending = C.QTimer(self, singleShot=True)
        self.pending.timeout.connect(self._recover)
        app = W.QApplication.instance()
        app.screenAdded.connect(self._added)
        app.screenRemoved.connect(self._removed)

    def topology(self):
        return [list(rect.getRect()) for rect in self.desktop()]

    def _added(self, screen):
        self.previous = self.topology()

    def _removed(self, screen):
        # Wait for the platform to finish reparenting native windows.
        self.pending.start(0)

    def _recover(self):
        self.restore(self.previous)

    def restore(self, saved=None):
        screens = self.desktop()
        if not screens:
            return False
        self.previous = [list(rect.getRect()) for rect in screens]
        lost = isinstance(saved, (list, tuple)) and len(saved) > len(screens)

        def reachable(widget):
            frame = widget.frameGeometry()
            handle = C.QPoint(frame.center().x(), frame.top() + 16)
            return any(screen.contains(handle) and screen.contains(frame.center())
                       for screen in screens)

        # A floating panel may already have been moved on top of the other
        # panel by Windows. The saved screen count detects this case too.
        main = self.window
        if not (lost or not reachable(main)
                or any(d.isFloating() and not reachable(d) for d in self.docks)):
            return False
        target = max(screens, key=lambda screen: _overlap(main.frameGeometry(), screen))
        combined = sum(d.minimumSizeHint().width() for d in self.docks) + 60
        stack = target.width() < max(940, combined) and target.height() >= 700
        self.redock(stack)
        if not (main.isMaximized() or main.isFullScreen()):
            room = target.adjusted(8, 32, -8, -8)
            main.resize(main.size().boundedTo(room.size()))
            main.move(room.center() - main.rect().center())
        return True


def _overlap(frame, screen):
    rect = frame.intersected(screen)
    return rect.width() * rect.height()
