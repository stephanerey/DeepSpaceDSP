# DeepSpaceDSP

**Spécification produit v1.0 · 26 décembre 2026 · F6KAR**

DeepSpaceDSP est un projet de réception et de mesure des signaux radio faibles. L’objectif est de retrouver une porteuse de sonde invisible sur une FFT instantanée, de suivre sa dérive Doppler et de vérifier le résultat sur des données indépendantes. Les mêmes acquisitions IQ serviront à la radioastronomie et à l’étude des échos lunaires.

**État du projet** — Ce dépôt contient les spécifications, des exemples IQ et les références numériques de la recette. Le développement de l’application n’a pas démarré.

## Lire la spécification

- [PRD complet en PDF, 36 pages](output/pdf/DeepSpaceDSP_PRD_v1.0.pdf) avec sommaire cliquable, simulation de deux heures et illustration des vues A/B
- [PRD en Markdown](docs/product/PRD.md) et [index du dossier](docs/START_HERE.md)
- [Inventaire détaillé](docs/specs/FONCTIONNALITES.md) et [matrice CSV des 73 fonctions](docs/verification/MATRICE.csv)
- [Protocole des 12 essais de recette](docs/verification/ACCEPTANCE.md) et [état du projet](docs/work/CURRENT_STATE.md)

## Première passe proposée

| Lot | Résultat visé | Fonctions | Essais |
|---|---|---:|---|
| DSP-RX-001 | Acquérir les IQ, relier les deux vues spectre et waterfall, enregistrer et rejouer une session | 30 | AC01 à AC04 |
| DSP-DSN-002 | Compenser la dérive, intégrer une porteuse faible et évaluer les fausses alarmes | 17 | AC05 à AC08 |
| DSP-ASTRO-003 | Mesurer le continuum, les transits, la raie H I, les échos EME et replier les pulsars connus | 12 | AC09 à AC12 |

La première passe retient 59 fonctions. Les 14 autres restent en réserve. La base technique prévue associe Python 3.12, NumPy, SciPy, PyQt5 et PyQtGraph sous Windows, avec SoapySDR ou SDRBridge pour la réception et Antrack pour le suivi.

## Examiner les données

Le [cas IQ de contrôle](docs/examples/LECTURE.md) contient 4 000 paires complexes au format SigMF. Il permet de contrôler le signe du mélangeur, les indices et la puissance d’une raie à +500 Hz.

Les simulations de [détection sur deux heures](docs/verification/REFERENCE_DSN.json) et de [fausses alarmes sur 330 hypothèses](docs/verification/REFERENCE_AC07.json) servent de références pour la future implémentation. Elles ne démontrent aucune réception de Voyager en station.

Le [manifeste SHA-256](docs/verification/SHA256SUMS.txt) couvre les 20 autres fichiers du dossier `docs` à la publication de la v1.0. Pour les vérifier depuis la racine d’une copie locale de cette version sous PowerShell, exécuter le bloc suivant.

```powershell
$ErrorActionPreference = 'Stop'
$entries = Get-Content -LiteralPath 'docs/verification/SHA256SUMS.txt'
foreach ($entry in $entries) {
    $expected, $path = $entry -split '  ', 2
    $actual = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
    if ($actual -ne $expected) { throw "Empreinte différente pour $path" }
}
Write-Output "$($entries.Count) fichiers vérifiés."
```

## Préparer le développement

Le [prompt Codex](DeepSpaceDSP_Prompt_Codex.md), le [registre des lots](docs/codex/SR_LOTS.yaml) et le [registre des passes](docs/codex/SR_PASSES.yaml) décrivent la mission envisagée. La publication de la documentation ne lance aucune exécution.
