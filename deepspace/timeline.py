"""Chronologie avant distribution, avec bornes de temps, de mémoire et de paquets."""
from collections import Counter, deque
from dataclasses import replace
from heapq import heappop, heappush
from time import monotonic
import numpy as np
from .model import Frame


class Timeline:
    def __init__(self, timeout=.1, limit=256, budget=16<<20):
        self.timeout,self.limit,self.budget = timeout,limit,budget
        self.pending,self.recent = [], deque()
        self.pending_bytes = self.recent_bytes = 0
        self.expected = self.key = None
        self.stats = Counter()
        self.events = deque(maxlen=4096)
        self.serial = self.generation = 0

    def event(self, kind, a, b=None):
        self.events.append((kind,a,b))
        self.stats[kind] += 1

    def accept(self, f, now=None):
        now = monotonic() if now is None else now
        out = self.flush(now)
        key = (f.identity,f.fs,f.center,f.meta.get("rf_revision"),f.gain)
        if self.key != key or f.meta.get("discontinuity"):
            out.extend(self.flush(force=True))
            if self.key is not None:
                kind = 'epoch' if key[0]!=self.key[0] else (
                    'calibration' if key[-1]!=self.key[-1] else
                    'retune' if key[1:4]!=self.key[1:4] else 'unknown_loss')
                self.event(kind,f.first)
                self.generation += 1
            self.key,self.expected = key,f.first
            self.recent.clear()
            self.recent_bytes = 0
        if self.generation:
            f = replace(f, segment=f"{f.segment}-{self.generation}")
        if f.first>self.expected:
            self.event('reordered',f.first)
        self.serial += 1
        self.pending_bytes += f.iq.nbytes
        heappush(self.pending,(f.first,self.serial,now,f))
        return out+self.flush(now)

    def flush(self, now=None, force=False):
        now = monotonic() if now is None else now
        out = []
        while self.pending:
            if self.pending[0][0]>self.expected:
                if (not force and len(self.pending)<self.limit and self.pending_bytes<self.budget
                        and now-min(p[2] for p in self.pending)<self.timeout):
                    break
                self.event('gap',self.expected,self.pending[0][0])
                self.stats['missing'] += self.pending[0][0]-self.expected
                self.expected = self.pending[0][0]
            _,_,_,f = heappop(self.pending)
            self.pending_bytes -= f.iq.nbytes
            if f.first < self.expected:
                covered,conflict = 0,False
                for other in reversed(self.recent):
                    if other.end<=f.first:
                        break
                    a,b = max(f.first,other.first),min(f.end,other.end)
                    if a<b:
                        covered += b-a
                        if not np.array_equal(f.iq[a-f.first:b-f.first],other.iq[a-other.first:b-other.first]):
                            conflict=True
                if conflict:
                    self.event("conflict",f.first,f.end)
                    continue
                if not covered or covered != min(f.end,self.expected)-f.first:
                    self.event("late",f.first,f.end)
                    continue
                self.stats["duplicate_samples"] += covered
                if f.end<=self.expected:
                    self.event("duplicate",f.first,f.end)
                    continue
                f = f.slice(self.expected,f.end)
            self.recent.append(f)
            self.recent_bytes += f.iq.nbytes
            while self.recent_bytes>self.budget or len(self.recent)>self.limit:
                self.recent_bytes -= self.recent.popleft().iq.nbytes
            out.append(f)
            self.expected = f.end
            self.stats["accepted"] += f.count
        return out


def simulation(fs=20000, seconds=None, block=2000, seed=20261226, tone=3120., slope=2.,
               amplitude=.16, gaps=(), jump=None, spur=None, center=100e6, session="demo"):
    rng = np.random.default_rng(seed)
    first = 0
    while seconds is None or first<round(fs*seconds):
        n = block if seconds is None else min(block,round(fs*seconds)-first)
        idx = first+np.arange(n)
        t = idx/fs
        noise = rng.normal(size=(n,2))
        phase = tone*t+slope*t*t/2
        if jump:
            phase += np.maximum(t-jump[0],0)*jump[1]
        z = (noise[:,0]+1j*noise[:,1])*.18+amplitude*np.exp(2j*np.pi*phase)
        if spur:
            z += spur[1]*np.exp(2j*np.pi*spur[0]*t)
        valid = np.ones(n,bool)
        for a,b in gaps:
            valid &= (idx<a)|(idx>=b)
        bounds = np.flatnonzero(np.diff(np.r_[False,valid,False]))
        for a,b in bounds.reshape(-1,2):
            yield Frame(z[a:b].astype('complex64'),first+int(a),fs,center,session=session,
                        meta={'seed':seed,'adapter_version':'sim/1','format':'CF32'})
        first += n
