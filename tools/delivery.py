"""Vérifications de livraison locale, sans publication. À exécuter à la racine du projet."""
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import unquote

PROOF=Path("proof")


def plain(item):
    return re.sub(r"\[([^]]+)\]\(([^)]+)\)",r"\1 (\2)",item).strip()


def acceptance():
    report=Path("docs/work/RECETTE.md").read_text(encoding="utf-8")
    rows=[list(map(plain,line[1:-1].split("|"))) for line in report.splitlines() if line.startswith("| AC")]
    assert len(rows)==12 and all(len(r)==4 for r in rows)
    checks=json.loads((PROOF/"rejeu_wav.json").read_text(encoding="utf-8-sig"))
    assert all(checks["checks"].values())
    with (PROOF/"acceptation.csv").open("w",encoding="utf-8-sig",newline="") as file:
        writer=csv.writer(file,delimiter=";")
        writer.writerow(["AC","PRD","Environnement","Commande du projet","Cas et tolérance","État","Observation et preuve"])
        for i,(ident,state,target,observed) in enumerate(rows,1):
            key,lot=ident.split()
            assert key==f"AC{i:02}"
            cmd=f"python -m pytest -q tests/{lot.lower()} --capture=tee-sys"
            writer.writerow([key,"1.0","Windows, simulation et fixtures",cmd,target,state,observed])
            data={
                "AC01":("check_replay","Deux tailles de bloc sur 68 060 000 paires, 68 FFT, écart L2 nul, indices, dates et axes identiques. Un seul WAV, sans rotation en 100 fichiers. proof/rejeu_wav.json"),
                "AC04":("check_interop","WAV local compatible SDR++ comparé intégralement à libsndfile. Un second RIFF hors format refusé. Origine radio non qualifiée. proof/interop.json"),
                "AC06":("check_replay","Parseval à 5,29 × 10⁻¹⁶ sur 68 fenêtres Hann. Pas de modèle de bruit de station. proof/rejeu_wav.json")
            }
            command,note=data.get(key,("","Capture du profil demandé non disponible"))
            writer.writerow([key,"1.0","WAV local, provenance radio non vérifiée",
                             f"python -m tools.{command} --wav <source>" if command else "",
                             target,"partiel" if command else "non exécuté",note])
            writer.writerow([key,"1.0","Station F6KAR","",target,"non exécuté","Aucun essai de station"])


def digest(name):
    with Path(name).open("rb") as file:
        h=sha256()
        while data:=file.read(1<<20):
            h.update(data)
        return h.hexdigest()


def manifest():
    out=PROOF/"livraison.sha256"
    files=subprocess.check_output(["git","ls-files","--cached","--others","--exclude-standard","-z"])
    names=sorted(set(files.decode().strip("\0").split("\0"))-{out.as_posix()})
    assert not any(name.startswith(("sessions/",".local/",".venv/")) for name in names)
    out.write_text("".join(f"{digest(name)}  {name}\n" for name in names),encoding="utf-8",newline="\n")
    for line in out.read_text(encoding="utf-8").splitlines():
        expected,name=line.split("  ",1)
        assert digest(name)==expected,name
    return len(names)


def verify():
    hashes=manifest()
    links=0
    for p in (Path("README.md"),*Path("docs/work").glob("*.md")):
        for link in re.findall(r"\[[^\]\n]*\]\(([^)\n]+)\)",p.read_text(encoding="utf-8")):
            target=unquote(link.split("#")[0])
            if target and not re.match(r"^\w+:",target):
                assert (p.parent/target).exists(),(p,target)
                links+=1
    for name,n in (("acceptation",36),("fonctions",59)):
        with (PROOF/(name+".csv")).open(encoding="utf-8-sig") as file:
            assert len(list(csv.DictReader(file,delimiter=";")))==n
    print(f"{hashes} fichiers vérifiés, {links} liens locaux, 36 lignes de recette et 59 fonctions.")


if __name__=="__main__":
    acceptance()
    verify()
