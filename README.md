# DeepSpaceDSP

Application Windows de réception et de mesure des signaux radio faibles. La [première passe](docs/work/CURRENT_STATE.md) du [PRD v1.0](docs/product/PRD.md) est implémentée localement. La recette locale a réussi sur les profils documentés. Le débit soutenu exige le profil graphique léger sur le banc de charge. La qualification de station et la validation formelle SR 4.1 restent ouvertes.

## Démarrer

**Premiers essais** · Ouvrir le [guide de test en dix minutes](docs/work/GUIDE_TEST.md), également disponible dans **Aide ?**. La [recette de la refonte du poste](docs/work/REFONTE_GUI.md) rassemble les essais G01 à G14 et leurs limites. La [marche à 200 MHz](proof/spectre_8c.png) est visible dans les IQ réels. Pour travailler le Doppler, lancer [Voyager1.cmd](Voyager1.cmd) en simulation ou choisir un extrait public dans [VoyagerATA.cmd](VoyagerATA.cmd). Les deux lancements sont expliqués dans la [fiche Voyager 1](docs/work/VOYAGER.md).

Sur ce poste, double-cliquer sur **[Simulation.cmd](Simulation.cmd)** ou lancer dans PowerShell

```powershell
Set-Location -LiteralPath 'E:\Radio\DeepSpaceDSP'
.\Simulation.cmd
```

Le projet possède son environnement `.venv`. Aucune connexion au récepteur ni à Antrack ne s’ouvre au démarrage. Choisir **Observation → Simulation** pour retrouver la loi de démonstration si les réglages restaurés sont différents. La porteuse dérive dans A et se stabilise au zéro de B. Pour enregistrer, rouvrir les IQ et tester une autre pente, suivre le [guide A/B](docs/work/DEMO.md).

![Poste à deux cadrans et deux résolutions, station simulée à 8,4 GHz](docs/work/gui/station-locale.png)

Dans **Outils → Analyses**, ouvrir la simulation DSN de deux heures ou rechercher une porteuse sur une sélection. Dans **Outils → Mesures**, ouvrir les démonstrations de continuum, de spectroscopie ou de pulsar. Les [résultats AC01 à AC12](docs/work/RECETTE.md), [59 fonctions](proof/fonctions.csv) et [preuves](proof) indiquent les périmètres effectivement vérifiés.

## Environnement et PyCharm

Pour recréer l’environnement dans une copie sans `.venv`, utiliser Python 3.12 64 bits. La référence de simulation est Python 3.12.8 et NumPy 2.1.3.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\Simulation.cmd
```

Dans PyCharm, ouvrir le dossier contenant ce README. Choisir l’interpréteur existant `.venv\Scripts\python.exe`, le script [main.py](main.py), le dossier du projet comme répertoire de travail et l’argument facultatif `--simulation`. Pour ouvrir directement une session, passer `--session "chemin\session.json"`. Les sessions et profils locaux sont dans `sessions` et `.local`. Le pilote SoapySDR est facultatif. En réception directe, le projet cherche la liaison Python correspondante puis, à défaut, la [bibliothèque native PothosSDR x64, ABI 0.8](docs/work/SOURCES.md). Le flux SoapySDR de ce poste a fourni une [capture de contrôle de 2,68632 s](proof/diagnostic_8c.json).

## Reproduire les essais

Depuis la racine, dans PowerShell

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m tools.preflight
& $python -m pytest -q tests/rx
& $python -m pytest -q tests/dsn
& $python -m pytest -q tests/astro
& $python -m pytest -q tests/test_pass.py
& $python -m pytest -q
```

La commande finale inclut les quatre groupes. Les simulations lourdes sont recalculées et certains fichiers dans `proof` sont régénérés. Pour reproduire les tableaux de démonstration ou les captures seuls, consulter le [rapport](docs/work/RECETTE.md). Les mesures numériques sont lisibles avec NumPy, option `allow_pickle=False`.

## Documentation

- [Entrée du dossier d’origine](docs/START_HERE.md), [PRD en PDF](output/pdf/DeepSpaceDSP_PRD_v1.0.pdf), [fiches des 73 fonctions](docs/specs/FONCTIONNALITES.md), [matrice source](docs/verification/MATRICE.csv), [acceptation](docs/verification/ACCEPTANCE.md).
- [Sources et protocoles](docs/work/SOURCES.md), [stockage et formats](docs/work/STOCKAGE.md), [vues](docs/work/VUES.md), [cas SigMF à +500 Hz](docs/examples/LECTURE.md).
- [Recherche](docs/work/RECHERCHE.md), [intégration](docs/work/INTEGRATION.md), [fausses alarmes](docs/work/AC07.md), [continuum](docs/work/CONTINUUM.md), [spectroscopie et échos](docs/work/SPECTRO.md), [pulsars](docs/work/PULSAR.md).
- [Mission](DeepSpaceDSP_Prompt_Codex.md), [lots](docs/codex/SR_LOTS.yaml), [passe](docs/codex/SR_PASSES.yaml). Le [manifeste initial](docs/verification/SHA256SUMS.txt) est conservé. Après démarrage, seuls les deux registres et l’état courant diffèrent parmi ses 20 entrées. Le contrôle `tools.preflight` compare aussi la référence Git locale quand elle est disponible.
