# DeepSpaceDSP · État de référence

**26 décembre 2026 · [PRD 1.0](../product/PRD.md) finalisé pour revue · Développement non lancé**

## Éléments disponibles

- 73 identifiants, dont 59 dans la passe et 14 en réserve. Les [trois lots](../codex/SR_LOTS.yaml) et [DSP-PASS-001](../codex/SR_PASSES.yaml) restent proposés. Autorisation autonome désactivée. Aucun lot réalisé.
- [Matrice](../verification/MATRICE.csv), [12 critères de recette](../verification/ACCEPTANCE.md), [exemple de session](../examples/LECTURE.md), [simulation DSN](../verification/REFERENCE_DSN.json) et [recherche sur 330 hypothèses](../verification/REFERENCE_AC07.json). Les simulations indépendantes caractérisent uniquement les scénarios décrits.
- Les documents v0.4 avaient été contrôlés avec des validateurs issus de SDRBridge. La v1.0 conserve leur structure et a fait l’objet de vérifications documentaires locales. Le pack SR 4.1 complet et ses validations formelles restent à qualifier. Les champs de preuve de lecture du code sont en attente.
- Environnement observé à la préparation, à revérifier lors de la réalisation. Python 3.12.8 64 bits, NumPy 2.1.3, SciPy 1.15.2, PyQt5 5.15.11, PyQtGraph 0.13.7 et pytest 8.4.2. Test graphique hors écran et FFT élémentaire possibles. SoapySDR et PyYAML non détectés dans cet interpréteur. Le produit ne dépend pas de cet environnement global.

## Prochaine action après décision de lancement

Vérifier d’abord le dossier actif et le périmètre documentaire. Prendre en charge DSP-RX-001, démonstration autonome puis adaptateurs. Exécuter les contrôles ciblés avant le lot dépendant, consigner les limites et regrouper la recette commune à la fin. Distinguer les résultats simulés, les IQ réels, la qualification en station et les contrôles SR. Aucun commit ni publication prévus.

Les paramètres instrumentaux à mesurer sont listés au chapitre 24. Les échanges d’origine sont décrits au chapitre 03. Ne jamais inventer un protocole, une garantie de temps ou une valeur de seuil globale.
