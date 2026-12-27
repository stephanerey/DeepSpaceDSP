"""Distribution indépendante du rendu. Le fil d'écriture est le seul propriétaire des fichiers."""
from collections import deque, Counter
from dataclasses import asdict,replace
from queue import Queue,Full
from threading import Event, Lock, Thread
from time import monotonic
import numpy as np
from .dsp import Config,Engine
from .timeline import Timeline
from .model import Frame
from .tracking import CONTINUOUS, TrackingEngine


class Pipeline:
    def __init__(self, cfg=Config(), capacity=32, rf=None):
        # Paire CF64 au maximum. Files IQ bornées à 32 + 64 Mio par défaut.
        if not 1<=capacity<=48:
            raise ValueError("Budget de file dépassé")
        self.cfg = cfg
        self.rf = rf
        self.current_law = None if cfg.law.source == CONTINUOUS else cfg.law
        self.waiting_bytes = 0
        self.stop, self.pause, self.suspend = Event(),Event(),Event()
        self.timeline = Timeline()
        self.counts = Counter()
        self.work,self.disk = Queue(capacity),Queue(2*capacity)
        self.lock,self.commands = Lock(),Lock()
        self.history,self.render,self.log = deque(),deque(),deque(maxlen=2000)
        self.history_bytes = self.render_bytes = 0
        self.recording,self.path,self.error = None,None,None
        self.writer_state,self.state = "Inactif","Prête"
        self.last = self.cumulative = self.latest = None
        self.quality = {}
        self.speed,self.rate,self.lag,self.useful = 1.,0.,0.,0.
        self.reason = None
        self.done = Event()
        self.started = monotonic()
        self.threads = []

    def report(self, message):
        self.log.append((self.last.first if self.last else None,str(message)))

    def start(self, source, realtime=False, preload=0., live=False):
        self.live = live
        self.started = monotonic()
        self.state = "En flux"
        for target,args in [(self._write,()),(self._process,()),(self._read,(source,realtime,preload))]:
            thread=Thread(target=target,args=args,daemon=True,name=target.__name__)
            self.threads.append(thread)
            thread.start()
        return self

    def _enqueue(self,q,item,kind):
        if q.qsize()>=q.maxsize*.75:
            self.counts[kind+'_alarm']+=1
        if not self.live:
            q.put(item)
            return True
        try:
            q.put_nowait(item)
            return True
        except Full:
            self.counts[kind+'_full']+=1
            return False

    def _read(self,source,realtime,preload):
        try:
            due=monotonic()
            elapsed=0.
            for f in source:
                if self.stop.is_set():
                    break
                while self.pause.is_set() and not self.stop.wait(.04):
                    due=monotonic()
                if self.stop.is_set():
                    break
                if realtime and elapsed>=preload:
                    self.stop.wait(max(0,due-monotonic()))
                    due=max(due,monotonic()-.2)+f.count/f.fs/self.speed
                else:
                    due=monotonic()
                elapsed+=f.count/f.fs
                for a in range(f.first,f.end,65536):
                    part=f.slice(a,min(f.end,a+65536))
                    if a!=f.first and part.meta.get("discontinuity"):
                        part=replace(part,meta={**part.meta,"discontinuity":False})
                    for item in self.timeline.accept(part):
                        self._dispatch(item)
                self._events()
            for item in self.timeline.flush(force=True):
                self._dispatch(item)
            self._events()
        except Exception as exc:
            self.error=str(exc)
            self.report(exc)
        finally:
            self.state="Dégradée" if self.error else "Terminée"
            self.work.put(None)

    def _events(self):
        while self.timeline.events:
            kind,a,b=self.timeline.events.popleft()
            self.annotate(a,kind,end=None if b is None else str(b))

    def annotate(self,a,kind,**kw):
        self.report(f"{a} · {kind} {kw}")
        with self.commands:
            if self.recording:
                self.disk.put(('event',(a,kind,kw)))

    def _dispatch(self,f):
        self.last=f
        with self.lock:
            self.history.append(f)
            self.history_bytes+=f.iq.nbytes
            while self.history_bytes>48<<20 or len(self.history)>12000:
                self.history_bytes-=self.history.popleft().iq.nbytes
        with self.commands:
            rec=self.recording
            if rec and 'A' in rec[1]:
                if not self._enqueue(self.disk,('data',(f,'A',1)),'disk'):
                    self._loss('A',f)
        if self.suspend.is_set() or not self._enqueue(self.work,(monotonic(),f,self.cfg,rec,self.rf),'dsp'):
            self._loss('DSP',f)

    def _loss(self,kind,f):
        self.counts[kind+'_lost']+=f.count
        self.report(f"{kind} non traité [{f.first}, {f.end}[")
        if kind!='DSP':
            self.error=f"Capture incomplète à {f.first}"

    def _process(self):
        from .products import Sidecar
        extra=Sidecar(self)
        engine=None
        status=None
        while (item:=self.work.get()) is not None:
            arrived,f,cfg,rec,rf=item
            try:
                tracking=cfg.law.source==CONTINUOUS
                if engine is None or engine.cfg!=cfg or tracking and engine.rf!=rf:
                    engine=TrackingEngine(cfg,rf) if tracking else Engine(cfg)
                    status=None
                    self.latest=None
                a,b,z=engine.process(f)
                self.current_law=engine.current_law if tracking else cfg.law
                self.waiting_bytes=engine.pending_bytes if tracking else 0
                extra.feed(f,cfg,rec,a,b,z)
                if tracking:
                    if not engine.count:
                        self.latest=None
                    key=(rec,engine.revision,engine.reason)
                    if key!=status:
                        state=f.meta.get('quality',{}).get('pointing') or {}
                        self.annotate(f.first,"tracking_status",segment_id=f.segment,
                            generation=state.get("generation"),target=state.get("target"),
                            revision=engine.revision,reason=engine.reason,
                            state="suspended" if engine.reason else "tracking",
                            valid_until_s=self.current_law.valid_until if self.current_law else None)
                        status=key
                self.lag=monotonic()-arrived
                self.reason=engine.reason
                self.quality=engine.quality
                self.useful=(0 if not engine.count else (cfg.b.n+(engine.count-1)*
                            (cfg.b.n-cfg.b.overlap))*cfg.factor/f.fs)
                self.cumulative=engine.total/engine.count if engine.count else None
                if b:
                    self.latest=b[-1]
                if z is not None and rec and 'B' in rec[1]:
                    with self.commands:
                        if self.recording is rec:
                            cut=max(0,(rec[2]-z.first+cfg.factor-1)//cfg.factor)
                            if cut<z.count:
                                z=replace(z,iq=z.iq[cut:],first=z.first+cut*cfg.factor)
                                for i in range(0,z.count,65536):
                                    part=replace(z,iq=z.iq[i:i+65536],first=z.first+i*cfg.factor)
                                    if not self._enqueue(self.disk,('data',(part,'B',cfg.factor)),'disk'):
                                        self._loss('B',part)
                with self.lock:
                    for side,rows in [('A',a),('B',b)]:
                        for row in rows:
                            self.render.append((side,row,cfg))
                            self.render_bytes+=row.psd.nbytes
                    while len(self.render)>768 or self.render_bytes>32<<20:
                        self.render_bytes-=self.render.popleft()[1].psd.nbytes
                        self.counts['coalesced']+=1
            except Exception as exc:
                self.reason=self.error=str(exc)
                self.report(exc)
                engine=None
        self.end_record()
        self.disk.put(None)

    def drain(self):
        with self.lock:
            entries=self.render
            self.render=deque()
            self.render_bytes=0
        return entries

    def extract(self,start,stop,segment=None):
        with self.lock:
            frames=list(self.history)
        chunks=[]
        current=start
        for f in frames:
            if (segment is None or f.segment==segment) and f.first<=current<f.end:
                end=min(f.end,stop)
                chunks.append(f.slice(current,end).iq)
                current=end
                if current==stop:
                    return np.concatenate(chunks)
        raise ValueError("IQ hors historique ou lacune dans la sélection")

    def record(self,path,products="AB",context=None,rotate=1<<30):
        if self.done.is_set() or not products or self.recording:
            raise ValueError("Capture indisponible")
        from .storage import Writer
        writer=Writer(path,{"processing":asdict(self.cfg),**(context or {})},rotate_bytes=rotate)
        with self.commands:
            self.disk.put(('open',writer))
            self.recording=(path,products,self.last.end if self.last else 0)
            self.writer_state="Armé"
            self.path=path

    def end_record(self):
        with self.commands:
            if self.recording:
                self.recording=None
                self.writer_state="Finalisation"
                self.disk.put(('close',None))

    def _write(self):
        writer=None
        while (item:=self.disk.get()) is not None:
            cmd,arg=item
            try:
                if cmd=='open':
                    writer=arg
                elif cmd=='close':
                    if writer:
                        writer.close()
                        self.writer_state="Clos"
                    writer=None
                elif writer and cmd=='event':
                    writer.event(arg[0],arg[1],**arg[2])
                elif writer and cmd=='spectra':
                    from .products import save_spectra
                    save_spectra(writer,*arg)
                    self.counts['bytes']+=sum(row.psd.size*8 for row in arg[2])
                elif writer:
                    writer.write(arg[0],product=arg[1],stride=arg[2])
                    self.writer_state="Écriture"
                    fmt=writer.context.get("formats",{}).get(arg[1],"cf32_le")
                    self.counts['bytes']+=arg[0].count*(4 if fmt=="ci16_le" else 8)
            except Exception as exc:
                self.writer_state="Erreur"
                self.error=f"Écriture suspendue · {exc}"
                self.report(self.error)
                writer=None
        self.done.set()

    def close(self,timeout=10):
        self.stop.set()
        if self.threads and not self.done.wait(timeout):
            raise TimeoutError("Finalisation en cours")
