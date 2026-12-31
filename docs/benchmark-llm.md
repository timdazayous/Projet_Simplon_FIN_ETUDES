# Benchmark des services LLM (revue de priorité)

Cette page décrit le protocole de comparaison des modèles de langage (compétence C7, bloc E2,
Issue #130). Le protocole a été validé le 31 décembre 2026. Les résultats seront ajoutés après
les mesures.

## Besoin

Quand un client écrit au sujet d'un ticket ouvert, le service doit dire si le message justifie
de relever la priorité (user story US-05). La proposition part en revue : un humain décide.

Le modèle reçoit le titre du ticket, sa priorité actuelle, la date de réception (avec le jour de
la semaine) et le message. Il répond par un objet JSON :

| Clé | Contenu attendu |
|---|---|
| `escalate` | `true` si la priorité doit devenir plus haute, sinon `false` |
| `priority` | `P1` à `P4`, priorité après lecture du message |
| `deadline` | `AAAA-MM-JJ`, `AAAA-MM-JJ HH:MM` ou `null` |
| `justification` | une phrase en français |

## Contraintes

- Budget nul : offre gratuite de Groq ou modèle local.
- Pas de GPU : le modèle local tourne sur le processeur.
- Quota gratuit de Groq, **par modèle** : 10 requêtes par minute, 100 requêtes par jour,
  8 000 tokens par minute et 200 000 tokens par jour
  (<https://console.groq.com/docs/rate-limits>, consulté le 31 décembre 2026). Les limites
  exactes d'un compte s'affichent dans sa console.
- RGPD : les textes passent par le masquage des secrets, adresses électroniques et numéros de
  téléphone avant l'envoi.

## Protocole

### Modèles mesurés

| Fournisseur | Modèle |
|---|---|
| Groq | `openai/gpt-oss-20b` |
| Groq | `openai/gpt-oss-120b` |
| Groq | `qwen/qwen3.8-27b` |
| Ollama (local) | `gemma3:4b` |

### Conditions communes

- Même prompt pour tous les modèles (`src/llm/priority.py`). Ses définitions de priorité sont
  celles de la [taxonomie](taxonomie.md). Il ne contient aucun exemple tiré des cas mesurés.
- Version du prompt calculée à partir de son texte et enregistrée avec chaque résultat : deux
  versions différentes ne sont jamais mélangées.
- Température 0, sans mode JSON imposé, sans repli vers un autre fournisseur.
- Le message du client est traité comme une donnée : il est placé entre des balises et le modèle
  a pour consigne de ne pas lui obéir. La robustesse face à une injection de prompt n'est pas
  mesurée.

### Jeu A : urgent ou non

- Source : « Support Urgency v1 » de decisionmodelhub
  (<https://huggingface.co/datasets/decisionmodelhub/support-urgency>), licence CC BY 4.0,
  textes traduits en français (modification).
- 100 messages de la partie `test` : 50 urgents et 50 non urgents, répartis selon la catégorie
  et la difficulté, tirés avec une graine fixe. La liste des identifiants figure dans le rapport
  JSON.
- Il n'y a ni ticket ni priorité d'origine : tous reçoivent le même contexte neutre (priorité
  actuelle `P3`). Seul `escalate` est comparé à l'étiquette `expected`.
- La partie `development` sert au réglage du prompt ; les cas mesurés ne servent jamais au
  réglage.

### Jeu B : messages liés à un ticket

- 30 messages inventés (`config/benchmark/priority_messages.yaml`), étiquetés par le développeur
  avant toute mesure. La mesure est refusée si une étiquette manque.
- Escalade attendue : la priorité attendue est plus haute que la priorité actuelle.

### Effet du masquage

Avec l'option `--unmasked`, les messages inventés que le masquage modifie sont envoyés une
seconde fois sans masquage, pour comparer la priorité proposée (Issue #132). Aucun autre texte
n'est jamais envoyé sans masquage.

## Mesures

| Mesure | Définition |
|---|---|
| Matrice de confusion | escalades trouvées, manquées, fausses, et non-escalades justes |
| Précision | part des escalades proposées qui étaient attendues |
| Rappel | part des escalades attendues qui ont été proposées |
| Priorité exacte, écarts | priorité proposée comparée à la priorité attendue (jeu B) |
| Sous-estimation | priorité proposée moins urgente qu'attendu : la faute la plus grave (jeu B) |
| Échéance | bon jour (ou bonne absence), puis jour et heure quand une heure est attendue (jeu B) |
| Réponses utilisables | JSON valide directement ou récupéré d'un bloc de code |
| Latence | médiane et 95e percentile de la requête réussie, sans les attentes |
| Tokens | moyenne en entrée et en sortie |
| Erreurs 429 | nombre de refus pour dépassement de quota |
| RAM libre minimale | pour le modèle local |

Les proportions sont données avec un intervalle de confiance à 95 % (méthode de Wilson), adapté
aux petits effectifs.

Règles de calcul :

- Une réponse invalide, incohérente (`escalate` contredit `priority`) ou un échec d'appel compte
  comme une **erreur** et reste dans l'effectif.
- Sans réponse utilisable, le ticket garde sa priorité : le cas compte comme sous-estimé si la
  priorité attendue est plus haute que la priorité actuelle.
- Un cas pas encore envoyé n'est pas compté ; le rapport signale alors une mesure incomplète.

## Limites

- **Jeu A** : textes générés par IA puis traduits par OPUS-MT ; étiquettes attribuées par
  l'auteur du jeu, non auditées.
- **Jeu A, définition différente de la nôtre** : la fiche du jeu ne juge urgent qu'un problème
  en cours, qui empêche de faire une tâche et touche plusieurs personnes. Notre taxonomie relève
  aussi la priorité pour une seule personne bloquée sans contournement. Une partie des « fausses
  escalades » peut donc venir de cet écart, et non d'une erreur du modèle.
- **Jeu A, contexte artificiel** : la priorité actuelle `P3` est choisie pour tous les messages.
- **Jeu B** : petit, et étiqueté par une seule personne.
- La latence de Groq dépend du réseau et de la charge du fournisseur ; celle du modèle local
  dépend du poste. Le premier appel local inclut le chargement du modèle.

## Commandes

Les résultats sont écrits dans `data/processed/benchmark/`, ignoré par Git. Le fichier
`results.jsonl` contient les réponses des modèles ; le rapport ne contient que des identifiants
et des compteurs.

```bash
# Compter les requêtes sans rien envoyer
uv run python scripts/benchmark_llm.py run --dry-run --unmasked

# Lancer la mesure (fichier .env nécessaire), puis la reprendre avec la même commande
uv run python scripts/benchmark_llm.py run --unmasked

# Écrire le rapport (report.md et report.json)
uv run python scripts/benchmark_llm.py report --unmasked
```

| Option | Effet |
|---|---|
| `--sets a` ou `--sets b` | un seul jeu (le jeu A ne demande pas les étiquettes du jeu B) |
| `--models groq:openai/gpt-oss-20b` | choix des modèles, sous la forme `fournisseur:modèle` |
| `--limit 1` | nombre maximal de requêtes par modèle pour ce lancement |
| `--split development` | réglage du prompt sur le jeu A |
| `--data chemin` | emplacement du fichier du jeu A |
| `--requests-per-minute`, `--tokens-per-minute` | rythme d'envoi vers Groq |

Comportement en cas de problème :

- **Quota journalier épuisé** : le modèle s'arrête sans nouvelle tentative ; les autres
  continuent. Relancer la même commande le lendemain.
- **Limite par minute** : attente indiquée par le fournisseur, puis nouvelle tentative.
- **Échec** (délai dépassé, réseau) : le cas est refait au lancement suivant. Après 3 échecs de
  suite, le modèle est abandonné.
- **Requête refusée** (clé, modèle ou paramètre) : message d'erreur explicite, sans contournement.
- **Moins de 1 Go de RAM libre** : le modèle local s'arrête.

## Résultats

À compléter après les mesures.

## Services étudiés et non étudiés

À compléter après les mesures.

## Éco-responsabilité

À compléter après les mesures.

## Conclusion

À compléter après les mesures.
