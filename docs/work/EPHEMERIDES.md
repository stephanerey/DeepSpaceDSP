# PS01 · Prédiction apparente d’un pulsar au site

## Choisir le repère

Dans **Mesures**, ouvrir **Replier la sélection A** ou **Replier un fichier SIGPROC**. Deux modes sont disponibles.

- **Période apparente · phase relative** utilise une période en secondes et une mesure de dispersion en pc·cm⁻³. La phase zéro est conventionnelle à l’origine du temps relatif de la série. Ce mode convient aux données sans date qualifiée.
- **Catalogue…** charge des prédictions déjà calculées au site. Sélectionner la source, puis vérifier le site et le domaine de validité sur la capture. Laisser le champ du site vide si le fichier compagnon contient déjà son identifiant. Un site saisi manuellement doit correspondre aux métadonnées et au modèle. Une valeur contradictoire interrompt le calcul.

Un fichier SIGPROC externe peut porter un MJD sans indication suffisante sur l’horloge. Cocher la confirmation UTC uniquement après avoir vérifié que cette date correspond bien au **centre de la première puissance** dans l’échelle UTC du site. Une date manquante reste absente. La provenance du site et de la confirmation est conservée. Le module refuse les données déjà corrigées vers le barycentre ou le pulsar.

## Reproduire le contrôle local

Le [catalogue synthétique](pulsar-simulation.json) désigne le site fictif `SIM-PS01`. Ses valeurs servent exclusivement aux données déclarées simulées. Elles ne décrivent aucune station ni aucun pulsar réel. Le scénario utilise 32 s de puissances à 1 024 lignes/s sur deux canaux à 1 500 et 1 300 MHz, 256 périodes nominales de 125 ms et 32 cases de phase.

Depuis la racine du dépôt, ces commandes créent une paire de fichiers de démonstration dans le dossier `output` sans écraser un fichier existant. Garder les deux fichiers ensemble.

```powershell
@'
from pathlib import Path
import runpy
from deepspace.filterbank import write_fil

Path("output").mkdir(exist_ok=True)
data = runpy.run_path("tests/astro/test_ephemeris.py")["injection"]()
write_fil("output/SIM-PS01.fil", data)
'@ | .\.venv\Scripts\python.exe -
```

Ouvrir `output/SIM-PS01.fil`, charger `docs/work/pulsar-simulation.json`, choisir 32 cases et 8 sous-intégrations. Le compagnon contient déjà l’identifiant du site fictif et la qualification de l’horloge simulée. La date du premier centre vaut 61 000,25 MJD UTC. La première phase vaut 0,25 tour. Le profil culmine à la case 12 en comptant depuis zéro. Les deux moitiés et les deux canaux rendent la même case.

Pour contrôler ou automatiser ce calcul en Python, les fonctions [de chargement](../../deepspace/ephemeris.py) renvoient le modèle et les métadonnées nécessaires au [repliement](../../deepspace/pulsar.py).

```python
from deepspace.ephemeris import load_catalog, prepare
from deepspace.filterbank import read_fil
from deepspace.folding import analyse

catalog = load_catalog("docs/work/pulsar-simulation.json")
series = read_fil("output/SIM-PS01.fil")
series, model, info = prepare(series, catalog["SIM-PS01"])
arrays, report = analyse(series, model, info=info, bins=32, subints=8)
print(report["qualification"], report["peak_bin"])
```

## Préparer un catalogue de site

Le format local `pulsar/1.0` est un objet JSON avec les clés `schema` et `entries`. Chaque entrée décrit une seule prédiction apparente. Une liste vide, un nom en double, un champ manquant, une unité inconnue ou une clé dupliquée entraînent un refus.

| Champ | Convention |
| --- | --- |
| `name`, `site` | Nom unique dans ce catalogue et identifiant exact du site de prédiction. Le site d’observation provient de la capture ou de l’opérateur. |
| `ra_deg`, `dec_deg` | Coordonnées ICRS de la source en degrés. Ascension droite dans [0, 360[, déclinaison entre −90 et +90 inclus. |
| `frame`, `time_scale` | `topocentric` et `UTC`. Fournir une **prédiction apparente au site** incluant déjà les effets du mouvement de la Terre. Aucune conversion barycentrique supplémentaire. |
| `epoch_mjd`, `valid_mjd` | Époque de référence du modèle et deux bornes MJD UTC, début inclus, fin exclue. |
| `period_s`, `pdot` | Période apparente à l’époque de référence, en secondes, et dérivée en s/s. La période doit rester positive sur tout le domaine. |
| `phase0`, `phase_reference_mhz` | Origine de phase en tours dans [0, 1[ à l’époque de référence et fréquence d’arrivée correspondante en MHz, strictement positive. |
| `dm` | Mesure de dispersion en pc·cm⁻³, positive ou nulle. |
| `provenance`, `synthetic` | Origine et révision de la prédiction, puis indicateur booléen de simulation. Le rapport ajoute l’empreinte SHA-256 du catalogue. |

## Temps, phase et limites

Le calcul utilise une période linéaire en temps apparent. Avec `u` secondes depuis l’époque du modèle, la période vaut `P₀ + Ṗu`. L’incrément de phase est l’intégrale de son inverse, soit `log1p(Ṗu / P₀) / Ṗ`, ou `u / P₀` si la dérivée est nulle. Pour chaque bloc, les indices des lignes de puissance restent rattachés au premier centre daté. Le temps relatif initial n’est jamais ajouté à un MJD qui le contient déjà.

Selon le [chapitre 17 du PRD](../product/PRD.md), la dédispersion aligne les canaux sur le plus haut centre de fréquence. La phase est donc évaluée à l’instant de réception moins `4 148,808 × DM × (1/f_haut² − 1/f_réf²)` secondes, en MHz. Ce décalage d’origine s’applique une seule fois à la prédiction. Il est commun aux profils bruts et dédispersés. Les instants de réception et ceux ramenés à la référence, avec la marge d’incertitude UTC fournie, doivent rester dans la période de validité.

Le rapport distingue la période à l’époque, les périodes et phases aux premier et dernier centres, la résolution numérique du MJD et l’incertitude d’horloge fournie. `timing_error_turns` divise cette dernière par la plus petite période aux deux extrémités. Si l’incertitude est inconnue, ce champ vaut `null`. L’écart numérique de la quadrature ne mesure ni cette incertitude ni celle de l’éphéméride. Aucune correction de temps relativiste, de saut de seconde ou de délai instrumental n’est modélisée. Il faut une prédiction adaptée à la durée, à la référence fréquentielle et à la station.

## Vérifications

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/astro/test_ephemeris.py tests/astro/test_pulsar.py::test_model_validity tests/astro/test_pulsar.py::test_dedispersion_edges_and_refinement
```

[Contrôles PS01](../../tests/astro/test_ephemeris.py) et deux contrôles existants, **30 réussites en 0,57 s**. La [preuve numérique](../../proof/ps01.json) rapporte une différence maximale de 9,10 × 10⁻¹³ tour avec une quadrature indépendante à six dates entre −1 000 et +1 000 s de l’époque. Le test de changement de référence à 1 300 MHz retrouve la case 16 attendue. Une écriture et une relecture SIGPROC avec compagnon conservent le site, la phase et les pics. Les refus couvrent notamment une station divergente, une époque expirée pendant la série, une origine de phase absente, une source réelle avec modèle synthétique et une période barycentrique. La vérification sur station reste à réaliser.
