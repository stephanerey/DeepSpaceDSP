"""Gestes d'accord, protections et transitions. Aucune commande implicite du pilote."""
from dataclasses import replace,asdict
from math import prod
from PyQt5 import QtCore as C, QtWidgets as W
from . import aim
from .station import sky, physical, intermediate, station_rf, displaced, retuned_law, uncertainty
from .dial import fmt,metric,dec,validate_range
from .model import RF
from .tracking import CONTINUOUS


class Tuning:
    def init_tuning(self):
        self.radio=self.waiting=self.change=self.gesture=self.proposed_fi=None
        self.dial_q=None
        self.ranges=[]
        self.show_fi=False
        self.station_profile={}
        self.station={}
        self.inspectors={}
        self.accumulations=[]
        self.restart=None
        self.debounce=C.QTimer(self,interval=150,singleShot=True)
        self.debounce.timeout.connect(lambda:self.guard(self.end_gesture))

    def warn(self,message):
        self.notice.setText("⚠  "+str(message))
        self.notice.setToolTip(str(message))
        self.notice.setStyleSheet("color:#ffca76")
        C.QTimer.singleShot(5500,lambda:self.notice.setStyleSheet("") if self.isVisible() else None)

    def inspect_widget(self,title,widget,side="B"):
        dock=self.inspectors.get(widget)
        if dock is None:
            dock=W.QDockWidget(title,self)
            dock.setProperty("inspector",True)
            dock.setObjectName("inspector_"+(widget.objectName() or type(widget).__name__))
            scroll=W.QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(widget)
            dock.setWidget(scroll)
            dock.setAllowedAreas(C.Qt.LeftDockWidgetArea|C.Qt.RightDockWidgetArea)
            self.addDockWidget(C.Qt.LeftDockWidgetArea if side=="A" else C.Qt.RightDockWidgetArea,dock)
            dock.setFloating(True)
            self.inspectors[widget]=dock
        dock.setWindowTitle(title)
        if not dock.isVisible() and dock.isFloating():
            room=self.screen().availableGeometry()
            dock.resize(min(745,max(370,self.width()//2+45),room.width()-20),min(room.height()-75,650))
            p=self.mapToGlobal(C.QPoint(12 if side=="A" else self.width()-dock.width()-12,80))
            dock.move(max(room.left(),min(p.x(),room.right()-dock.width())),
                      max(room.top()+28,min(p.y(),room.bottom()-dock.height()-4)))
        widget.show()
        dock.show()
        dock.raise_()
        return dock

    def radio_inspect(self):
        self.inspector.show_radio()
        self.inspect_widget("A   /   Réception",self.inspector,"A")

    def conversions(self):
        self.chain.load(self.station)
        self.chain.refresh(self.rf.center,self.epoch_q())
        self.inspector.show_chain()
        self.inspect_widget("A   /   Chaîne RF",self.inspector,"A")

    def convert(self,profile):
        new=station_rf(self.rf.center,profile)
        if profile==self.station and new==self.rf:
            return
        def apply():
            self.station=profile
            if not self.reader and self.mode!="Fichier":
                self.station_profile=profile
            self.rf=new
            self.pipe.configure(self.cfg,new,profile)
            self.scope["A"].restore({"rf_axis":bool(new.chain)})
            for view in self.scope.values():
                view.reset()
            self.band_dirty=True
            self.show_fi=False
            self.identify()
            self.inspectors.get(self.inspector,self.inspector).hide()
            self.notice.setText("Référence RF modifiée · FI conservée · aucune commande matérielle")
            if self.reader and self.pipe.done.is_set():
                self.replay(self.reader, *self.saved_range[1:3],cfg=self.cfg,
                            product=self.saved_range[-1],reference=(new,profile))
        summary=f"RF A {fmt(sky(new),4)} Hz · FI inchangée · nouvelle référence et nouveau cumul"
        self.preview(summary,apply)

    def epoch_q(self):
        f=self.pipe.last
        law=(self.pipe.current_law if self.cfg.law.source==CONTINUOUS else self.cfg.law)
        if not f or law is None or self.pipe.reason and law.source==CONTINUOUS and not law.table:
            return None
        t=f.t0
        if law.source==CONTINUOUS and law.table:
            t=law.table[-1][0]
        if law.valid(t):
            return float(law.evaluate(t)[0])

    def toggle_fi(self):
        self.show_fi=not self.show_fi
        self.identify()

    def copy_advice(self):
        f=self.pipe.last
        if f is None:
            raise ValueError("Aucun bloc reçu")
        value=aim.tuning(f,self.rf,self.cfg,law=self.pipe.current_law)["advice_hz"]
        if value is None:
            raise ValueError("Accord absolu indisponible")
        W.QApplication.clipboard().setText(format(value,".6f"))
        self.notice.setText("FI conseillée copiée · "+fmt(value,6)+" Hz")

    def displayed_receiver(self):
        """Une seule FI pour les deux lectures de A, sans anticiper celle du DSP."""
        if self.gesture and self.gesture[0]=="A":
            _,_,rf,_,show=self.gesture
            fi=self.target_value if show else physical(rf,self.target_value)
        elif self.change and self.proposed_fi is not None:
            fi=self.proposed_fi
        elif self.waiting and "center" in self.waiting[1]:
            fi=self.waiting[1]["center"]
        elif self.sim_pending is not None and not self.pipe.done.is_set():
            fi=self.sim_pending
        else:
            return self.rf
        return replace(self.rf,center=fi)

    def identify(self):
        if not self.pipe or not hasattr(self,"panels"):
            return
        p=self.pipe
        f=p.last
        rf=self.rf
        q=self.epoch_q()
        conversion=bool(rf.chain or rf.sigma<0 or rf.upstream)
        absolute=rf.center is not None
        show=self.show_fi and conversion
        a,b=self.panels.values()
        ready=self.mode=="SoapySDR" and p.live and not p.done.is_set() and self.radio is not None
        local=self.simulator is not None and not p.done.is_set() and self.mode=="Simulation"
        a.quick.setCurrentIndex(int(ready))
        a.origin.setText("Canal RX "+str(f.meta.get("channel",0)) if f and p.live else
                         "Signal de test" if self.mode=="Simulation" else "Lecture seule")
        if f and not ready:
            for field,text in zip(a.values,(metric(f.fs,"éch/s"),"BP "+metric(f.meta.get("bandwidth_hz")),
                                     "Gain "+fmt(f.gain)+" dB" if f.gain is not None else "Gain —",
                                     {True:"AGC actif",False:"Gain fixe"}.get(f.meta.get("agc"),"AGC —"))):
                field.setText(text)
                field.setToolTip(text)
        error=uncertainty(self.station)
        a.convert.setToolTip(("Calibration inconnue" if error is None else "Incertitude ± "+fmt(error,6)+" Hz")
                             +" · ouvrir la chaîne RF")
        a.convert.setText(("OL "+("+" if rf.chain[0][1]>0 else "haut ")+metric(rf.chain[0][0]) if len(rf.chain)==1
                           else "Chaîne RF" if conversion else "Convertisseur") if a.width()>535 else "OL / FI")
        a.swap.setEnabled(conversion)
        a.keep.setEnabled(self.modes.mode.currentIndex()==0 and (ready or local) and not self.waiting)
        a.avoid.setEnabled(bool(ready and self.ranges and absolute and not self.waiting
                                and not a.lock.isChecked() and q is not None))
        if self.modes.mode.currentIndex()!=0:
            a.keep.setChecked(True)
            self.pipe.keep_sky=True
        ro=("Piloté par SDRBridge" if self.mode=="SDRBridge" else "Lecture seule · "+self.mode)
        if ready:
            ro="" if self.ranges else "Plages du pilote indisponibles"
        if local:
            ro=""
        if not absolute:
            ro="Centre inconnu"
        if a.lock.isChecked():
            ro="Cadran A verrouillé"
        unitA="FI SDR" if show else "RF CIEL" if conversion else "CENTRE SDR"
        suffix=("   ·   LECTURE" if a.width()>=560 else "   ·   Fixe") if ro else ""
        if self.mode=="SDRBridge":
            a.tag.setText("CENTRE SDR   /   Piloté par SDRBridge")
        else:
            a.tag.setText(unitA+("  /  PAS " if a.width()>535 else " · ")+metric(a.dial.step)+suffix)
        # Une attente transitoire bloque l'envoi, sans basculer le bandeau en lecture seule.
        if self.waiting:
            ro=("Attente des nouveaux IQ" if self.inspector.revision==self.waiting[0]
                else "En attente du pilote")
        elif local and self.sim_pending is not None:
            ro="Accord simulé en attente"
        a.lock.setToolTip(ro or "Verrouiller A")
        display_rf=self.displayed_receiver()
        display_sky=sky(display_rf)
        a.first.setText("RF au ciel" if show or not conversion else ("FI SDR · simulée" if local else "FI SDR"))
        secondary=display_sky if show or not conversion else display_rf.center
        a.second.setText(fmt(secondary,6)+" Hz" if secondary is not None else "Inconnue")
        a.second.setToolTip(a.second.text())
        a.dial.telemetry(display_rf.center if show else display_sky,ro)
        for panel in (a,b):
            panel.lock.setText(("Verrouillé" if panel.lock.isChecked() else "Verrou")
                               if panel.width()>510 else ("Fermé" if panel.lock.isChecked() else "Verrou"))
        b.tag.setText(("CENTRE VIRTUEL "+("FI" if show else "RF") if absolute else "DÉCALAGE IQ")+
                      "   /   PAS "+metric(b.dial.step))
        if b.width()<560:
            b.tag.setText(("FI" if show else "RF" if absolute else "Écart IQ")+"   /   PAS "+metric(b.dial.step))
        bias=self.cfg.law.bias
        b.undo.setEnabled(bool(bias))
        b.undo.setText("↶ "+fmt(bias,2,True) if bias else "Prédiction")
        b.undo.setMaximumWidth(110)
        secondary=("FI "+fmt(intermediate(rf,q),3)+" Hz" if conversion and absolute and q is not None
                   else ("Repère  "+metric(self.pick["a_hz"]-q,sign=True) if self.pick and q is not None
                         else "Marge  "+getattr(self,"margin","—")))
        if show and q is not None:
            secondary="RF "+fmt(sky(rf,q),3)+" Hz"
        offset=("Écart IQ   " if b.width()>560 else "IQ ")+fmt(q,2,True)+" Hz"
        b.read((offset if q is not None else "Prédiction indisponible"),
               secondary if self.modes.uses_b() else "B hors mesure")
        if self.gesture is None or self.gesture[0]!="B":
            value=None if q is None else q if not absolute else intermediate(rf,q) if show else sky(rf,q)
            reason="Cadran B verrouillé" if b.lock.isChecked() else (
                   "Loi indisponible" if q is None else "IQ A absents" if self.mode in ("Relecture F","Relecture B") else "")
            b.dial.ranges=[(-10**12 if not absolute else 0,10**12-1,0)]
            b.dial.range_message=""
            if f and p.live and value is not None:
                # Refuser une décade impossible avant d'animer le chiffre.
                # La validation complète de la trajectoire reste dans check_band.
                limit=aim.instant_limit(f,self.cfg)
                bounds=[dec(x) if not absolute else intermediate(rf,x) if show else sky(rf,x)
                        for x in (-limit,limit)]
                lo,hi=sorted(bounds)
                b.dial.ranges=[(lo,hi,0)]
                b.dial.range_message=("B hors bande · écart IQ maximal ±"+metric(limit)+
                                      " · choisissez un chiffre plus à droite ou déplacez A")
                if b.dial.step>max(dec(value)-lo,hi-dec(value)):
                    b.tag.setText("PAS "+metric(b.dial.step)+" · HORS BANDE")
            self.dial_q=q
            b.dial.telemetry(value,reason,not absolute)
        if self.chain.isVisible():
            self.chain.refresh(rf.center,q)

    def tune(self,key,value):
        if self.change:
            self.dismiss_preview()
            self.sync_fft()
        # Remplacer le geste en une fois. cancel_change() réafficherait la
        # télémétrie précédente entre l'édition du nouveau chiffre et sa prise en compte.
        if self.gesture is None or key!=self.gesture[0]:
            # La loi a pu avancer depuis le dernier rafraîchissement du cadran.
            self.gesture=(key,self.dial_q,self.rf,self.cfg,self.show_fi)
        self.by_step=self.vfo[key].by_step
        self.target_value=dec(value)
        self.debounce.start()
        self.identify()
        impact=" · nouveau segment et cumul" if key=="A" else " · nouveau cumul"
        self.notice.setText(f"{key} · demande {fmt(value,6)} Hz"+impact+" · Échap annule")

    def end_gesture(self):
        if not self.gesture:
            return
        key,q,rf,cfg,show=self.gesture
        self.gesture=None
        value=self.target_value
        try:
            self.finish_tuning(key,q,rf,cfg,show,value)
        finally:
            self.identify()

    def finish_tuning(self,key,q,rf,cfg,show,value):
        if rf!=self.rf or cfg!=self.cfg or self.panels[key].lock.isChecked():
            raise ValueError("Le contexte de l’accord a changé")
        if key=="A":
            fi=value if show else physical(rf,value)
            if self.simulator and self.mode=="Simulation":
                return self.simulated_tune(fi)
            validate_range(fi,self.ranges,dec(rf.center) if self.by_step else None)
            self.request_radio({"center":float(fi)})
            return
        if q is None:
            raise ValueError("Prédiction indisponible")
        if rf.center is None:
            diff=value-dec(q)
        elif show:
            diff=rf.sigma*(value-intermediate(rf,q))
        else:
            diff=(value-sky(rf,q))*rf.sigma*prod(s for _,s in rf.chain)
        changed=replace(cfg,law=displaced(cfg.law,diff))
        try:
            self.digital(changed)
        except ValueError:
            from .simulator import NARROW,WIDE,suitable
            if (not self.simulator or self.simulator.fs!=NARROW or self.pipe.recording
                    or changed.law.table or not suitable(changed,WIDE)):
                raise
            self.preview("B hors des ±10 kHz simulés · passer à 2 Méch/s avec cet accord B ? "
                         "A inchangé, nouvelle simulation et nouveau cumul",
                         lambda:self.simulate(changed,WIDE,self.rf,self.station,self.simulator.carrier))

    def plan_center(self,rf,*,offset=False):
        if not self.pipe.last:
            raise ValueError("Aucun IQ reçu")
        keep=offset or self.pipe.keep_sky
        auto=bool(keep and not offset and self.modes.mode.currentIndex()==0
                  and self.cfg.law.source!=CONTINUOUS)
        cfg=self.cfg
        centered=False
        if keep:
            law,centered=retuned_law(self.pipe.last,cfg,self.rf,rf,auto)
            cfg=replace(cfg,law=law)
        return keep,auto,centered,self.check_band(cfg,rf)

    def simulated_tune(self,fi):
        if self.pipe.done.is_set() or self.sim_pending is not None:
            raise ValueError("Simulateur à l’arrêt ou accord en attente")
        if not 0<=fi<10**12:
            raise ValueError("FI simulée hors plage")
        next_rf=replace(self.rf,center=float(fi))
        if next_rf==self.rf:
            return
        keep,auto,centered,_=self.plan_center(next_rf)
        def apply():
            if self.panels["A"].lock.isChecked() or self.sim_pending is not None:
                raise ValueError("A verrouillé ou commande en attente")
            self.simulator.request(next_rf.center,self.rf.sigma,keep,auto_center=auto)
            self.sim_pending=next_rf.center
            self.identify()
        if self.protected():
            detail=("B recentré" if centered else "Garder B en RF" if keep else "Garder l’écart IQ")
            self.preview(f"A simulé · FI {fmt(fi,4)} Hz · {detail} · nouveau cumul",apply,fi=fi)
        else:
            apply()


    def return_prediction(self):
        if self.cfg.law.bias:
            self.digital(replace(self.cfg,law=replace(self.cfg.law,bias=0.)))

    def check_band(self,cfg,rf=None):
        f=self.pipe.last
        if not f:
            raise ValueError("Aucun IQ reçu")
        law=cfg.law
        if law.source==CONTINUOUS:
            old=self.pipe.current_law
            if not old:
                raise ValueError("Prédiction continue en attente")
            law=replace(old,bias=law.bias)
        check=aim.tuning(f,rf or self.rf,cfg,law=law)
        if check["margin_hz"]<0:
            advice=check["advice_hz"]
            raise ValueError("Hors bande · "+("recentrer A à "+fmt(advice,3)+" Hz ou réduire B"
                             if advice is not None else "réduire B ou la durée"))
        return check

    def protected(self):
        return bool(self.pipe.recording or self.jobs or self.modes.mode.currentIndex()!=0)

    def digital(self,cfg,force=False):
        if cfg==self.cfg:
            return
        check=self.check_band(cfg)
        fs=self.pipe.last.fs/cfg.factor
        summary=(f"B · q {metric(check['q_hz'],sign=True)} · bande utile {metric(.8*fs)} · "
                 f"RBW {metric(fs/cfg.b.n)} · T {fmt(cfg.b.n/fs,5)} s · nouveau cumul")
        if force or self.protected():
            self.preview(summary,lambda:self.configure(cfg))
        else:
            self.configure(cfg)

    def offset_center(self):
        """Déporter le centre matériel sans décaler la fréquence analysée."""
        if self.rf.center is None or self.epoch_q() is None:
            raise ValueError("Centre ou prédiction indisponible")
        # Choisir la direction qui éloigne le zéro matériel de la cible.
        sign=1 if self.epoch_q()<=0 else -1
        center=dec(self.rf.center)+self.rf.sigma*sign*10000
        validate_range(center,self.ranges,dec(self.rf.center))
        self.request_radio({"center":float(center)},offset=True)
        dock=self.inspectors.get(self.clock_panel)
        if dock and dock.isFloating():
            dock.hide()

    def request_radio(self,patch,*,offset=False):
        if self.mode!="SoapySDR" or not self.radio or not self.pipe.live or self.pipe.done.is_set():
            raise ValueError("Source en lecture seule")
        if self.waiting:
            raise ValueError("Commande précédente en attente du pilote")
        keep=None
        auto=False
        current=self.rf
        if "center" in patch:
            validate_range(dec(patch["center"]),self.ranges)
            if self.panels["A"].lock.isChecked():
                raise ValueError("Cadran A verrouillé")
            rf=replace(current,center=patch["center"])
            keep,auto,centered,check=self.plan_center(rf,offset=offset)
            detail="FI "+fmt(rf.center,4)+" Hz · marge "+metric(check["margin_hz"])
            if centered:
                detail+=" · B recentré"
            if offset:
                detail=("FI "+fmt(rf.center,4)+" Hz · B maintenu à "+fmt(sky(current,self.epoch_q()),4)
                        +" Hz · écart IQ "+metric(check["q_hz"],sign=True))
        else:
            detail=" · ".join(f"{key} {value}" for key,value in patch.items())
        def send():
            if current!=self.rf or self.pipe.done.is_set() or self.waiting:
                raise ValueError("Accord ou source modifiés · renouvelez la demande")
            if "center" in patch and self.panels["A"].lock.isChecked():
                raise ValueError("Cadran A verrouillé")
            if auto and self.modes.mode.currentIndex()!=0:
                raise ValueError("Changement de méthode · renouvelez la demande")
            try:
                revision=self.radio.submit(patch,keep_sky=keep,auto_center=auto)
                self.waiting=(revision,patch)
                self.inspector.pending(patch)
                self.notice.setText("Commande transmise · attente de la valeur relue par le pilote")
                self.identify()
            except Exception:
                self.inspector.cancel("Commande refusée")
                raise
        if patch and (offset or self.protected()):
            self.preview(detail+" · nouveau segment et cumul",send,fi=patch.get("center"))
            self.notice.setText("Validez la proposition ci-dessus ou annulez avec Échap.")
        else:
            send()

    def read_radio(self):
        if not self.radio:
            return
        for ack in self.radio.poll():
            if self.waiting and ack["revision"]<self.waiting[0]:
                continue
            if not self.inspector.update_state(ack):
                continue
            self.ranges=ack["capabilities"].get("frequencies") or []
            # Soapy publie l'acquittement juste avant de livrer le premier
            # bloc réaccordé. Ne jamais réafficher le bloc précédent entre les deux.
            if ack.get("changed") and "center" in ack["requested"] and "center" not in ack["rejected"]:
                self.waiting=(ack["revision"],{"center":ack["effective"]["center"]})
            else:
                self.waiting=None
            if ack.get("revision") and not ack.get("restart") and not ack.get("error") and "commande" not in ack["rejected"]:
                from .radio import merged,items,put
                good={}
                for key,value in items(ack["requested"]):
                    if key not in ack["rejected"]:
                        put(good,key,value)
                soapy=self.source_settings.setdefault("soapy",{})
                soapy["settings"]=merged(soapy.get("settings",{}),good)
            error=ack.get("error") or ack["rejected"]
            if error or ack.get("restart"):
                self.warn(str(error or "Réouverture requise")+" · voir Réglages SDR")
            else:
                self.notice.setText("Valeurs relues · "+("arrondi du pilote "+str(ack["rounded"]) if ack["rounded"]
                                    else "FI "+fmt(ack["effective"].get("center"),4)+" Hz"))
        f=self.pipe.last
        if (self.waiting and self.inspector.revision==self.waiting[0] and f and
                f.meta.get("radio_revision",0)>=self.waiting[0]):
            self.waiting=None
        if self.pipe.done.is_set():
            self.inspector.set_source(self.source_settings,False)
            self.radio=self.waiting=None

    def dismiss_preview(self):
        self.change=self.proposed_fi=None
        self.confirm.hide()
        b=self.scope["B"]
        if b.rbw.review is not None:
            b.review_fft(None)

    def preview(self,text,action,accept_label="Appliquer",*,fi=None):
        if self.change:
            self.dismiss_preview()
        self.apply_change.setText(accept_label)
        self.proposed_fi=fi
        self.change=(self.pipe,self.cfg,action)
        self.message.setText(text)
        self.message.setToolTip(text)
        self.confirm.show()

    def accept_change(self):
        if self.change:
            pipe,cfg,action=self.change
            self.dismiss_preview()
            if self.pipe is not pipe or self.cfg!=cfg:
                raise ValueError("Le contexte a changé · refaire la demande")
            action()
            self.adjust.setChecked(False)

    def cancel_change(self):
        self.debounce.stop()
        for dial in self.vfo.values():
            dial.single.stop()
            dial.editor.hide()
        self.gesture=None
        if not self.waiting:
            self.inspector.cancel("Modification annulée")
        self.dismiss_preview()
        self.band_dirty=True
        if self.adjust.isChecked():
            self.adjust.setChecked(False)
        if self.pipe:
            self.identify()
            self.sync_fft()
        self.notice.setText("Modification annulée · paramètres conservés")

    def set_adjust(self,enabled):
        self.inspect.setChecked(not enabled)
        self.scope["A"].set_adjust(enabled)
        self.notice.setText("Déplacez la bande ou ses bords, puis validez." if enabled else self.inspect.toolTip())

    def request_fft(self,key,fft):
        f=self.pipe.last
        if not f or self.scope[key].frozen:
            self.sync_fft()
            return
        if self.change:
            if key=="B" and self.scope["B"].rbw.review is not None:
                self.dismiss_preview()
            else:
                self.sync_fft()
                self.message.setText("Validez ou annulez avant de changer la RBW · "+self.message.toolTip())
                return
        before=self.cfg.a if key=="A" else self.cfg.b
        if fft==before:
            self.sync_fft()
            return
        fs=f.fs if key=="A" else f.fs/self.cfg.factor
        cfg=replace(self.cfg,**{key.lower():fft})
        # Le moteur cumule aussi en arrière-plan pendant l'exploration instantanée.
        if key=="B" and (self.protected() or self.reader or self.cfg.law.source==CONTINUOUS or
                         (self.pipe.product and (self.cum.isChecked() or self.pipe.done.is_set()))):
            text=(f"RBW B {metric(fs/before.n)} → {metric(fs/fft.n)} · FFT {fmt(fft.n/fs,6)} s · "
                  "nouveau cumul B · Échap pour annuler")
            self.preview(text,lambda:self.configure(cfg))
            self.scope["B"].review_fft(fft,text)
        else:
            self.configure(cfg)

    def sync_fft(self):
        f=self.pipe.last
        for key,scope in self.scope.items():
            fs=f.fs/(1 if key=="A" else self.cfg.factor) if f else None
            scope.set_fft(fs,self.cfg.a if key=="A" else self.cfg.b)
