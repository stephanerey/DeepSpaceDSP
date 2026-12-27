"""Ordre de chargement Windows. Aucun appel de découverte ou de périphérique."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from deepspace import soapy_native


ROOT = Path(__file__).resolve().parents[2]
DLL = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))/"PothosSDR/bin/SoapySDR.dll"


def test_binding_uses_absolute_path_without_registering_driver_directory(tmp_path, monkeypatch):
    """Le pont C reste autonome et ne modifie aucun chemin global, même sans Qt."""
    dll = tmp_path/"PothosSDR/bin/SoapySDR.dll"
    dll.parent.mkdir(parents=True)
    dll.touch()
    fake = Mock()
    fake.SoapySDR_getABIVersion.return_value = b"0.8"
    loader = Mock(return_value=fake)
    register = Mock(side_effect=AssertionError("Publication de PothosSDR/bin"))
    monkeypatch.setattr(soapy_native, "os", SimpleNamespace(
        name="nt", environ={"ProgramFiles":str(tmp_path)}, add_dll_directory=register))
    monkeypatch.setattr(soapy_native.c, "CDLL", loader)
    assert soapy_native.library.__wrapped__() is fake
    loader.assert_called_once_with(str(dll.resolve()))
    register.assert_not_called()


# Un processus par ordre. Les autres tests Qt auraient déjà chargé Network
# et le cache du chargeur Windows masquerait la régression.
PROBE = r"""
import ctypes as c
import json
from pathlib import Path
import sys
sys.path.insert(0,sys.argv[1])
order = sys.argv[2]
from deepspace import soapy_native

registered = []
def audit(event,args):
    if event=="os.add_dll_directory":
        registered.append(str(args[0]))
sys.addaudithook(audit)
if order=="native_first":
    native = soapy_native.library()
from PyQt5 import QtCore, QtWidgets
if order=="network_first":
    from PyQt5 import QtNetwork
if order!="native_first":
    native = soapy_native.library()

from deepspace.sources_ui import SourceDialog
from PyQt5 import QtNetwork
app = QtWidgets.QApplication([])
dialog = SourceDialog(None,{})
assert dialog.listener.state()==QtNetwork.QAbstractSocket.UnconnectedState
dialog.reject()
app.processEvents()

win = c.WinDLL("kernel32",use_last_error=True)
win.GetModuleHandleW.argtypes = [c.c_wchar_p]
win.GetModuleHandleW.restype = c.c_void_p
win.GetModuleFileNameW.argtypes = [c.c_void_p,c.c_wchar_p,c.c_ulong]
win.GetModuleFileNameW.restype = c.c_ulong
def path(name):
    h = win.GetModuleHandleW(name+".dll")
    text = c.create_unicode_buffer(32768)
    assert h and 0<win.GetModuleFileNameW(h,text,len(text))<len(text)
    return str(Path(text.value).resolve())
print(json.dumps(dict(abi=native.SoapySDR_getABIVersion().decode(),
    version=native.SoapySDR_getLibVersion().decode(),qt=QtCore.qVersion(),registered=registered,
    modules={name:path(name) for name in ("Qt5Core","Qt5Gui","Qt5Widgets","Qt5Network","SoapySDR")})))
"""


@pytest.mark.skipif(sys.platform!="win32" or ctypes.sizeof(ctypes.c_void_p)!=8 or not DLL.is_file(),
                    reason="PothosSDR Windows x64 absent")
@pytest.mark.parametrize("order",["core_first","network_first","native_first"])
def test_pothos_and_qt_network_in_fresh_process(tmp_path,order):
    env = dict(os.environ,QT_QPA_PLATFORM="offscreen",QT_QPA_FONTDIR="C:/Windows/Fonts")
    proc = subprocess.run([sys.executable,"-I","-B","-c",PROBE,str(ROOT),order],
                          cwd=tmp_path, env=env, capture_output=True, timeout=30)
    assert proc.returncode==0, proc.stderr.decode(errors="replace")
    state = json.loads(proc.stdout.splitlines()[-1])
    paths = {name:Path(v) for name,v in state["modules"].items()}
    assert state["abi"]=="0.8" and paths["SoapySDR"]==DLL.resolve()
    assert DLL.parent.resolve() not in {Path(p).resolve() for p in state["registered"]}
    qt = {p.parent for key,p in paths.items() if key.startswith("Qt5")}
    assert qt=={paths["Qt5Core"].parent} and DLL.parent.resolve() not in qt
