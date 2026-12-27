"""Profil d'injection du chapitre 10, indépendant de la simulation accélérée."""
import numpy as np
from .model import Frame


def narrow(seed=20261226):
    rng=np.random.Generator(np.random.PCG64(seed))
    size=160000
    amplitude=np.sqrt(10**(-8/10)/4000)
    for i in range(0,14400000,size):
        t=(i+np.arange(size))/2000
        z=(rng.standard_normal(size)+1j*rng.standard_normal(size))/np.sqrt(2)
        x=z+amplitude*np.exp(2j*np.pi*(120*t+.01*t*t))
        yield Frame(x.astype('complex64'),i,2000,meta={'seed':seed}),z.astype('complex64')
