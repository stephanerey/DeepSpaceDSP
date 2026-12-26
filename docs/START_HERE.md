# DeepSpaceDSP · Point d’entrée

**PRD 1.0 · 26 décembre 2026 · Revue documentaire avant mise en œuvre**

Commencer par le [PRD complet](product/PRD.md). Pour reprendre un travail, consulter aussi [l’état du projet](work/CURRENT_STATE.md). La simple ouverture de ces documents ne lance aucune réalisation.

| Besoin | Document |
|---|---|
| Arbitrer une question de produit ou de traitement | [Spécification complète et critères scientifiques](product/PRD.md) |
| Retrouver un identifiant ou son lot | [Fonctions détaillées](specs/FONCTIONNALITES.md) et [matrice CSV](verification/MATRICE.csv) |
| Examiner les formats et les exemples | [Exemple synthétique, manifeste et échanges](examples/LECTURE.md) |
| Préparer les essais | [AC01 à AC12](verification/ACCEPTANCE.md), [simulation DSN](verification/REFERENCE_DSN.json) et [fausses alarmes](verification/REFERENCE_AC07.json) |
| Comparer les solutions | [Références DSP et GUI](reference/LOGICIELS.md) |
| Vérifier le périmètre SR 4.1 | [Trois lots](codex/SR_LOTS.yaml) et [une passe](codex/SR_PASSES.yaml) |
| Vérifier la copie initiale | [Empreintes SHA-256](verification/SHA256SUMS.txt) des autres fichiers de docs, chemins relatifs à la racine du projet. Les registres évolueront après lancement. |

Le PRD fixe les comportements et la signification des mesures. Les fiches les détaillent. La matrice fournit une vue filtrable. Les versions YAML de tête sont celles des registres, indépendantes du numéro du PRD. Une simulation préparatoire ne constitue jamais une validation du logiciel.
