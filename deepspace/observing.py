"""Profil de capture et diagnostic de référence. Aucun accès aux appareils."""
from PyQt5 import QtWidgets as W
from .products import plan


def clock_summary(frame, events):
    clock = frame.meta.get("time", {})
    qualified = clock.get("time_domain")=="utc_qualified" and bool(clock.get("utc"))
    utc = clock.get("utc") if qualified else "non qualifiée"
    uncertainty = clock.get("uncertainty_s")
    details = ["Date IQ UTC · "+utc,
               "Incertitude IQ · "+("inconnue" if uncertainty is None else f"{uncertainty:g} s"),
               "Phase RF · "+str(frame.meta.get("phase_continuity") or "inconnue"),
               "Stabilité OL · "+str(frame.meta.get("oscillator_stability") or "inconnue")]
    if not events:
        details.append("Sans journal de référence")
    for e in events:
        physical = e.get("physical_utc") or "inconnue"
        details.append(f"{e['source']} · {e['ref_id']} r{e['revision']} · {e['status']}"
                       f" · date physique {physical} · reçue {e['observed_utc']}")
    return "\n".join(details)


def choose(parent, cfg, frame, free):
    dlg = W.QDialog(parent)
    dlg.setWindowTitle("Produits et autonomie de la capture")
    form = W.QFormLayout(dlg)
    options = {}
    for key,label in (("A","A   ·   IQ bruts, nouvelle extraction possible"),
                      ("F","F   ·   B filtrée avant suivi, centre fixe au départ"),
                      ("B","B   ·   IQ après correction Doppler"),
                      ("S","Spectres A et B et mesures par FFT")):
        cb = W.QCheckBox(label)
        cb.setChecked(key in "AB")
        form.addRow(cb)
        options[key] = cb
    cs = W.QCheckBox("Conserver A en CS16 natif")
    cs.setEnabled(frame.meta.get("format")=="CS16")
    cs.setChecked(cs.isEnabled())
    form.addRow(cs)
    hours = W.QDoubleSpinBox()
    hours.setRange(.01, 168)
    hours.setValue(2)
    form.addRow("Horizon du calcul (h)",hours)
    summary = W.QLabel()
    summary.setMinimumWidth(505)
    summary.setWordWrap(True)
    form.addRow(summary)
    buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    form.addRow(buttons)
    def selection():
        return "".join(k for k in options if options[k].isChecked())
    def update():
        cs.setEnabled(options["A"].isChecked() and frame.meta.get("format")=="CS16")
        try:
            stats = plan(cfg,frame.fs,selection(),free,hours.value()*3600,cs.isChecked())
        except ValueError as exc:
            summary.setText(str(exc))
            buttons.button(W.QDialogButtonBox.Ok).setEnabled(False)
            return
        buttons.button(W.QDialogButtonBox.Ok).setEnabled(stats["enough"])
        detail = "   ·   ".join(f"{key} {v/1e6:.4g} Mo/s" for key,v in stats["products_bps"].items())
        width = frame.fs/cfg.factor*(.8 if cfg.factor>1 else 1.)
        lines = [detail, f"Total {stats['bytes_per_s']/1e6:.5g} Mo/s   ·   "
                 f"{stats['required']/1e9:.4g} Go avec 10 % de marge, hors métadonnées.",
                 f"Autonomie {stats['available_s']/3600:.2f} h   ·   "
                 f"bande utile F et B {width:g} Hz par voie.",
                 "L’horizon sert au calcul. Clore la capture manuellement."]
        if stats["warning"]:
            lines.append("⚠  Sans A, nouvelle extraction large bande impossible.")
        if "F" in selection():
            lines.append("Une dérive hors de F reste récupérable uniquement dans la bande conservée.")
        if "B" in selection() and "F" not in selection() and "A" not in selection():
            lines.append("Une loi expirée interrompt la seule voie IQ sélectionnée.")
        if not stats["enough"]:
            lines.append("⚠  Espace insuffisant. Réduire la durée ou les produits.")
        summary.setText("\n".join(lines))
    for cb in [*options.values(),cs]:
        cb.toggled.connect(update)
    hours.valueChanged.connect(update)
    update()
    if dlg.exec_():
        return selection(), ("ci16_le" if cs.isEnabled() and cs.isChecked() else "cf32_le")
