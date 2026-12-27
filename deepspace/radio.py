"""Contrat de réception directe. Le propriétaire du flux est seul à appeler SoapySDR."""
from copy import deepcopy
from math import isclose, isfinite, ulp
from numbers import Real
from queue import Empty, Queue
from threading import Lock


PARTS = dict(clock="ClockSource", antenna="Antenna", fs="SampleRate", ppm="FrequencyCorrection",
             center="Frequency", bandwidth="Bandwidth", agc="GainMode", gain="Gain")
GROUPS = ("gains", "options", "channel_options")
ERRORS = (RuntimeError, ValueError, TypeError, AttributeError, OSError, OverflowError, KeyError)


def items(settings):
    for name, value in settings.items():
        if name in GROUPS:
            if not isinstance(value, dict):
                raise ValueError(f"{name} doit être un dictionnaire")
            for key, v in value.items():
                yield name+"."+key, v
        else:
            yield name, value


def put(settings, key, value):
    group, dot, name = key.partition(".")
    if dot:
        settings.setdefault(group, {})[name] = value
    else:
        settings[key] = value


def merged(settings, patch):
    result = deepcopy(settings)
    for key, value in items(patch):
        put(result, key, value)
    if patch.get("agc"):
        for key in ("gain", "gains"):
            result.pop(key, None)
    if "gain" in patch and not patch.get("gains"):
        result.pop("gains", None)
    return result


def _span(r):
    values = r.minimum(), r.maximum(), r.step()
    if not all(isinstance(v, Real) and isfinite(v) for v in values):
        raise ValueError("Plage non finie")
    lo, hi, step = map(float, values)
    if lo > hi or step < 0:
        raise ValueError("Plage non valide")
    return lo, hi, step


def _arg(arg):
    kind = {0:"bool", 1:"int", 2:"float", 3:"string"}.get(arg.type, str(arg.type).lower())
    if kind not in ("bool", "int", "float", "string"):
        raise ValueError("Type de réglage inconnu")
    span = _span(arg.range) if getattr(arg,"range",None) is not None else None
    return dict(name=getattr(arg,"name",None) or arg.key, type=kind, units=getattr(arg,"units",""),
                description=getattr(arg,"description",""), default=getattr(arg,"value",""),
                ranges=[span] if span and any(span) else [],
                options=list(getattr(arg,"options",())), names=list(getattr(arg,"optionNames",())))


def _values(values):
    return [float(v) for v in values if isinstance(v,Real) and isfinite(v) and v > 0]


def capabilities(radio, path):
    """Séparer les propriétés facultatives et copier les descripteurs du pilote."""
    count = radio.getNumChannels(path[0])
    if not 0 <= path[1] < count:
        raise ValueError("Canal RX inexistant")
    fields, errors = {}, {}

    def fetch(name, *args, cast=list, default=None):
        try:
            return cast(getattr(radio, name)(*args))
        except ERRORS as error:
            errors[f"{name}{args}"] = str(error)
            return default

    def add(key, name, units="", kind="float", ranges=None, options=None):
        fields[key] = dict(name=name, type=kind, units=units, description="",
                           ranges=ranges or [], options=options or [], names=[])

    def spans(name):
        return fetch(name, *path, cast=lambda seq:[_span(s) for s in seq], default=[])

    rates = fetch("listSampleRates",*path,cast=_values,default=[])
    bandwidths = fetch("listBandwidths",*path,cast=_values,default=[])
    antennas = fetch("listAntennas",*path,default=[])
    clocks = fetch("listClockSources",default=[])
    gains = fetch("listGains",*path,default=[])
    agc = fetch("hasGainMode",*path,cast=bool)
    frequencies = spans("getFrequencyRange")
    if antennas:
        add("antenna","Antenne",kind="string",options=antennas)
    if frequencies:
        add("center","Centre SDR","Hz",ranges=frequencies)
    for key, label, unit, seq, getter in [
        ("fs","Échantillonnage","éch/s",rates,"getSampleRateRange"),
        ("bandwidth","Bande analogique","Hz",bandwidths,"getBandwidthRange")]:
        ranges = spans(getter)
        if seq or ranges:
            add(key,label,unit,ranges=ranges,options=seq)
    if agc:
        add("agc","Commande de gain",kind="bool")
    gain_range = fetch("getGainRange",*path,cast=_span)
    if gain_range and gain_range[0] != gain_range[1]:
        add("gain","Gain manuel","dB",ranges=[gain_range])
    if clocks:
        add("clock","Horloge",kind="string",options=clocks)
    if fetch("hasFrequencyCorrection",*path,cast=bool):
        add("ppm","Correction SDR","ppm")
    for key in gains:
        span = fetch("getGainRange",*path,key,cast=_span)
        # Aucun suffixe dB imposé à un index LNA ou une réduction de gain.
        add("gains."+key,key,ranges=[span] if span else [])
    groups = {}
    for group, args in (("options",()),("channel_options",path)):
        groups[group] = []
        for arg in fetch("getSettingInfo",*args,default=[]):
            try:
                fields[group+"."+arg.key] = _arg(arg)
                groups[group].append(arg.key)
            except ERRORS as error:
                errors[group+"."+getattr(arg,"key","?")] = str(error)
    return dict(channels=count, channel=path[1], antennas=antennas, frequencies=frequencies,
                sample_rates=rates, bandwidths=bandwidths, gains=gains, agc=agc, clocks=clocks,
                fields=fields, unavailable=errors, **groups)


def _value(value, kind):
    if kind == "bool":
        if str(value).lower() not in ("0","1","true","false"):
            raise ValueError("Booléen attendu")
        return str(value).lower() in ("1","true")
    if kind in ("int","float"):
        x = float(value)
        if not isfinite(x) or kind=="int" and not x.is_integer():
            raise ValueError("Nombre non valide")
        return int(x) if kind=="int" else x
    if not isinstance(value,str) or "\0" in value or "\n" in value or "\r" in value:
        raise ValueError("Texte invalide")
    return value


def _inside(x, span):
    lo, hi, step = span
    if not lo <= x <= hi:
        return False
    return not step or isclose(x-lo,round((x-lo)/step)*step,rel_tol=0,
                               abs_tol=max(step*1e-8,ulp(lo)+ulp(x)))


def validate(key, value, field):
    """Contrôler par plage et par pas, y compris les plages disjointes."""
    kind = field["type"]
    x = _value(value,kind)
    if key in ("center","bandwidth","fs") and x <= 0:
        raise ValueError(f"{field['name']} doit être positif")
    ranges = field.get("ranges",[])
    choices = field.get("options",[])
    if choices and x in [_value(v,kind) for v in choices]:
        return x
    if choices and (key not in ("fs","bandwidth") or not ranges):
        raise ValueError(f"{field['name']} · option non proposée")
    if ranges and not any(_inside(x,r) for r in ranges):
        raise ValueError(f"{field['name']} · hors plage ou pas non respecté")
    return x


def _attr(key, path, write=False):
    group, _, name = key.partition(".")
    if group in ("options","channel_options"):
        return ("writeSetting" if write else "readSetting"), (*(() if group=="options" else path),name)
    if group=="gains":
        return ("setGain" if write else "getGain"), (*path,name)
    return ("set" if write else "get")+PARTS[key], () if key=="clock" else path


def _kind(key):
    return "string" if key in ("clock","antenna") else "bool" if key=="agc" else "float"


def read_state(radio, path, caps, extra=()):
    result = {k:{} for k in GROUPS}
    fields = caps["fields"]
    for key in dict.fromkeys([*PARTS,*fields,*extra]):
        value = None
        if key != "ppm" or key in fields:
            try:
                name, args = _attr(key,path)
                raw = getattr(radio,name)(*args)
                value = _value(raw,fields.get(key,{}).get("type",_kind(key)))
                if key in ("antenna","clock") and not value:
                    value = None
            except ERRORS as error:
                caps["unavailable"][key] = str(error)
        put(result,key,value)
    return result


def configure(radio, path, requested, caps, *, live=False):
    """Valider le lot entier avant écriture. Une erreur pilote reste locale à sa clé."""
    fields = caps["fields"]
    changes = {}
    for key, value in items(requested):
        if key not in fields and (live or key not in PARTS or key=="ppm"):
            raise ValueError(f"Réglage non annoncé · {key}")
        field = fields.get(key,dict(name=key,type=_kind(key)))
        changes[key] = validate(key,value,field)
    manual = [k for k in changes if k=="gain" or k.startswith("gains.")]
    if manual and changes.get("agc"):
        raise ValueError("AGC incompatible avec un gain manuel")
    rejected = {}
    for key in sorted(changes,key=lambda k:list(PARTS).index(k) if k in PARTS else len(PARTS)):
        value = changes[key]
        try:
            if key in manual and caps["agc"] is not False:
                if _value(radio.getGainMode(*path),"bool"):
                    raise ValueError("Gain manuel bloqué par l’AGC")
            name, args = _attr(key,path,True)
            if name=="writeSetting":
                value = str(value).lower() if isinstance(value,bool) else str(value)
            getattr(radio,name)(*args,value)
        except ERRORS as error:
            rejected[key] = str(error)
    return rejected


def compare(requested, actual, rejected):
    read = dict(items(actual))
    rounded = {}
    for key, value in items(requested):
        if key in rejected:
            continue
        if read.get(key) is None:
            rejected[key] = "Valeur non relue"
        elif read[key] != value:
            if isinstance(read[key],(float,int)) and not isinstance(read[key],bool):
                rounded[key] = read[key]
            else:
                rejected[key] = f"Relu {read[key]}"
    return rounded


class RadioLink:
    """Boîte aux lettres à usage unique, bornée à une commande non acquittée."""
    def __init__(self):
        self._lock = Lock()
        self._commands = Queue(maxsize=1)
        self._acks = Queue(maxsize=2)
        self._session = None
        self._revision = 0
        self._pending = False
        self._closed = False

    def bind(self, session):
        with self._lock:
            if self._closed or self._session is not None:
                raise RuntimeError("Liaison SDR déjà utilisée")
            self._session = session

    def submit(self, changes, *, keep_sky=None,auto_center=False):
        if not isinstance(changes,dict):
            raise ValueError("Commande SDR invalide")
        with self._lock:
            if self._session is None or self._closed:
                raise RuntimeError("Aucun flux SoapySDR actif")
            if self._pending:
                raise RuntimeError("Réglage précédent en attente")
            self._revision += 1
            # La décision de conserver la RF appartient à ce geste uniquement.
            self._commands.put_nowait((self._revision,deepcopy(changes),keep_sky,auto_center))
            self._pending = True
            return self._revision

    def take(self,*,with_policy=False):
        try:
            item=self._commands.get_nowait()
            return item if with_policy else item[:2]
        except Empty:
            return None

    def publish(self, **ack):
        self._acks.put_nowait(dict(session=self._session,**deepcopy(ack)))

    def poll(self):
        acks = []
        with self._lock:
            while not self._acks.empty():
                ack = self._acks.get_nowait()
                if ack["revision"] == self._revision:
                    self._pending = False
                acks.append(ack)
        return acks

    def close(self):
        with self._lock:
            self._closed = True


def measured(radio, path):
    caps = capabilities(radio, path)
    actual = read_state(radio, path, caps)
    if not actual["fs"] or actual["fs"] <= 0 or actual["center"] is None:
        raise ValueError("Lecture du débit et du centre réels indispensable")
    return caps, actual


def update(radio, path, command, caps, old, epoch, first):
    """Commande à la frontière suivante. Aucune réouverture implicite."""
    revision, patch = command
    ack = dict(revision=revision, requested=patch, effective=old, capabilities=caps,
               rejected={}, rounded={}, restart=False, changed=False, first=first,
               epoch=epoch, error="")
    previous = dict(items(old))
    changes = {}
    try:
        for key, value in items(patch):
            if key not in caps["fields"]:
                raise ValueError(f"Réglage non annoncé · {key}")
            x = validate(key,value,caps["fields"][key])
            if x != previous.get(key):
                put(changes,key,x)
        if ("gain" in changes or "gains" in changes) and caps.get("agc") is not False:
            if changes.get("agc",old.get("agc")) is not False:
                raise ValueError("Gain manuel bloqué par l’AGC ou son état inconnu")
        if "fs" in changes or "clock" in changes:
            ack.update(restart=True,error="Débit ou horloge · réouverture requise")
            return ack
        rejected = configure(radio,path,changes,caps,live=True)
    except ERRORS as error:
        ack.update(error=str(error),rejected={"commande":str(error)})
        return ack
    # Une relecture impossible du centre ou du débit interdit de livrer des IQ ambigus.
    try:
        capabilities_now, actual = measured(radio,path)
    except ERRORS as error:
        ack.update(error=str(error),rejected={"lecture":str(error)},effective={},fatal=True)
        return ack
    applied = set(dict(items(changes))) - set(rejected)
    rounded = compare(patch,actual,rejected)
    unknown = any(k in rejected for k in applied)
    restart = bool(rejected) and not any(g in patch for g in ("options","channel_options"))
    ack.update(capabilities=capabilities_now,effective=actual,rejected=rejected,rounded=rounded,
               changed=actual!=old or unknown,restart=restart,
               error=" · ".join(f"{key} : {value}" for key,value in rejected.items()))
    return ack
