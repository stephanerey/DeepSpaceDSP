"""Habillage du poste. Les deux ensembles sont des docks, y compris les cadrans."""
from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W
from .dial import Dial,fmt,metric
from .station import ChainEditor
from .theme import DIALOG_STYLE
from pathlib import Path

SHEET="""
QMainWindow { background:#091a28; }
QFrame#banner {background:#061421;}
QTabWidget QStackedWidget, QScrollArea > QWidget > QWidget {background:#0e2234;}
QDockWidget#A, QDockWidget#B {background:#0e2234;border:1px solid #28465c;}
QFrame#deckA, QFrame#deckB { background:#0e2234; border:1px solid #29475d; border-top:0;
  border-bottom-left-radius:7px; border-bottom-right-radius:7px; }
QFrame#headerA,QFrame#headerB {background:#102438; border:1px solid #29475d;
 border-top-left-radius:7px; border-top-right-radius:7px;}
QFrame#commands { background:#102438; border:1px solid #28465b; border-radius:5px; }
QFrame#pending { background:#392e21; border:1px solid #a87a39; border-radius:4px; }
QFrame#pending QLabel {color:#ffd58a;}
QMenuBar {padding:5px 8px; background:#061421; spacing:4px;}
QMenuBar::item {padding:7px 10px 6px; border-bottom:2px solid transparent; color:#bcd3e2;}
QMenuBar::item:selected, QMenuBar::item:pressed {color:#50edf0; border-bottom:2px solid #3cdde6; background:#10283a;}
QMenu {padding:5px; border:1px solid #34546c;}
QMenu::item {padding:6px 21px;}
QMenu::separator {height:1px; background:#29475d; margin:4px;}
QStatusBar { background:#091a28; }
QStatusBar::item {border:0;}
QLabel#notice {background:transparent; color:#d5e6f4; padding:0 6px;}
QLabel#badge {background:transparent; color:#78e5be; font-size:12px; font-weight:600; padding:0 5px;}
QLabel#deckTitle {background:transparent; color:#eef6ff;font-size:16px; font-weight:bold;}
QLabel#sub {color:#a7c0d4;}
QLabel#small {font-family:Consolas; font-size:12px; color:#c8dfef;}
QMainWindow::separator {width:9px;height:7px;background:#091a28;}
QFrame#deckA QComboBox,QFrame#deckB QComboBox,QFrame#headerA QComboBox,QFrame#headerB QComboBox,
QToolButton,QPushButton {padding:3px 7px; border:1px solid #304e65; background:#162f44; color:#e7f2fc; border-radius:4px;}
QComboBox::drop-down {width:17px;border:none;}
QComboBox::down-arrow {image:url("@ARROW@");}
QComboBox {padding-right:17px;}
QToolButton::menu-indicator {image:none;}
QToolButton:checked, QPushButton:checked {background:#0d3949; color:#67e7f2; border-color:#198097;}
QToolButton:hover, QPushButton:hover,QToolButton:focus,QPushButton:focus, QComboBox:focus {
 background:#204159; border:1px solid #46deea; }
QToolButton:disabled,QPushButton:disabled {color:#97b1c7; background:#12283c;}
QToolButton#detachA,QToolButton#detachB {border:none; background:transparent; color:#abc7da; padding:0; font-size:16px;}
QLabel#pendingMessage {font-weight:600;}
QFrame#headerB QComboBox:first {color:#70e5b7;}
QFrame#deckB QPushButton:default {background:#70e5b7; color:#081c26;}
QScrollArea {border:none; background:#0e2234;}
QToolTip {color:#f2f7ff; background:#102437; border:1px solid #43687e; padding:5px;}
""".replace("@ARROW@",(Path(__file__).parent/"theme/down.svg").as_posix())
SHEET += DIALOG_STYLE.replace("QDialog ", "QDockWidget[inspector=true] ")


def line(name="",height=0,padding=0,space=6):
    item=W.QFrame(objectName=name)
    layout=W.QHBoxLayout(item)
    layout.setContentsMargins(padding,0,padding,0)
    layout.setSpacing(space)
    if height:
        item.setFixedHeight(height)
    return item,layout


def label(text="",name="sub",flex=False):
    item=W.QLabel(text,objectName=name)
    if flex:
        item.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Preferred)
    item.setTextFormat(C.Qt.PlainText)
    return item


def button(name,title,slot=None,menu=None,check=False):
    widget=W.QToolButton(objectName=name)
    widget.setText(title)
    widget.setCheckable(check)
    widget.setCursor(C.Qt.PointingHandCursor)
    widget.setFocusPolicy(C.Qt.StrongFocus)
    widget.setFixedHeight(27)
    if slot:
        widget.clicked.connect(slot)
    if menu:
        widget.setMenu(menu)
        widget.setPopupMode(W.QToolButton.InstantPopup)
    return widget


def choice(items,name):
    box=W.QComboBox(objectName=name)
    box.addItems(items)
    box.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
    box.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Fixed)
    box.setFixedHeight(27)
    return box


class Panel(W.QFrame):
    def __init__(self,w,key,dock):
        super().__init__(objectName="deck"+key)
        self.w,self.key=w,key
        self.accent=color="#42dce6" if key=="A" else "#70e5b7"
        head,h=line("header"+key,0,11,8)
        h.setContentsMargins(11,7,11,7)
        tile=label(key)
        tile.setFixedSize(24,24)
        tile.setAlignment(C.Qt.AlignCenter)
        tile.setStyleSheet(f"background:{color}; color:#062334; font-weight:bold; font-size:15px; border-radius:4px;")
        h.addWidget(tile)
        self.name=label("Récepteur" if key=="A" else "RX virtuel","deckTitle")
        self.name.setAttribute(C.Qt.WA_TransparentForMouseEvents)
        h.addWidget(self.name)
        if key=="A":
            self.source=choice(["Simulation","SoapySDR","SDRBridge","Fichier","Relecture"],"sourceChoice")
            self.source.activated[str].connect(lambda name:w.guard(lambda:w.switch_source(name)))
            h.addWidget(self.source,5)
            self.origin=label(flex=True)
            h.addWidget(self.origin,4)
            self.settings=button("radioSettings","Réglages SDR  ▾",lambda:w.radio_inspect())
            h.addWidget(self.settings)
        else:
            for i,widget in enumerate((w.modes.mode,w.modes.target)):
                widget.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Fixed)
                widget.setFixedHeight(27)
                h.addWidget(widget,5 if not i else 4)
            w.modes.mode.setStyleSheet("QComboBox {color:#76e6ba;background:#103b33;border:1px solid #21795f;border-radius:4px;padding:1px 5px;}")
        pop=button("detach"+key,"⧉",lambda:dock.setFloating(not dock.isFloating()))
        pop.setToolTip("Détacher ou rattacher la voie "+key)
        pop.setFixedWidth(20)
        h.addWidget(pop)
        dock.setTitleBarWidget(head)
        outer=W.QVBoxLayout(self)
        outer.setContentsMargins(2,2,2,4)
        outer.setSpacing(2)
        tune,row=line("tune"+key,66,9,7)
        self.tune=tune
        self.tag=label("",flex=True)
        self.tag.setStyleSheet(f"font-family:Consolas;font-weight:bold;color:{color};font-size:11px;")
        self.dial=Dial(key)
        self.dial.stepChanged.connect(lambda _:w.identify())
        self.dial.edited.connect(lambda v:w.guard(lambda:w.tune(key,v)))
        self.dial.refused.connect(w.warn)
        self.dial.cancelled.connect(w.cancel_change)
        block=W.QVBoxLayout()
        block.setContentsMargins(0,3,0,2)
        block.setSpacing(0)
        block.addWidget(self.tag)
        block.addWidget(self.dial)
        row.addLayout(block,14)
        details=W.QVBoxLayout()
        details.setSpacing(1)
        self.first=label("", "small",True)
        self.second=label("", "small",True)
        self.first.setStyleSheet(f"color:{color};font-size:12px;font-family:Consolas;")
        details.addWidget(self.first)
        details.addWidget(self.second)
        row.addLayout(details,10)
        right=W.QVBoxLayout()
        right.setSpacing(2)
        self.lock=button("lock"+key,"Verrou",lambda:w.identify(),check=True)
        self.lock.setToolTip("Verrouiller ce cadran sans modifier la source")
        self.lock.setFixedHeight(21)
        right.addWidget(self.lock)
        if key=="A":
            self.convert=button("converter","Convertisseur",lambda:w.conversions())
            right.addWidget(self.convert)
        else:
            self.undo=button("prediction","Prédiction",lambda:w.guard(w.return_prediction))
            self.undo.setToolTip("Revenir à la prédiction · retirer le biais numérique")
            right.addWidget(self.undo)
        row.addLayout(right)
        outer.addWidget(tune)
        short,s=line("quick"+key,32,8)
        if key=="A":
            self.quick=W.QStackedWidget()
            self.readback,layout=line()
            self.values=[]
            for text in ("Débit","Bande","Gain","AGC"):
                value=label(text,flex=True)
                value.setAlignment(C.Qt.AlignCenter)
                value.setFixedHeight(26)
                value.setStyleSheet("background:#12293d;color:#abc2d7;border:1px solid #263f54;border-radius:4px;font-size:12px;")
                layout.addWidget(value,1)
                self.values.append(value)
            self.quick.addWidget(self.readback)
            self.quick.addWidget(w.inspector.quick_controls(self))
            s.addWidget(self.quick,1)
            more=W.QMenu(self)
            self.swap=w.action(more,"Permuter RF et FI",w.toggle_fi)
            self.keep=w.action(more,"Garder B en RF",lambda b:setattr(w.pipe,"keep_sky",b),True)
            self.keep.setChecked(True)
            self.keep.setToolTip("En exploration, B conserve sa RF si possible et se recentre sinon. "
                                 "Décocher pour conserver l’écart IQ.")
            self.avoid=w.action(more,"Décaler A de 10 kHz et garder B en RF…",w.offset_center)
            self.avoid.setObjectName("offsetReceiver")
            w.action(more,"Copier l’accord FI conseillé",w.copy_advice)
            w.action(more,"Bridge et Antrack…",w.live)
            w.action(more,"Chaîne RF…",w.conversions)
            w.action(more,"Pilote et capacités…",w.radio_inspect)
            s.addWidget(button("moreA","Plus ▾",menu=more))
            body=w.scope["A"]
        else:
            s.addWidget(w.modes.row,1)
            body=w.modes.body
        outer.addWidget(short)
        border=W.QFrame()
        border.setFixedHeight(1)
        border.setStyleSheet("background:#294659;")
        outer.addWidget(border)
        outer.addWidget(body,1)
        dock.setWidget(self)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        small=self.width()<571
        self.name.setVisible(not small or self.width()>=510)
        if self.key=="A":
            self.settings.setText("Réglages ▾" if small else "Réglages SDR  ▾")
        self.lock.setText(("Verrouillé" if self.lock.isChecked() else "Verrou") if not small else "Verrou")
        self.tune.setFixedHeight(56 if self.height()<490 else 66)
        self.dial.setFixedHeight(32 if self.height()<490 else 39)

    def read(self,line1,line2):
        for widget,value in ((self.first,line1),(self.second,line2)):
            widget.setToolTip(value)
            widget.setText(widget.fontMetrics().elidedText(value,C.Qt.ElideRight,max(24,widget.width())))


def mount(w):
    from .modes import Modes
    from .radio_ui import RadioInspector
    w.chain=ChainEditor()
    w.inspector=RadioInspector(w,w.chain)
    w.inspector.hide()
    w.inspector.requested.connect(lambda patch:w.guard(lambda:w.request_radio(patch)))
    w.inspector.startRequested.connect(lambda d:w.guard(lambda:w.start_live(d)))
    w.chain.submitted.connect(lambda profile:w.guard(lambda:w.convert(profile)))
    w.modes=Modes(w,w.scope["B"])
    w.panels={key:Panel(w,key,dock) for key,dock in zip("AB",w.docks)}
    w.vfo={k:v.dial for k,v in w.panels.items()}
    for key,scope in w.scope.items():
        scope.fftRequested.connect(lambda fft,k=key:w.guard(lambda:w.request_fft(k,fft)))
        scope.clockChanged.connect(w.scope["B" if key=="A" else "A"].set_clock)
    w.scope["A"].adjustChanged.connect(w.adjust.setChecked)
    w.scope["B"].cumulativeChanged.connect(w.cum.setChecked)
    w.cum.toggled.connect(w.scope["B"].set_cumulative)
    w.cum.setChecked(True)
    w.scope["A"].restore({"trace":"Moyenne"})
    w.modes.body.currentChanged.connect(w.update_export)
    w.redock()


class Confirmation(W.QFrame):
    """Les appels show/hide sélectionnent une page du bandeau de commandes."""
    def __init__(self,w,stack):
        super().__init__(stack,objectName="pending")
        self.stack=stack
        row=W.QHBoxLayout(self)
        row.setContentsMargins(7,0,7,0)
        row.setSpacing(6)
        w.message=label("","pendingMessage",True)
        row.addWidget(w.message,1)
        row.addWidget(button("cancelChange","Annuler",w.cancel_change))
        w.apply_change=button("applyChange","Appliquer",lambda:w.guard(w.accept_change))
        row.addWidget(w.apply_change)

    def show(self):
        self.stack.setCurrentWidget(self)

    def hide(self):
        self.stack.setCurrentIndex(0)


def navigation(w,views,sessions,results):
    from .atelier import guide
    menu=w.navigation_menu
    banner,top=line("banner",42,4,0)
    w.setMenuWidget(banner)
    for entry in list(menu.actions()):
        menu.removeAction(entry)
    w.source_menu.setTitle("Observation")
    sessions.setTitle("Sessions")
    menu.addMenu(w.source_menu)
    menu.addMenu(sessions)
    menu.addMenu(results)
    tools=menu.addMenu("Outils")
    for child in (views,w.science_menu,w.measures,w.help_menu):
        tools.addMenu(child)
    w.action(sessions,"Ouvrir…",w.open_file)
    w.cum=w.action(views,"Cumul B",lambda _:w.show_mean(),True)
    w.susp=w.action(tools,"Suspendre DSP",w.suspend,True)
    w.action(tools,"Santé du flux",w.health_panel)
    w.action(tools,"Guide de test…",lambda:guide(w))
    w.action(results,"Cumuls précédents…",w.history_products)
    left,l=line("",38,8)
    icon=label()
    icon.setPixmap(w.windowIcon().pixmap(26,26))
    l.addWidget(icon)
    brand=label("DeepSpaceDSP","deckTitle")
    l.addWidget(brand)
    w.brand=brand
    top.addWidget(left)
    top.addWidget(menu,1)
    right,r=line("",38,6)
    w.badge=label("●   Simulation","badge")
    r.addWidget(w.badge)
    w.stop_btn=button("stopSource","Arrêter",lambda:w.guard(w.toggle_source))
    w.stop_btn.setMinimumWidth(75)
    r.addWidget(w.stop_btn)
    w.rec=button("record","●   Enregistrer",lambda:w.guard(w.capture))
    w.rec.setStyleSheet("QToolButton {color:#ffbcb9;}")
    r.addWidget(w.rec)
    w.logs=button("log","Journal",lambda:w.guard(w.journal))
    r.addWidget(w.logs)
    top.addWidget(right)
    w.top_right=right
    w.info=label()
    w.health=label()
    bar=w.statusBar()
    bar.setSizeGripEnabled(False)
    host=W.QWidget()
    bottom=W.QVBoxLayout(host)
    bottom.setSpacing(2)
    bottom.setContentsMargins(6,1,6,0)
    w.playback,row=line("playback",30,7)
    w.pause=button("pause","Pause lecture",w.pause_read,check=True)
    w.speed=choice(["×1","×2","×4","×10","×50"],"speed")
    w.speed.setSizePolicy(W.QSizePolicy.Fixed,W.QSizePolicy.Fixed)
    w.speed.setFixedWidth(73)
    w.speed.setCurrentText("×10")
    w.speed.currentIndexChanged.connect(w.change_speed)
    row.addWidget(w.pause)
    row.addWidget(w.speed)
    row.addWidget(button("playSelection","Rejouer",lambda:w.guard(w.replay_pick)))
    loop=button("loop","Boucle",w.loop.setChecked,check=True)
    w.loop.toggled.connect(loop.setChecked)
    row.addWidget(loop)
    row.addWidget(button("seek","Aller au temps…",lambda:w.guard(w.jump)))
    row.addStretch(1)
    w.session_label=label(flex=True)
    row.addWidget(w.session_label,2)
    bottom.addWidget(w.playback)
    w.playback.hide()
    controls,row=line("commands",38,7)
    w.inspect=button("inspect","Inspecter",lambda:w.adjust.setChecked(False),check=True)
    w.inspect.setToolTip("Clic pour inspecter · double-clic dans un spectre ou un waterfall pour accorder B")
    w.inspect.setChecked(True)
    w.adjust=button("adjustB","Ajuster B",check=True)
    w.adjust.toggled.connect(w.set_adjust)
    w.inspect.clicked.connect(lambda:w.inspect.setChecked(not w.adjust.isChecked()))
    row.addWidget(w.inspect)
    row.addWidget(w.adjust)
    w.notice=label("","notice",True)
    w.notice.setTextInteractionFlags(C.Qt.TextSelectableByMouse)
    row.addWidget(w.notice,1)
    w.annotation=button("annotate","Annoter",lambda:w.guard(w.note))
    row.addWidget(w.annotation)
    w.export_menu=W.QMenu(w)
    w.export_button=button("exportProduct","Exporter",lambda:w.guard(w.export_async))
    w.export_button.setMenu(w.export_menu)
    w.export_button.setPopupMode(W.QToolButton.MenuButtonPopup)
    w.export_button.setToolButtonStyle(C.Qt.ToolButtonTextOnly)
    w.export_menu.aboutToShow.connect(w.export_choices)
    row.addWidget(w.export_button)
    actions=W.QStackedWidget()
    actions.setFixedHeight(controls.height())
    actions.addWidget(controls)
    w.confirm=Confirmation(w,actions)
    actions.addWidget(w.confirm)
    bottom.addWidget(actions)
    strip,row=line("state",29,4,10)
    w.indicators=[]
    for name in ("time","available","tracking","capture"):
        item=label("",name+"State",True)
        row.addWidget(item,4 if name=="tracking" else 3)
        w.indicators.append(item)
    row.addWidget(button("health","Santé du flux  ›",w.health_panel))
    row.addWidget(button("help","Aide ?",lambda:guide(w)))
    bottom.addWidget(strip)
    bar.addPermanentWidget(host,1)
    w.escape=W.QShortcut(G.QKeySequence("Escape"),w)
    w.escape.activated.connect(w.cancel_change)
