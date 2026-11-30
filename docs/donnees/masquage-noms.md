# Masquage des noms de personnes

Cette page documente le masquage des noms de personnes que la source ne connaît pas (Issue #59, compétences C3 et C4 du bloc E1). Elle compare plusieurs approches, justifie le choix et cite l'alternative écartée, avec la sobriété prise en compte.

## Le problème

Le masquage de `src/data/pseudonymize.py` remplaçait déjà les noms **que GLPI connaît** (les demandeurs rattachés à un compte). Deux sortes de noms restaient en clair :

- les **signatures** des messages (« Sophie Lanterval ») ;
- les **personnes citées** dans le texte (« le poste de Mathieu »).

Les noms du projet sont fictifs, mais avec de vrais tickets ce serait une fuite de données personnelles, dans le corpus d'entraînement et surtout dans un envoi à Groq. Le masquage doit donc se faire **avant toute écriture et avant tout envoi externe**.

## Les approches comparées

| Approche | Principe | Dépendance |
|---|---|---|
| Règles sur la mise en page | Le nom qui suit une formule de politesse (« Cordialement, »), une salutation (« Bonjour Pierre ») ou une civilité (« M. Dupont »), ou la dernière ligne du message si elle ne contient qu'un nom | Aucune |
| Prénoms courants | Un mot en majuscule initiale qui figure dans une liste de 304 prénoms français, avec le nom de famille qui le suit. Les prénoms qui sont aussi des mots (Rose, Olive, Iris) ne sont masqués qu'après une indication (« de », « avec », « Bonjour ») ou suivis d'un nom | Aucune (`src/data/first_names.py`) |
| Modèle spaCy `fr_core_news_sm` | Reconnaissance d'entités nommées, étiquette `PER`, avec un filtre contre les verbes et mots de début de phrase | spaCy et le modèle (groupe `ner`) |
| Propagation | Un nom trouvé une fois est masqué partout ailleurs dans le même texte (même casse) | Aucune |

Le choix retenu combine les quatre : **règles + prénoms + modèle + propagation** (`combined_spans` dans `src/data/name_masking.py`).

## Mesures

Le script `scripts/evaluate_name_masking.py` produit ce tableau. Deux jeux, sans aucune donnée réelle et **sans les tickets extraits de GLPI** (réservés) :

- **37 noms dans 45 cas écrits à la main** (`tests/fixtures/name_cases.json`) : signatures, noms dans le corps, prénoms qui sont aussi des mots (Pierre, Rose, Olive), mots ordinaires à préserver, noms composés, majuscule en début de phrase, et 8 cas **hors liste** (prénoms et noms qu'aucune liste ne contient) ;
- **708 noms dans 400 tickets du générateur** (`src/data/generator.py`, graine 42, avant leur remplacement par des balises, courriels et téléphones déjà masqués comme dans la chaîne réelle).

| Méthode | Rappel, cas écrits | Rappel, générateur | Faux positifs (cas / générateur) | Durée par texte |
|---|---|---|---|---|
| Règles seules | 48,6 % (18/37) | 88,1 % (624/708) | 0 / 0 | 0,02 à 0,04 ms |
| Règles + propagation | 54,1 % (20/37) | 88,6 % (627/708) | 0 / 0 | 0,06 ms |
| Prénoms courants seuls | 70,3 % (26/37) | 100 % (708/708) | 0 / 0 | 0,02 ms |
| **Règles + prénoms + propagation** (sans modèle) | 78,4 % (29/37) | 100 % (708/708) | 0 / 0 | 0,04 à 0,08 ms |
| spaCy seul | 67,6 % (25/37) | 91,7 % (649/708) | 0 / 17 | 6 à 14 ms |
| **Règles + prénoms + spaCy + propagation (retenu)** | **91,9 % (34/37)** | **100 % (708/708)** | **0 / 17** | **6 à 14 ms** |

Lecture des résultats :

- **Les règles seules** manquent les noms écrits au milieu d'une phrase : 11,9 % des noms du générateur.
- **spaCy seul** manque des prénoms courts dans une phrase brève (« le badge de Pierre », « le poste de Marion ») et ne trouve pas les mots de début de phrase : il oublie 8,3 % des noms du générateur. Il ajoute aussi des faux positifs : 17 spans sur 400 tickets, surtout des noms d'entreprises inventés (« Orsolane », « Marjolane ») pris pour des personnes, et quelques mots en début de ligne (« Commande », « Garantie »). Masquer trop est sans risque pour la vie privée, mais cela dégrade un peu le texte.
- **La combinaison** est la seule à dépasser 90 % sur les deux jeux. Les 3 noms qui restent sur les cas écrits sont « Tiffany » (deux fois) et « soraya » écrit en minuscules : absents de la liste de prénoms, et le modèle ne les voit pas.
- **Empreinte** : le modèle `fr_core_news_sm` fait 15 Mo à télécharger et 26 Mo installés. L'ensemble des dépendances ajoutées (spaCy et ses 33 paquets, dont NumPy) pèse environ 207 Mo sur le disque. Le pic de mémoire du processus d'évaluation est de 160 Mo, modèle chargé (mesuré sur Windows). Le chargement du modèle prend quelques secondes, une seule fois par exécution.

**Limites de cette mesure à dire à l'oral** :

1. Sur le jeu du générateur, le rappel de 100 % est **optimiste** : les prénoms du générateur sont des prénoms courants, que la liste contient aussi (la liste a été écrite à la main sans copier ceux du générateur, mais les deux se recoupent). La mesure la plus honnête est celle des **8 cas hors liste** : 6 noms sur 9 trouvés par la combinaison, contre 1 sur 9 par les règles et les prénoms sans modèle.
2. La liste de mots à ne jamais masquer (`_NOT_A_NAME`, par exemple « Bonne », « Pouvez », « Marketing ») a été **complétée après avoir vu les faux positifs du générateur** : le faible nombre de faux positifs sur ce jeu est lui aussi un peu optimiste. Les cas écrits ont été rédigés avant le réglage.
3. Les noms de famille étrangers ou rares écrits seuls au milieu d'une phrase, sans prénom, sont mal couverts : seul le modèle peut les trouver.

## Choix et alternative écartée

**Retenu** : la combinaison, avec le modèle activé par défaut dans l'extraction. Raisons :

- Le critère premier est le **rappel** : un nom qui passe est une fuite de donnée personnelle, un mot masqué en trop est seulement une perte de texte. La combinaison est la seule à approcher les 100 % sur les deux jeux.
- Le coût reste faible : 6 à 14 ms par texte, soit une dizaine de secondes pour 300 tickets (sujet et corps), et un groupe de dépendances **optionnel** (`uv sync --group ner`), absent de l'installation de base. La CI l'installe pour exécuter les tests du modèle.
- Les règles et la liste de prénoms captent déjà l'essentiel pour presque rien (0,05 ms, aucune dépendance) : le modèle n'arrive qu'en complément, pour les noms hors liste.

**Alternative écartée** : **le modèle seul** (ou un modèle plus gros). Plus lourd (`fr_core_news_md` : 45 Mo ; `lg` : plus de 500 Mo) pour un rappel inférieur à la combinaison, et il se trompe sur les mots de début de phrase. L'option `--names rules` reste disponible pour travailler sans le modèle (rappel plus bas, voir ci-dessus) ; elle est signalée dans l'aide du script et ne doit pas être utilisée sur de vrais tickets.

Autres pistes non retenues : un modèle de langue (Groq ou Ollama) pour détecter les noms (cela enverrait justement le texte brut à l'extérieur, ou coûterait beaucoup de CPU), et un modèle plus grand type CamemBERT pour la reconnaissance d'entités (plus lourd à installer et à faire tourner en CI sans GPU).

## Sources vérifiées

- **Modèle** `fr_core_news_sm` version 3.8.0 (spaCy 3.8) : licence **LGPL-LR** (LGPL pour la langue française), taille **15 Mo**, étiquettes d'entités `LOC`, `MISC`, `ORG`, `PER`, score d'entités F = 81,44 (données : UD French Sequoia, WikiNER). Source : fiche de la version sur <https://github.com/explosion/spacy-models/releases/tag/fr_core_news_sm-3.8.0>, relue le 2026-11-30 (la page <https://spacy.io/models/fr> annonce les mêmes modèles mais ne charge pas ces détails sans JavaScript).
- La licence LGPL permet l'usage et la redistribution tant que le modèle n'est pas modifié : il est installé comme dépendance, non copié dans le dépôt.
- Le modèle est entraîné sur des textes de presse et de Wikipédia : il n'a pas été conçu pour des tickets de support, ce qui explique une partie des oublis.

## Utilisation

```bash
uv sync --group ner                                   # une seule fois : spaCy et le modèle (15 Mo)
uv run python scripts/extract_glpi_sql.py --full      # masquage complet par défaut (--names full)
uv run python scripts/evaluate_name_masking.py        # recalcule le tableau ci-dessus
```

Si le modèle manque, l'extraction **s'arrête** avec le code 2 plutôt que de masquer moins : pour des données personnelles, échouer est plus sûr.

### Avant tout envoi au LLM

La fonction à appeler est la même, elle est réutilisable :

```python
from src.data.name_masking import build_detector
from src.data.pseudonymize import Pseudonymizer, load_key

pseudonymizer = Pseudonymizer(load_key(), name_detector=build_detector())
clean = pseudonymizer.mask_text(raw_text).text  # c'est ce texte-là, et lui seul, qui part chez Groq
```

`mask_text` masque dans l'ordre les clés privées, les secrets, les courriels, les téléphones, les noms connus, puis les noms inconnus. Aucune de ces étapes n'écrit le texte dans un journal ; un test le vérifie. La phase 3 (réévaluation de la priorité) devra passer par cet appel.

## Tests

`uv run pytest tests/test_name_masking.py tests/test_glpi_sql.py` :

| Domaine | Ce que vérifient les tests |
|---|---|
| Signatures et corps | Les 45 cas écrits : chaque nom est trouvé, aucun mot ordinaire n'est masqué (sans le modèle, hors cas « hors liste ») |
| Mots ordinaires | « pierre », « rose », « olive », produits, services, mois, lieux, balises : aucun span |
| Modèle | Aucun faux positif sur les cas écrits ; les seuls oublis sont les noms hors liste connus (`Tiffany`, `soraya`) ; le modèle réduit les oublis des règles |
| Chaîne réelle | Noms connus et inconnus masqués ensemble, texte autrement inchangé, idempotence, balises jamais prises pour des noms, aucun nom dans les journaux |
| Générateur | 150 tickets sans le modèle et 40 avec : aucun nom fictif ne reste dans le texte masqué |
| Extraction GLPI | Un ticket sans demandeur rattaché : signature et personne citée absentes du disque et des journaux |

Les tests qui demandent le modèle sont ignorés (`skip`) si spaCy n'est pas installé, et la CI installe le groupe `ner`.

## Limites restantes

- Un prénom ou un nom absent de la liste, écrit au milieu d'une phrase en minuscules ou en début de phrase brève, peut passer au travers (cas « Tiffany », « soraya »).
- Les noms d'entreprises inventés peuvent être masqués à tort (sans risque pour la vie privée).
- Les surnoms, identifiants (`sfaure`) et noms dans une adresse ne sont pas des noms de personnes pour ces règles : les adresses de courriel sont traitées par leur propre masque.
- Le rappel est mesuré sur des textes fictifs et en français ; un échantillon de vrais tickets relu à la main resterait la vraie validation avant la phase 3.
