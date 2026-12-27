"""Contrôle local de la référence et des politiques. Aucun accès réseau."""
from hashlib import sha256
from pathlib import Path
import csv
import importlib.metadata
import importlib.util
import json
import platform
import shutil
import struct
import subprocess
import sys
import yaml

BASE="02fc7aba8dd724f169ff02a31a754c583447d7ee"
ROOT=Path(__file__).resolve().parents[1]
UPDATES={"docs/codex/SR_LOTS.yaml","docs/codex/SR_PASSES.yaml","docs/work/CURRENT_STATE.md"}


def original(name):
    return subprocess.check_output(["git","show",BASE+":"+name],cwd=ROOT)


def main():
    report={"base":BASE,"path":str(ROOT),"python":platform.python_version(),
            "bits":struct.calcsize("P")*8,"os":platform.platform(),"free_bytes":shutil.disk_usage(ROOT).free,
            "versions":{k:importlib.metadata.version(k) for k in
                ("numpy","scipy","pyqt5","pyqtgraph","pytest","psutil","pyyaml")},
            "SoapySDR":importlib.util.find_spec("SoapySDR") is not None}
    # Chargement et vérification des symboles de l'ABI, sans énumérer les périphériques.
    from deepspace.soapy_native import library
    try:
        native=library()
        report["soapy_native"]=dict(loaded=True,abi=native.SoapySDR_getABIVersion().decode(),
            version=native.SoapySDR_getLibVersion().decode(),device_opened=False)
    except (RuntimeError,OSError,AttributeError) as exc:
        report["soapy_native"]=dict(loaded=False,error=str(exc),device_opened=False)
    assert sys.version_info[:2]==(3,12) and report["bits"]==64
    use_git=bool(shutil.which("git") and (ROOT/".git").exists())
    manifest="docs/verification/SHA256SUMS.txt"
    if use_git:
        assert original(manifest)==(ROOT/manifest).read_bytes()
    checks={}
    for line in (ROOT/manifest).read_text().splitlines():
        expected,name=line.split("  ")
        actual=sha256((ROOT/name).read_bytes()).hexdigest()
        changed=actual!=expected
        assert not changed or name in UPDATES,name
        if use_git:
            assert sha256(original(name)).hexdigest()==expected,name
        checks[name]=dict(base=expected,actual=actual,updated=changed)
    assert len(checks)==20
    assert "PRD v1.0" in (ROOT/"docs/product/PRD.md").read_text(encoding="utf-8")
    report.update(checks=checks,git_reference_verified=use_git)
    with (ROOT/"docs/verification/MATRICE.csv").open(encoding="utf-8-sig") as file:
        matrix=list(csv.DictReader(file,delimiter=";"))
    assert len({r["ID"] for r in matrix})==len(matrix)==73
    for name in ("SR_LOTS","SR_PASSES"):
        filename=f"docs/codex/{name}.yaml"
        current=yaml.safe_load((ROOT/filename).read_text(encoding="utf-8"))
        before=yaml.safe_load(original(filename)) if use_git else None
        if name=="SR_LOTS":
            assert not current["autonomy_run"]["enabled"]
            assert current["autonomy_policy"]==dict(max_lots_per_session=3,
                max_repair_attempts_per_lot=2, stop_on_gate_failure=True)
            lots=current["lots"]
            assert len(lots)==3
            for i,lot in enumerate(lots):
                assert set(lot["validated_request_ids"])=={r["ID"] for r in matrix if r["Lot"]==lot["lot_id"]}
                assert len(lot["validated_request_ids"])==[30,17,12][i]
                assert lot["design_evidence"]["code_read_required"]
                for path in lot["design_evidence"]["confirmed_files_read"]:
                    assert (ROOT/path).is_file()
                if before:
                    for key in ["depends_on","validated_request_ids","stop_conditions","acceptance_criteria",
                                "verification_commands","required_sources"]:
                        assert lot[key]==before["lots"][i][key],key
            report["lots"]={l["lot_id"]:len(l["validated_request_ids"]) for l in lots}
        else:
            assert len(current["passes"])==1
            single=current["passes"][0]
            assert single["pass_id"]=="DSP-PASS-001" and single["lots"]==list(report["lots"])
            if before:
                assert current["pass_policy"]==before["pass_policy"]
                for key in ("preflight","e2e_strategy","stop_on"):
                    assert single[key]==before["passes"][0][key]
    print(json.dumps(report,indent=2,ensure_ascii=False))


if __name__=="__main__":
    main()
