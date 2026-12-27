# DSP-RX-001 · Sources et limites

## SDRBridge

L’écoute UDP passive sur une adresse locale, par défaut `127.0.0.1:7355`, ne requiert aucun accès au récepteur. Le décodage suit [l’encodeur SDBU v2](https://github.com/stephanerey/SDRbridge/blob/0bf84ae44db96e9e4a6a76f6ff4e16ab68f312f6/src/sdr_bridge/udp.py), les [formats et domaines temporels](https://github.com/stephanerey/SDRbridge/blob/0bf84ae44db96e9e4a6a76f6ff4e16ab68f312f6/src/sdr_bridge/model.py) et les [vecteurs du client SDR++](https://github.com/stephanerey/SDRbridge/blob/0bf84ae44db96e9e4a6a76f6ff4e16ab68f312f6/clients/sdrpp_sdbu_source/tests/test_sdbu_protocol.cpp). Le client SDRbridge local a été consulté en lecture seule (`include/sdbu_protocol.h`, `src/sdbu_protocol.cpp`, `tests/test_sdbu_protocol.cpp`). Les deux vecteurs synthétiques CS16 et CF32 relèvent de ces tests, sans qualification du serveur déployé.

L’en-tête réseau de 72 octets annonce des paires I puis Q en petit-boutiste. Les codes 1 et 2 désignent respectivement des entiers signés 16 bits (division par 32 768) et des flottants 32 bits. Les quatre drapeaux signalent temps valide, origine matérielle, rupture et relecture. Le domaine UTC déclaré ne qualifie ni l’horloge ni son incertitude. Une nouvelle écoute passive reçoit une identité locale indépendante.

L’[API native v1](https://github.com/stephanerey/SDRbridge/blob/0bf84ae44db96e9e4a6a76f6ff4e16ab68f312f6/src/sdr_bridge/native_control.py) permet aussi un abonnement de lecture à un profil explicite d’une source déjà active. La réponse `hello` fournit l’identité du serveur. L’abonnement doit confirmer le profil et sa révision. La session active maintient le bail, puis libère l’abonnement. Aucune commande RF n’est exposée.

## Antrack

Le [protocole Pointing v1](https://github.com/stephanerey/Antrack/blob/ef857b0c4b8c06182c6b30308db1fc7b450dd113/docs/POINTING_PROTOCOL.md) et le [producteur des messages](https://github.com/stephanerey/Antrack/blob/ef857b0c4b8c06182c6b30308db1fc7b450dd113/src/antrack/core/pointing_feed.py) spécifient un flux TCP UTF-8 en lecture seule, par défaut `127.0.0.1:8877`, une ligne par message, 65 536 octets LF compris. Le champ `target.doppler.factor` est le facteur total reçu/émis. Les termes partiels restent diagnostiques. L’origine positive de la vitesse radiale correspond à un éloignement.

Les données dynamiques du serveur expirent au bout de 3 s. L’avertissement de fraîcheur après trois périodes, normalement 1,5 s, est indépendant de cette expiration. Le rapprochement temporel exige une date IQ UTC fournie par l’appelant. La publication ne remplace ni l’époque du modèle ni celle du matériel. La disponibilité du dernier facteur décrit l’état du suivi. Une loi interpolée s’arrête au dernier point daté et ne prolonge jamais implicitement le modèle. Une nouvelle cible ou session démarre une série indépendante.

## SoapySDR

L’installation Windows expose PothosSDR 0.8.1 et une liaison pour Python 3.9. Les signatures présentes dans `C:\Program Files\PothosSDR\lib\python3.9\site-packages\SoapySDR.py` et les constantes dans `include\SoapySDR\Constants.h` servent de référence. Si la liaison de Python 3.12 est indisponible, le projet tente l’accès par la bibliothèque native depuis `deepspace/soapy_native.py`. Les essais simulés injectent un double de pilote. Aucune énumération matérielle ni ouverture de SDR à l’import. L’opérateur doit libérer le récepteur dans SDRBridge avant de le choisir en mode direct.

## Affichage

Les palettes de [SDRBridge](https://github.com/stephanerey/SDRbridge/blob/0bf84ae44db96e9e4a6a76f6ff4e16ab68f312f6/src/sdr_bridge/gui_theme.py) et d’[Antrack](https://github.com/stephanerey/Antrack/blob/ef857b0c4b8c06182c6b30308db1fc7b450dd113/src/antrack/gui/theme.py) utilisent Qt Fusion, des fonds bleu nuit, des accents cyan et des indications d’état vertes, ambre et roses.

## Parcours opérateur

Depuis **Sources → Récepteur, Bridge et Antrack**, choisir un seul propriétaire du récepteur. Les réglages de réception directe restent inactifs au démarrage de l’application.

- **SDRBridge** accepte une adresse d’écoute IPv4 et un port UDP. Automatique lit le format de chaque trame. Sélectionner explicitement CS16 ou CF32 pour rejeter les trames incompatibles. En mode abonné, fournir le serveur TCP local, le numéro de profil et sa révision. **Découvrir les profils** interroge le serveur en lecture. Un serveur LAN exigeant un jeton n’est pas pris en charge.
- **SoapySDR** permet la détection explicite puis l’examen des capacités après libération du récepteur par le Bridge. Le sélecteur est une chaîne d’arguments Soapy. Le débit est demandé en paires par seconde. Laisser les autres champs vides pour conserver les réglages correspondants. Les options sont un objet JSON de clés et valeurs du pilote. Les réglages demandés, refusés et relus sont disponibles dans `Frame.meta`. Le pilote doit fournir CF32. Une perte de longueur inconnue ouvre une nouvelle époque.
- **Antrack** propose une écoute temporaire en lecture seule. Geler l’aperçu conserve la dernière trame visible pendant que l’âge reste surveillé. Cocher la conservation pour obtenir la télémétrie pendant la réception. Sans qualification temporelle, les publications sont conservées sans servir de loi de correction. N’indiquer une incertitude qu’après avoir qualifié indépendamment le domaine Unix UTC de la source SDBU. Le temps Soapy reste relatif.
- **Cible et référence** accepte une entrée JSON ou une saisie libre. Le champ `hz` donne la fréquence nominale émise. Les deux dates facultatives sont des secondes UTC depuis l’époque Unix. Un changement manuel conserve l’entrée antérieure dans `overrides`. Importer un objet ReferenceEvent v1, ou un journal JSONL constitué d’un objet par ligne. `docs/examples/ReferenceEvent.json` fournit un exemple synthétique.

Exemple de catalogue synthétique, sans revendication d’observation réelle.

```json
{
  "name": "TEST-A",
  "hz": 8400000500,
  "source": "cas_01 synthétique",
  "band": "X",
  "aliases": ["A"],
  "polarization": null,
  "transmission": "porteuse",
  "confidence": "simulation",
  "start_utc_s": null,
  "end_utc_s": null
}
```

## Suivi et accord en cours de réception

Pour une correction ponctuelle en relecture, le facteur Antrack figé s’applique aux deux derniers points datés associés à une seule cible. Pour une réception suivie, cocher la conservation du pointage, préciser la période de publication attendue si elle est connue et choisir une cible avec sa fréquence nominale. Laisser la période vide si elle est inconnue. L’avertissement apparaît alors à 5 s, sans étendre la validité de 3 s.

1. Ouvrir **Sources → Suivi Antrack et marge RF…**. Vérifier la provenance, l’indice IQ, les dates de publication et de calcul, les angles prévus et mesurés, l’écart de pointage, le facteur et la visibilité. Le gel des valeurs laisse les alarmes temporelles actives.
2. Vérifier la chaîne de conversion. Renseigner l’erreur totale majorée des OL dans la configuration de la source pour le contrôle en cours de traitement. La valeur de la fenêtre d’accord permet de tester une borne plus prudente. Choisir la durée demandée, 60 s par défaut, et une garde facultative autour du continu.
3. Le calcul examine les extrémités et chaque sommet de la loi sur la durée couverte. La marge inclut la demi-bande de sortie avec la transition de décimation, l’erreur des OL et la pente maximale multipliée par l’incertitude de datation disponible. La part temporelle est rapportée au bin naturel de B. À défaut de largeur RF publiée, la borne d’échantillonnage reste théorique. L’accord conseillé centre l’enveloppe ou l’écarte du continu si la garde tient. Une alerte précise la première sortie prévue. Le réglage demeure manuel.
4. Choisir **Activer la correction continue**. En cas de changement de cible, **Associer la cible publiée…** permet d’indiquer sa fréquence sans redémarrer la source. Une fréquence nominale fournie pour une autre cible reste inutilisable. **Arrêter la correction** revient à la translation nulle.

La voie A et l’extraction fixe F restent indépendantes du délai du modèle. B attend un point de chaque côté des IQ à corriger. Une publication isolée ne donne aucune prévision future. Les points sont exprimés en secondes depuis l’origine IQ et en Hz signés dans A après conversion de la fréquence reçue. Le moteur reporte la phase intégrée lors du glissement de la table. Chaque période corrigée exclut sa borne droite afin d’éviter tout double comptage. Le dernier intervalle non couvert reste dans A si le produit brut est coché.

Une série nouvelle, une rupture ou une date indisponible séparent les cumuls. L’attente de B est bornée à 48 Mio ou 65 536 blocs. La table de correction conserve au plus 4 096 points. Si la limite est atteinte, le suivi se suspend. Une loi limitée aux points passés n’annonce pas de sortie à 60 s. Une prévision sur toute la durée exige une loi couvrant cet horizon, par exemple une table UTC. Les messages associés aux indices des produits enregistrés figurent dans `tracking_snapshot`, les changements d’état dans `tracking_status` et la loi effective dans les en-têtes des parties B. La relecture de A utilise ces publications enregistrées.

## Vérification ciblée de la reprise

`.venv\Scripts\python.exe -m pytest -q tests/rx/test_tracking.py tests/rx/test_adapters.py --capture=tee-sys --tb=short` donne 30 réussites. Les trames, sockets, pilotes et IQ sont synthétiques. La fenêtre Qt est testée hors écran. La [preuve AC03](../../proof/rx_tracking.json) conserve 6 784 IQ en A et en F, dont 2 560 couverts en B. Le modèle expire à l’indice 4 224 et la nouvelle cible permet la reprise à 5 632. Le résidu final vaut 0 Hz et l’écart L2 relatif du cumul rejoué vaut zéro. Sur 65 s, l’écart maximal des IQ complexes à la référence monobloc reste inférieur à 5,4 × 10⁻¹⁵ pour les facteurs 1 et 4. Le débit réel, les versions déployées, les horloges et les données de station restent à qualifier.


## Installation locale et vérification sans matériel

Sur ce PC, Python 3.12.8 charge directement les symboles RX de PothosSDR 0.8.1 x64 via l’ABI 0.8. Le contrôle [preflight](../../proof/preflight.json) distingue la disponibilité de la liaison Python de celle de la DLL. L’application privilégie la liaison Python quand elle est installée. Les types des tampons et la durée de vie des objets ont été établis à partir des en-têtes locaux Device.h, Types.h, Constants.h et Errors.h. Le [test du pont](../../tests/rx/test_soapy_native.py) injecte un double pour les appels de périphérique. Aucune énumération ni acquisition physique n’a été exécutée.

Le contrôle des [deux formats SDBU sur sockets locales](../../tests/rx/test_products.py) utilise un serveur de test et la séquence hello, subscribe, unsubscribe, goodbye. Les assertions portent aussi sur la révision du profil, le numéro de flux et la réception UDP. Les paramètres de station restent à confronter à la version déployée.
