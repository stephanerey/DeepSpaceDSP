from time import monotonic, sleep

import pytest
from PyQt5 import QtWidgets as W

from deepspace.atelier import Workshop, guide
from deepspace.gui import Observatory
from tools.voyager import prepare


def test_replay_workshop_actions_and_profiles(tmp_path,monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    app=W.QApplication.instance() or W.QApplication([])
    path=prepare(tmp_path/"sessions/Voyager-exercice",15)
    window=Observatory(tmp_path,atelier=True)
    window.resize(1360,820)
    window.show()

    def finish():
        limit=monotonic()+8
        while not window.pipe.done.is_set() and monotonic()<limit:
            app.processEvents()
            sleep(.01)
        assert window.pipe.done.is_set() and window.pipe.error is None
        window.tick()
        panel.update()
        window.scope["B"].flush()
        app.processEvents()

    try:
        panel=Workshop(window,path)
        finish()
        assert "Simulation" in panel.title.text()
        assert window.cum.isChecked() and "Table" in panel.value.text()
        assert window.scope["B"].spectrum.viewRange()[0] == pytest.approx([-25,25])
        assert panel.bar.widgetForAction(panel.fixed).isVisible()
        panel.fixed.trigger()
        finish()
        assert not window.cfg.law.table and window.cfg.law.q==pytest.approx(367.532,abs=.002)
        assert "Fixe" in panel.value.text()
        panel.follow.trigger()
        finish()
        assert window.cfg.law.table
        guide(window)
        app.processEvents()
        assert "Voyager" in window.findChild(W.QTextBrowser).toPlainText()
        window.demo()
        panel.update()
        assert panel.bar.isHidden()
    finally:
        window.close()
        app.processEvents()
    assert not (tmp_path/".local/processing.json").exists()
    assert not (tmp_path/".local/atelier/processing.json").exists()
