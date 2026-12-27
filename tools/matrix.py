"""Rapprochement de la matrice v1.0, des registres et des preuves locales."""
import csv
from collections import Counter
import hashlib
from pathlib import Path
import yaml

ROOT=Path(__file__).resolve().parents[1]
# Un résultat réussi porte uniquement sur le contrôle indiqué, dans le milieu précisé.
EVIDENCE="""A01|partiel|rx/soapy_native|SoapySDR 0.8, tests de refus sur double. Flux réel à 200 MHz, 5 372 640 IQ CF32 relus et contrôlés. Voir proof/diagnostic_8c.json. Horodatage et erreurs matérielles à qualifier.
A02|réussi|rx/products|SDBU v2 en CS16 et CF32, API native sur sockets TCP et UDP de boucle locale. Serveur simulé, aucun ordre RF.
A03|réussi|rx/chain|Simulateur et relecture, IQ et cumul identiques. Voir aussi test_narrow.
A04|réussi|rx/signal|Ordre AC02, trou de 1 000, doublon, retard, calibration et nouvelle époque.
A06|réussi|rx/tracking|Pointing v1 documenté, erreur, âge, changement de cible, coupure, associations et relecture. Serveur déployé à vérifier.
A07|réussi|rx/tracking|Expiration à 4 224, reprise sur nouvelle cible à 5 632, voies A et F intactes. Voir proof/rx_tracking.json.
A08|réussi|rx/adapters|Fréquence datée, substitution manuelle et origine conservée dans le catalogue.
A09|réussi|rx/products|Avec et sans ReferenceEvent, phase et stabilité inconnues, aucune inférence UTC à partir du verrouillage.
F01|réussi|rx/signal|Deux OL, inversion, translation amont et deux signes de pente contrôlés.
F02|réussi|rx/tracking|Enveloppe de fréquence, pente, erreur OL et datation en bins, sortie et conseil sans ordre RF. OL réel à mesurer.
F03|réussi|rx/tracking|Modes manuel, pente, UTC et renouvellement continu Antrack. Référence monobloc et relecture vérifiées.
V01|réussi|rx/views|Entrée A, zéro et sélection mobile. Capture proof/observation.png.
V02|réussi|rx/axes|Résidu ou axe RF de B, fréquence au milieu de chaque ligne et inversion de la sélection, extraction fixe, corrigée et cumul.
V03|réussi|rx/views|N, fenêtre, recouvrement, cadence et remplissage. Contrôle physique complémentaire AC06.
V04|réussi|rx/views|Traces, référence, écart et persistance indépendants du calcul.
V05|réussi|rx/axes|Palettes et historique, UTC qualifiée franchissant minuit, secondes relatives, ruptures et segmentation.
V06|réussi|rx/views|Gel exact, marqueurs et puissance de bande sur la dernière FFT originale.
V08|réussi|rx/interop|Retour aux indices A, annotations, exports et reprise sur une capture close. Absence des IQ signalée, journal encore accessible.
I01|réussi|rx/products|A, F filtrée fixe, B corrigée et spectres simultanés, puissance, coût disque, lectures et empreintes. Voir proof/rx.txt.
I02|réussi|rx/interop|Interopérabilité avec libsndfile et sigmf-python sur fixtures tierces, un WAV local compatible SDR++ relu. Tests applicatifs natifs en attente.
I03|réussi|rx/storage|Rotation et récupération de la dernière partie close. Queue et disque plein simulés.
I04|réussi|rx/storage|Contexte figé, événements et changements de télémétrie relus.
I05|réussi|rx/storage|Lecture, pause, saut et boucle sur deux parties, réinitialisation de génération.
D01|réussi|rx/products|Déséquilibre et DC injectés, cible à zéro protégée, anti-DC dans le conseil RF et masques dans la branche de recherche.
D02|réussi|rx/signal|FIR à trois étages, oracle de convolution, tons de repliement et retard. Facteur entier.
D03|réussi|rx/narrow|3 600 FFT en 100 fichiers et lecture bornée. Également test_chain et test_integration.
E01|réussi|rx/axes|Deux docks détachés et retour à un écran sur bureau simulé, icône et état Qt. Pas de débranchement matériel.
E02|réussi|rx/views|Profils versionnés RF, DSP, apparence. Restauration dans tests/test_pass.py.
E03|partiel|rx/chain|Budget tenu en simulation de 30 s, tracés sans remplissage. Profil rempli trop lent. Épreuve de huit heures exclue par consigne utilisateur.
E04|réussi|rx/storage|Export JSON, CSV, NPZ et capture liée dans tests/test_pass.py.
F04|réussi|dsn/search|Carte résiduelle signée, grille et maxima. Voir proof/carte.png.
V07|réussi|dsn/candidate|IQ communs, FFT identiques, témoins et différence linéaire.
I06|réussi|dsn/integration|Reprise et deux configurations liées, poids conservés.
D04|réussi|dsn/integration|Qualité par tronçon, poids, exclusions et retour au calcul initial.
D05|réussi|dsn/integration|Glissante, exponentielle et cumulative, masques et covariance pour bruit blanc.
D06|réussi|dsn/integration|Deux heures, convergence, restauration et 3 600 FFT uniques.
D07|réussi|dsn/reference|Aucune acquisition de pic requise. Maximum à zéro dans les deux moitiés.
D08|réussi|dsn/search|Association par fréquence prédite, ambiguïté au croisement et perte.
D09|réussi|dsn/ac07|Maximum global et score local distingués. Unités et estimation dans test_search.
D10|réussi|dsn/search|Masque impulsion et raie fixe, protection du zéro et copie intacte.
D11|réussi|dsn/search|Qualification indépendante du profil multirésolution borné. Voir proof/d11.json.
D13|partiel|dsn/recovery|Injection sur copies, données intègres et témoins disjoints. Fond coloré simulé, 49/10 000. Absence d’IQ réels de ciel froid vérifiés.
C01|réussi|dsn/search|Réplique complexe et FFT sur trois fenêtres.
C02|réussi|dsn/search|Décalages sur spectres masqués et ambiguïté périodique.
M01|réussi|dsn/candidate|Fiche et témoins relus, retour aux IQ et captures Qt.
M02|réussi|dsn/controls|Témoin OFF indépendant, même poids, demi-sélection réservée, refus des copies, ambiguïté et repères RF/FI. Aucun pointage réel.
M03|réussi|dsn/history|Neuf tableaux et cinq événements identiques après reprise, pertes, gains et pointage. Datation ambiguë signalée.
M04|réussi|astro/continuum|ON–OFF–ON, masques, rapport, dispersion et refus de configurations incompatibles.
M05|réussi|astro/continuum|Étalonnage en domaine, retour au relatif hors profil.
M06|réussi|astro/continuum|Dispersion et variance d’Allan, bruit stationnaire, dérive et trous.
M07|réussi|astro/continuum|Charges synthétiques, températures et rapport dégénéré.
M08|réussi|astro/spectroscopy|H I, fréquence et vitesse radio, repère explicite. Conversion non fournie refusée.
M09|réussi|astro/echo_cycles|Cycles Echo documentés, largeur, énergie et dynamique simulées. Retard absent sans repères qualifiés. Aucun essai EME de station.
M10|réussi|astro/continuum|Carte, incertitude, cellule vide et alignement temporel.
PS01|réussi|astro/ephemeris|Catalogue, période apparente et phase au site synthétique. Données périmées, horloges incompatibles et double correction refusées.
PS02|réussi|astro/filterbank|Puissances, horodatage et masques, fichiers SIGPROC croisés en 8, 16 et 32 bits. Voir proof/filterbank_control.json.
PS03|réussi|astro/pulsar|Retards intercanaux et profil non corrigé conservé.
PS04|réussi|astro/pulsar|4 096 périodes, deux moitiés et contrôle à +5 µs.
PS05|réussi|astro/folding_workflow|Contrôles des profils, séries disjointes, retard, masques et témoins. Confirmation locale sur 4 096 tours par sigpyproc. Comparaison PRESTO/DSPSR ouverte."""


def build():
    records={key:(state,link,detail) for key,state,link,detail in
             (line.split("|") for line in EVIDENCE.splitlines())}
    docs=ROOT/"docs"
    with (docs/"verification/MATRICE.csv").open(encoding="utf-8-sig") as file:
        matrix=list(csv.DictReader(file,delimiter=";"))
    lots=yaml.safe_load((docs/"codex/SR_LOTS.yaml").read_text(encoding="utf-8"))["lots"]
    ids=[k for lot in lots for k in lot["validated_request_ids"]]
    assert len(set(ids))==len(ids)==len(records)==59 and len(matrix)==73
    assert set(records)==set(ids)
    assert [len(l["validated_request_ids"]) for l in lots]==[30,17,12]
    changes=[]
    for line in (docs/"verification/SHA256SUMS.txt").read_text().splitlines():
        digest,name=line.split("  ")
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:
            changes.append(name)
    assert set(changes)=={"docs/codex/SR_LOTS.yaml","docs/codex/SR_PASSES.yaml","docs/work/CURRENT_STATE.md"}
    with (ROOT/"proof/fonctions.csv").open("w",encoding="utf-8-sig",newline="") as file:
        writer=csv.writer(file,delimiter=";")
        writer.writerow(["ID","Lot","Fonction","AC","État local","Environnement","Preuve","Portée et reprise"])
        for row in matrix:
            key=row["ID"]
            if key not in records:
                assert row["Lot"]=="Réserve"
                continue
            assert key in next(l for l in lots if l["lot_id"]==row["Lot"])["validated_request_ids"]
            state,link,detail=records[key]
            folder,stem=link.split("/")
            test=f"tests/{folder}/test_{stem}.py"
            assert (ROOT/test).exists(),test
            writer.writerow([key,row["Lot"],row["Fonction"],row["Contrôle principal"],state,
                             "Windows 64 bits, Python 3.12.8, "+{
                                 "I02":"fixtures tierces et WAV local",
                                 "PS02":"simulation et échanges avec sigpyproc",
                                 "A01":"DLL, pilote simulé et capture réelle de 2,68632 s",
                                 "E01":"Qt, écrans simulés",
                                 "M09":"journal documenté et cycles simulés",
                                 "PS05":"simulation, double calcul local et sigpyproc"
                             }.get(key,"simulation"),test,detail])
    print("PRD v1.0 · 59/59 documentées · 14 en réserve",Counter(x[0] for x in records.values()))
    print("Écarts attendus avec la base SHA-256",changes)


if __name__=="__main__":
    build()
