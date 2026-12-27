"""Accès RX optionnel à l'ABI C SoapySDR 0.8 de PothosSDR x64.

La DLL n'est chargée qu'à la demande. Les allocations renvoyées par la DLL
sont libérées par la bibliothèque elle-même, y compris les listes vides.
"""
import ctypes as c
from functools import lru_cache
import os
from pathlib import Path
from types import SimpleNamespace
import weakref
import numpy as np

SOAPY_SDR_RX, SOAPY_SDR_CF32 = 1, "CF32"
SOAPY_SDR_TIMEOUT, SOAPY_SDR_OVERFLOW = -1, -4
SOAPY_SDR_HAS_TIME, SOAPY_SDR_END_ABRUPT = 4, 8
P, I, N, D, B, S, T = c.c_void_p, c.c_int, c.c_size_t, c.c_double, c.c_bool, c.c_char_p, c.c_longlong
strings = c.POINTER(S)
rx = (I,N)


class Kwargs(c.Structure):
    _fields_ = [("size",N),("keys",strings),("values",strings)]


class Range(c.Structure):
    _fields_ = [("low",D),("high",D),("delta",D)]

    def minimum(self):
        return self.low

    def maximum(self):
        return self.high

    def step(self):
        return self.delta


class Info(c.Structure):
    _fields_ = [(k,S) for k in ("key","value","name","description","units")] + [
        ("type",I),("range",Range),("count",N),("options",strings),("names",strings)]

    def copy(self):
        # Les chaînes, le tableau et range appartiennent à ArgInfoList_clear.
        values = {key:_text(getattr(self,key)) for key in
                  ("key","value","name","description","units")}
        return SimpleNamespace(**values, type=self.type,
            range=Range(self.range.low,self.range.high,self.range.delta),
            options=[_text(s) for s in self.options[:self.count]] if self.options else [],
            optionNames=[_text(s) for s in self.names[:self.count]] if self.names else [])


def _text(raw):
    return (raw or b"").decode("utf-8",errors="replace")


@lru_cache(maxsize=1)
def library():
    dll = Path(os.environ.get("ProgramFiles",r"C:\Program Files"))/"PothosSDR/bin/SoapySDR.dll"
    if os.name!="nt" or not dll.is_file() or c.sizeof(P)!=8:
        raise RuntimeError("Liaison Python et bibliothèque PothosSDR x64 indisponibles")
    # Sur Windows, ctypes charge les dépendances d'une DLL par chemin absolu
    # avec LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR. Publier tout PothosSDR/bin dans
    # le processus ferait aussi choisir son Qt5Network.dll à la place de PyQt5.
    lib = c.CDLL(str(dll.resolve()))
    def declare(name, result, *args):
        func = getattr(lib,"SoapySDR"+name)
        func.argtypes, func.restype = args,result
    for key in ("ABI","Lib"):
        declare("_get"+key+"Version",S)
    if lib.SoapySDR_getABIVersion()!=b"0.8":
        raise RuntimeError("ABI SoapySDR 0.8 requise")
    declare("_free",None,P)
    declare("Strings_clear",None,c.POINTER(strings),N)
    declare("KwargsList_clear",None,c.POINTER(Kwargs),N)
    declare("ArgInfoList_clear",None,c.POINTER(Info),N)
    def dev(name,result,*args):
        declare("Device_"+name,result,*args)
    dev("lastStatus",I)
    dev("lastError",S)
    dev("makeStrArgs",P,S)
    dev("unmake",I,P)
    dev("enumerateStrArgs",c.POINTER(Kwargs),S,c.POINTER(N))
    dev("getNumChannels",N,P,I)
    for key,kind,args in (("FrequencyRange",Range,rx),("SampleRates",D,rx),
                          ("SampleRateRange",Range,rx),("BandwidthRange",Range,rx),
                          ("ChannelSettingInfo",Info,rx),
                          ("Bandwidths",D,rx),("Gains",S,rx),("Antennas",S,rx),
                          ("ClockSources",S,()),("SettingInfo",Info,())):
        dev(("get" if kind in (Range,Info) else "list")+key,c.POINTER(kind),P,*args,c.POINTER(N))
    for key,kind,args in (("SampleRate",D,rx),("Bandwidth",D,rx),("Frequency",D,rx),
                          ("Gain",D,rx),("GainElement",D,rx+(S,)),("GainMode",B,rx),
                          ("FrequencyCorrection",D,rx),
                          ("Antenna",S,rx),("ClockSource",S,())):
        dev("get"+key,P if kind==S else kind,P,*args)
        dev("set"+key,I,P,*args,kind,*((P,) if key=="Frequency" else ()))
    dev("hasGainMode",B,P,*rx)
    dev("hasFrequencyCorrection",B,P,*rx)
    dev("getGainRange",Range,P,*rx)
    dev("getGainElementRange",Range,P,*rx,S)
    dev("readSetting",P,P,S)
    dev("writeSetting",I,P,S,S)
    dev("readChannelSetting",P,P,*rx,S)
    dev("writeChannelSetting",I,P,*rx,S,S)
    dev("setupStream",P,P,I,S,c.POINTER(N),N,P)
    dev("activateStream",I,P,P,I,T,N)
    dev("deactivateStream",I,P,P,I,T)
    dev("closeStream",I,P,P)
    dev("readStream",I,P,P,c.POINTER(P),N,c.POINTER(I),c.POINTER(T),c.c_long)
    return lib


def _check(lib, failed=False):
    if failed or lib.SoapySDRDevice_lastStatus():
        raise RuntimeError(_text(lib.SoapySDRDevice_lastError()) or "Opération SoapySDR refusée")


class Device:
    @staticmethod
    def enumerate():
        lib, length = library(), N()
        entries = lib.SoapySDRDevice_enumerateStrArgs(b"",c.byref(length))
        try:
            _check(lib)
            return [{_text(e.keys[j]):_text(e.values[j]) for j in range(e.size)}
                    for e in entries[:length.value]] if entries else []
        finally:
            if entries:
                lib.SoapySDRKwargsList_clear(entries,length)

    def __init__(self, device):
        if not isinstance(device,str):
            raise ValueError("Sélecteur SoapySDR texte requis")
        self.lib = library()
        self.radio = self.lib.SoapySDRDevice_makeStrArgs(device.encode())
        _check(self.lib,not self.radio)
        self.release = weakref.finalize(self,self.lib.SoapySDRDevice_unmake,self.radio)

    def close(self):
        self.release()

    def _call(self, name, *args):
        if not self.release.alive:
            raise RuntimeError("Récepteur déjà libéré")
        method = getattr(self.lib, "SoapySDRDevice_"+name)
        return method(self.radio,*(x.encode() if isinstance(x,str) else x for x in args))

    def _invoke(self, name, *args):
        value = self._call(name,*args)
        _check(self.lib, name.startswith(("set","write")) and name!="setupStream" and value!=0)
        return value

    def _list(self,name,*args):
        size = N()
        entries = self._call(name,*args,c.byref(size))
        if not entries:
            _check(self.lib)
            return []
        try:
            _check(self.lib)
            if isinstance(entries,strings):
                return [_text(s) for s in entries[:size.value]]
            if name.endswith("SettingInfo"):
                return [s.copy() for s in entries[:size.value]]
            if name.endswith("Range"):
                return [Range(s.low,s.high,s.delta) for s in entries[:size.value]]
            return entries[:size.value]
        finally:
            if isinstance(entries,strings):
                self.lib.SoapySDRStrings_clear(c.byref(entries),size)
            elif name.endswith("SettingInfo"):
                self.lib.SoapySDRArgInfoList_clear(entries,size)
            else:
                self.lib.SoapySDR_free(entries)

    def _string(self,name,*args):
        ptr = self._call(name,*args)
        try:
            _check(self.lib)
            return _text(c.string_at(ptr)) if ptr else ""
        finally:
            if ptr:
                self.lib.SoapySDR_free(ptr)

    def __getattr__(self,name):
        if name in ("listAntennas","listGains","listSampleRates","listBandwidths",
                    "getFrequencyRange","listClockSources","getSampleRateRange","getBandwidthRange"):
            return lambda *args:self._list(name,*args)
        if name in ("getAntenna","getClockSource"):
            return lambda *args:self._string(name,*args)
        if name in ("getNumChannels","setAntenna","setClockSource","getSampleRate","setSampleRate",
                    "getBandwidth","setBandwidth","getFrequency","getGainMode","setGainMode",
                    "hasGainMode","hasFrequencyCorrection","getFrequencyCorrection",
                    "setFrequencyCorrection","closeStream"):
            return lambda *args:self._invoke(name,*args)
        raise AttributeError(name)

    def getSettingInfo(self,*path):
        return self._list("getChannelSettingInfo" if path else "getSettingInfo",*path)

    def readSetting(self,*args):
        return self._string("readChannelSetting" if len(args)==3 else "readSetting",*args)

    def writeSetting(self,*args):
        return self._invoke("writeChannelSetting" if len(args)==4 else "writeSetting",*args)

    def getGainRange(self,direction,channel,*key):
        return self._invoke("getGainElementRange" if key else "getGainRange",direction,channel,*key)

    def getGain(self, direction, channel, *key):
        return self._invoke("getGainElement" if key else "getGain",direction,channel,*key)

    def setGain(self, direction, channel, *values):
        return self._invoke("setGainElement" if len(values)==2 else "setGain",direction,channel,*values)

    def setFrequency(self, direction, channel, hz):
        return self._invoke("setFrequency",direction,channel,hz,None)

    def setupStream(self,direction,fmt,channels):
        if direction!=1 or fmt!="CF32" or len(channels)!=1:
            raise ValueError("Un seul canal RX CF32 accepté")
        stream=self._invoke("setupStream",direction,fmt,c.byref(N(channels[0])),1,None)
        if not stream:
            raise RuntimeError("Ouverture RX impossible")
        return stream

    def activateStream(self,stream):
        return self._invoke("activateStream",stream,0,0,0)

    def deactivateStream(self,stream):
        return self._invoke("deactivateStream",stream,0,0)

    def readStream(self,stream,buffers,count,timeoutUs):
        buf,=buffers
        if not (buf.dtype==np.complex64 and buf.flags.c_contiguous and buf.flags.writeable
                and 0<count<=buf.size):
            raise ValueError("Tampon CF32 incorrect")
        flags, stamp = I(),T()
        size = self._invoke("readStream",stream,(P*1)(buf.ctypes.data),count,
                            c.byref(flags),c.byref(stamp),timeoutUs)
        return SimpleNamespace(ret=size,flags=flags.value,timeNs=stamp.value)
