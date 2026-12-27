"""Générateur IQ réglable. Aucune dépendance au récepteur ou à son pilote."""
from dataclasses import replace
from queue import Queue, Empty

import numpy as np
from .aim import tuning
from .dsp import Config, Law
from .model import RF, Frame
from .timeline import simulation

NARROW=20_000
WIDE=2_000_000
WIDE_CONFIG=Config(Law(122055.02),31)


def suitable(cfg,fs):
    """Le profil automatique doit rester valable pendant le préchargement."""
    if cfg.law.source=="Antrack/continuous" or cfg.factor<1 or cfg.factor>10000:
        return False
    if not cfg.law.valid(0) or not cfg.law.valid(24 if fs==NARROW else .3):
        return False
    probe=Frame(np.zeros(1,dtype="complex64"),0,fs,100e6)
    return tuning(probe,RF(probe.center),cfg)["margin_hz"]>=0


def initial(cfg,preferred=None):
    if preferred==WIDE and suitable(cfg,WIDE):
        return cfg,WIDE
    if suitable(cfg,NARROW):
        return cfg,NARROW
    if not cfg.law.table and suitable(cfg,WIDE):
        return cfg,WIDE
    return Config(),NARROW


class Simulator:
    """Centre et translation du signal changent sur la même frontière IQ."""
    def __init__(self,rf,fs,carrier):
        self.fs=fs
        self.center=rf.center
        self.carrier=carrier
        self.command=Queue(1)

    def request(self,center,sigma,keep,*,auto_center=False):
        if not 0<=center<1.e12:
            raise ValueError("FI simulée hors plage")
        self.command.put_nowait((center,sigma,keep,auto_center))

    def __iter__(self):
        # Le bruit reste déterministe. Aucun repliement d’une porteuse sortie de A.
        fs=self.fs
        shift=0.
        for f in simulation(fs=fs,block=2000 if fs==NARROW else 40000,center=self.center,amplitude=0.):
            meta=f.meta
            try:
                center,sigma,keep,auto_center=self.command.get_nowait()
            except Empty:
                pass
            else:
                before=self.center
                if keep:
                    shift+=sigma*(before-center)
                self.center=center
                transition=dict(old=dict(center=before),effective=dict(center=center),keep_sky=keep,
                                auto_center=auto_center)
                meta=dict(meta,simulation_transition=transition)
            hz=self.carrier.q+shift
            slope=self.carrier.slope
            t=(f.first+np.arange(f.count))/fs
            z=.16*np.exp(2j*np.pi*t*(hz+slope*t/2))
            z[abs(hz+slope*t)>=fs/2]=0
            yield replace(f,iq=(f.iq+z).astype(np.complex64),center=self.center,meta=meta)
