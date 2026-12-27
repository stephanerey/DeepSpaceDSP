"""Contrôle du pont C sans énumération, ouverture ni réglage d’un SDR."""
import ctypes as c
from types import SimpleNamespace
import numpy as np
import pytest
from deepspace import soapy_native as api


def test_driver_buffer(monkeypatch):
    freed=[]
    def read(device, stream, buffers, count, flags, time, timeout):
        assert (device,stream,count,timeout)==(1,2,256,100000)
        c.cast(flags,c.POINTER(api.I))[0]=api.SOAPY_SDR_HAS_TIME
        c.cast(time,c.POINTER(api.T))[0]=2**56+7
        floats=c.cast(buffers[0],c.POINTER(c.c_float))
        floats[0],floats[1]=.5,-.25
        return 1
    fake=SimpleNamespace(SoapySDRDevice_makeStrArgs=lambda s:1,SoapySDRDevice_unmake=freed.append,
                         SoapySDRDevice_lastStatus=lambda:0,SoapySDRDevice_readStream=read)
    monkeypatch.setattr(api,"library",lambda:fake)
    radio=api.Device("driver=test")
    buf=np.zeros(256,np.complex64)
    state=radio.readStream(2,[buf],256,100000)
    assert buf[0]==.5-.25j and state.timeNs==2**56+7 and state.ret==1
    with pytest.raises(ValueError):
        radio.readStream(2,[buf],257,100000)
    with pytest.raises(ValueError):
        radio.setupStream(0,"CF32",[0])
    radio.release()
    assert freed==[1]


def test_driver_readback(monkeypatch):
    settings=[]
    names=(api.S*2)(b"ANT1",b"ANT2")
    def list_antennas(dev,direction,channel,length):
        c.cast(length,c.POINTER(api.N))[0]=2
        return c.cast(names,api.strings)
    fake=SimpleNamespace(SoapySDRDevice_makeStrArgs=lambda s:1,SoapySDRDevice_unmake=lambda dev:None,
        SoapySDRDevice_lastStatus=lambda:0, SoapySDRDevice_lastError=lambda:b"refused",
        SoapySDRDevice_listAntennas=list_antennas,SoapySDRStrings_clear=lambda ptr,n:None,
        SoapySDRDevice_setFrequency=lambda *args:settings.append(args) or 0,
        SoapySDRDevice_getFrequency=lambda *args:144300000., SoapySDRDevice_setGain=lambda *args:-1)
    monkeypatch.setattr(api,"library",lambda:fake)
    radio=api.Device("driver=test")
    assert radio.listAntennas(1,0)==["ANT1","ANT2"]
    radio.setFrequency(1,0,144300001.)
    assert settings==[(1,1,0,144300001.,None)] and radio.getFrequency(1,0)==144300000.
    with pytest.raises(RuntimeError,match="refused"):
        radio.setGain(1,0,10)
