# AC11 · Raie H I et échos

**Réussi en simulation sur le profil du chapitre 23.** La raie corrigée est centrée à 1 420 395 751,77 Hz, exactement sur le canal injecté. Les deux échos ont des hauteurs dans un rapport de quatre et des intégrales égales à 1,08 × 10⁻⁸ près en relatif. La tolérance de recette est de 1 %.

## Reproduction

Depuis la racine du dépôt sous Windows 11, avec Python 3.12.8 64 bits et NumPy 2.1.3.

```powershell
.\.venv\Scripts\python.exe -m deepspace.spectroscopy
.\.venv\Scripts\python.exe -m pytest -q tests/astro/test_spectroscopy.py --capture=tee-sys
```

La première commande régénère le [rapport chiffré](../../proof/ac11.json) et les [tableaux NumPy](../../proof/ac11.npz). Le rapport conserve l’empreinte SHA-256 de l’archive. La seconde commande a exécuté cinq tests avec succès en 0,63 s. Le [module de calcul](../../deepspace/spectroscopy.py) fonctionne indépendamment de Qt. Les [tests](../../tests/astro/test_spectroscopy.py) couvrent aussi des IQ synthétisés, puis analysés par FFT sur la voie A avant le mélange des sondes, avec inversion de l’axe RF.

## M08 · Spectroscopie

La fréquence de repos est celle du PRD v1.0, chapitre 16, soit 1 420 405 751,77 Hz. Une autre fréquence requiert sa source. Le calcul conserve l’axe ciel d’origine. La convention radio donne v = 299 792,458 × (f₀ − f) / f₀ en km/s. À la fréquence de repos, v = 0. À −10 kHz, v = +2,110611 km/s.

L’entrée de `hi_line` attend des spectres linéaires mesurés sur la même grille, à gain compatible. Les masques commun, ON et OFF s’additionnent par union. Une valeur vraie exclut le canal. Le traitement ignore un OFF nul, négatif ou non fini. Le masque OFF doit signaler toute saturation ou pollution connue. Un gain ou une bande incompatibles doivent être déclarés avec `compatible=False`. L’excès relatif (ON − OFF) / OFF reste exploitable sans étalonnage absolu. Les canaux invalides sont représentés par NaN dans les tableaux et exclus des intégrales.

L’essai injecte une raie gaussienne de hauteur 0,02 et de largeur 5 000 Hz sur un fond spectral incliné, avec un pas de 100 Hz. Deux canaux OFF sont invalides. La bande de mesure s’étend à ±18 kHz du centre injecté. Les spectres bruts, les masques et les profils corrigés sont conservés. Une seconde réalisation ajoute aux deux spectres des fluctuations gaussiennes indépendantes d’écart-type relatif 0,00015. La graine commune aux essais AC11 est 2026122611.

| Cas | Centre (Hz) | Largeur à mi-hauteur (Hz) | Intégrale relative (Hz) |
|---|---:|---:|---:|
| Idéal | 1 420 395 751,77 | 5 000,00 | 106,447 |
| Avec bruit | 1 420 395 745,00 ± 19,09 | 4 994,45 ± 47,41 | 105,941 ± 0,502 |

L’erreur idéale de 0 Hz est inférieure à la tolérance d’un demi-bin, soit 50 Hz. Le référentiel est topocentrique lorsque la chaîne est connue. Le module accepte une correction externe de vitesse radio en km/s pour `barycentric` ou `LSRK` si la méthode, les coordonnées du site et de la cible, l’époque des coordonnées, l’instant UTC et le référentiel visé sont fournis. Le résultat conserve la vitesse topocentrique et le modèle. Aucun calcul d’éphémérides ou de correction de station n’est qualifié ici.

## M09 · Échos et énergie intégrée

Les deux profils gaussiens sont échantillonnés de −150 à +150 Hz par pas de 0,5 Hz. La bande centrale de ±100 Hz contient le signal. Les canaux latéraux servent de témoins. Le fond vaut 0,002 unité relative/Hz avant bruit. L’intégrale de la densité nette donne une puissance relative. La durée déclarée de 1 s permet de comparer les énergies. Sans durée, seule la puissance est produite.

| Écho | Largeur à mi-hauteur (Hz) | Centre (Hz) | Énergie relative sur 1 s |
|---|---:|---:|---:|
| Étroit idéal | 10,00 | 0 | 1,00000 |
| Large idéal | 40,00 | 0 | 1,00000 |
| Étroit avec bruit | 10,011 ± 0,020 | −0,004 ± 0,008 | 1,00010 ± 0,00258 |
| Large avec bruit | 39,880 ± 0,197 | −0,128 ± 0,075 | 1,00258 ± 0,00254 |

Le modèle optionnel indique les sites, la convention Doppler et le trajet aller simple, monostatique ou bistatique. Sans prédiction, la fréquence mesurée reste dans le repère observé. Sans référence émise, le retard reste absent. Pour deux repères temporels fournis par un instrument externe, `echo` calcule leur différence seulement si la forme d’onde est identifiée, les deux dates UTC connues, les horloges déclarées alignées et l’incertitude instrumentale renseignée. Aucune corrélation générale à une forme d’onde, en réserve C04, n’est lancée.

## Incertitudes et absences

Le programme ajuste un fond affine sur les deux bandes témoins. La somme des bins nets multipliée par le pas conserve le signe, sans combler les lacunes. La largeur utilise les deux passages à mi-hauteur interpolés linéairement de part et d’autre du maximum. Le centre est leur milieu. Une lacune empêchant de mesurer un flanc laisse la largeur indisponible et le bin du pic positif sert alors de position indicative.

Les incertitudes à un écart-type propagent la dispersion résiduelle des témoins, avec la covariance du fond affine. Les calculs supposent des canaux indépendants de variance comparable. Les erreurs des largeurs et des centres sont linéarisées à pic et flancs identifiés. Elles n’incluent ni la sélection d’un faux pic, ni la covariance d’une fenêtre apodisée, ni une erreur d’oscillateur ou d’étalonnage. Elles restent indicatives pour des données réelles tant que ces termes n’ont pas été qualifiés.

## Import de résultats WSJT-X

`import_wsjt(path, utc_date, *, iq_reference=None)` lit les lignes de cycles copiées depuis la fenêtre principale Echo. Les colonnes et les unités proviennent de la [description officielle du mode Echo de WSJT-X 2.6.0, pages 2 et 3](https://wsjt.sourceforge.io/Echo_Mode_in_WSJT-X_2.6.0.pdf). Elles ont aussi été contrôlées dans le manuel local `C:\WSJT\wsjtx\share\doc\wsjtx\wsjtx-main-3.0.2.html`, section Echo. Le test reprend la première ligne de l’illustration « Echo 144 MHz » du manuel installé. Le jour 2000-01-01 y sert uniquement de date de test.

- Importer un seul jour UTC à la fois. Indiquer le jour sous la forme AAAA-MM-JJ. Chaque ligne doit fournir les dix champs documentés, séparés par des espaces ou tabulations, éventuellement suivis des trois diagnostics MFSK. Le programme rejette les variantes supplémentaires non reconnues, les dates décroissantes, les doublons et un désaccord de plus d’une seconde entre l’heure décimale et l’UTC.
- Les enregistrements conservent le niveau de bruit relatif, le Doppler au centre du disque lunaire, l’étalement prédit sur le disque entier, le nombre de cycles, la qualité, l’écart du pic à 1 500 Hz et le S/B rapporté à une bande de 2 500 Hz avec son incertitude. L’étalement prédit et la largeur mesurée à mi-hauteur sont deux grandeurs distinctes.
- L’import conserve le nom et l’empreinte du fichier, ainsi qu’une référence IQ facultative. Il ne reconstitue ni la phase ni le signal émis. Aucune capture réelle de station n’a servi à cet essai. La lecture d’un export produit par la configuration WSJT-X de la station reste à contrôler.

### Extension M09 · Suivre les cycles et retrouver les IQ

L’import utilise les colonnes publiées dans le [guide WSJT-X 2.6.1, mode Echo](https://wsjt.sourceforge.io/wsjtx-doc/wsjtx-main-2.6.1.html#_echo_mode) et les trois champs supplémentaires du [guide WSJT-X 3.0.0, échos MFSK](https://wsjt.sourceforge.io/wsjtx-doc/wsjtx-main-3.0.0.html#_echo_mode). Le manuel local 3.0.2, §12.6, fournit les deux illustrations ayant servi au contrôle. Seules les lignes de résultats de la fenêtre Echo sont interprétées. L’import ne traite pas directement un fichier `ALL.TXT` hétérogène. DT correspond à un écart temporel de diagnostic, TS à un espacement de tons en Hz et EchoMsg au texte décodé. Même renseigné, DT ne donne aucun retard de propagation.

1. Dans le menu des mesures, choisir **Importer un journal Echo…**. Indiquer le fichier texte UTF-8 et le jour UTC des observations. Cliquer sur un cycle pour le retrouver sur les courbes. Le S/B et son incertitude sont ceux de WSJT-X. Le nombre de cycles accumulés peut différer d’une ligne à l’autre.
2. Si des IQ sont disponibles, sélectionner dans A la portion reçue de l’écho. Revenir au cycle et choisir **Mesurer et archiver la sélection A pour ce cycle…**. La correspondance reste manuelle. Si une UTC qualifiée existe, l’application refuse une ligne située à plus d’un cycle de six secondes des IQ retenus. Ce contrôle ne qualifie pas les horloges.
3. Donner le centre dans A, le nombre de points de FFT, une demi-bande couvrant l’écho et une seconde incluant les témoins. Seules les FFT rectangulaires complètes et disjointes contribuent à la mesure. Le pas naturel est le débit divisé par le nombre de points. Les échantillons de fin inutilisés sont décomptés dans le résultat.
4. Laisser **Observé sans modèle** pour une mesure purement instrumentale. Pour une prévision, préciser le trajet, les sites et la convention Doppler. La fréquence prédite est celle de l’axe A après les conversions de la station. Le pic audio relatif à 1 500 Hz du journal ne peut pas définir seul la fréquence dans A. L’étalement du disque s’applique uniquement à un trajet EME explicitement choisi.
5. Répéter sur les cycles d’intérêt. **Évolution sur les IQ** conserve séparément la largeur à mi-hauteur mesurée, l’étalement prévu, les fréquences, l’énergie, la puissance nette et le bruit intégré. Comparer à gain et bande compatibles. L’excès multiplié par la durée utile donne une énergie relative. Chaque association crée un extrait autonome de session avec ses IQ, les spectres, la mesure, la ligne d’origine et les empreintes. L’export du journal rassemble les associations courantes. Une nouvelle association conserve les extraits précédents dans les sessions.

### Références de temps

Par défaut, le retard reste indisponible. Pour afficher une différence de repères externes, indiquer l’identifiant et la description de la forme d’onde émise, les dates physiques TX et RX en UTC, la source des repères et leur incertitude instrumentale. Confirmer l’alignement des horloges et la qualification des repères. La date RX doit appartenir à l’intervalle semi-ouvert des IQ utiles, avec une date IQ qualifiée et son incertitude. La différence RX − TX doit être positive. L’écart-type fourni pour l’instrument exclut la contribution de l’horloge IQ, ajoutée en quadrature sous hypothèse d’indépendance. Si les conditions manquent, la mesure spectrale reste disponible et le résultat explique l’absence de retard. La qualification physique de ces références incombe à l’opérateur. Aucune corrélation de forme d’onde C04 ne fait partie de cette procédure.

### Rejouer le contrôle de l’extension

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/astro/test_echo_cycles.py tests/astro/test_spectroscopy.py --capture=tee-sys --tb=short
.\.venv\Scripts\python.exe -m tools.check_echo --output proof/echo_nouveau
```

Les 17 tests passent. Dans le [journal de contrôle](../../proof/echo/simulation.txt), le premier cycle et la ligne MFSK reprennent les illustrations du guide installé. Le deuxième cycle, la date, les associations IQ et les repères instrumentaux sont synthétiques. Le [rapport](../../proof/echo/report.json) porte sur deux sélections de 1 024 paires à 512 éch/s. La FFT donne un pas de 0,5 Hz et une durée de 2 s. Les profils idéaux de 10 et 40 Hz donnent un écart énergétique relatif de 1,52 × 10⁻⁸. Les profils bruités mesurent 9,999 ± 0,020 Hz et 39,934 ± 0,270 Hz. Les énergies relatives valent 0,001992 ± 0,000005 et 0,002002 ± 0,000005 FS s. Le premier cycle reste sans retard. Seul le deuxième comporte deux repères qualifiés simulés, donnant 2,500 ± 0,005 s. Le diagnostic DT de 0,05 s du troisième n’est pas exploité comme retard.


Les captures finales montrent le [spectre du premier cycle](../../proof/echo_ui/spectre.png) et [l’évolution des deux profils](../../proof/echo_ui/dynamique.png). Le [rapport après le réglage de présentation](../../proof/echo_ui/report.json) possède la même empreinte SHA-256 que le premier rapport. Les deux séries de mesures et leurs journaux sont conservés.
