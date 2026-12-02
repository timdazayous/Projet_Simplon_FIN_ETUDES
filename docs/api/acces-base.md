# Accès direct à la base de données

Cette page décrit le **second moyen d'accès aux données** : lire directement la base PostgreSQL, sans passer par l'API (Issue #87, compétence C5). Il sert aux analyses, aux vérifications et aux tableaux de bord ; l'application, elle, passe toujours par l'[API](specifications.md). Les deux moyens sont complémentaires : l'API applique les rôles de l'application (un compte client ne voit que son entreprise), l'accès direct n'a qu'un seul rôle, en lecture seule, réservé au personnel du MSP.

## Le rôle `triage_readonly`

| Question | Réponse |
|---|---|
| Que peut-il faire ? | Lire (`SELECT`) 31 des 34 tables (pour `utilisateur`, toutes les colonnes sauf le haché du mot de passe) |
| Que ne peut-il pas faire ? | Écrire, supprimer, créer ou modifier quoi que ce soit (`INSERT`, `UPDATE`, `DELETE`, `CREATE`, `DROP` refusés) |
| Quelles tables lui sont **invisibles** ? | `identite_demandeur` (noms, courriels, téléphones chiffrés), `evenement_original` (messages d'origine chiffrés), `jeton_rafraichissement` (sessions de l'API) |
| Quelle colonne lui est invisible ? | `utilisateur.mot_de_passe_hache` : `SELECT *` sur `utilisateur` échoue, il faut nommer les autres colonnes |
| Ce qu'il voit malgré tout | Les textes **masqués** des tickets et événements (balises `[NAME]`, `[SECRET]`), le pseudonyme des demandeurs (HMAC, impossible à inverser sans la clé), le nom d'hôte pseudonymisé des équipements, les tickets de **toutes** les entreprises, le journal des accès aux identités |

Le rôle est créé par `scripts/init_database.py` et ses droits sont décrits dans [les trois rôles](../donnees/modele-donnees.md#les-trois-roles). Son mot de passe est la variable `POSTGRES_READONLY_PASSWORD` du fichier `.env` (jamais dans le dépôt ni dans une commande).

**Alternative écartée : un rôle de lecture par entreprise** (sécurité au niveau des lignes, `ROW LEVEL SECURITY`). Elle serait utile pour ouvrir la base à des clients ; le besoin actuel est interne au MSP, où le personnel voit déjà toutes les entreprises. Piste d'évolution si un client demandait un accès direct.

## Se connecter en local

La base locale tourne dans le conteneur `triage-postgres` (voir [l'installation](../donnees/modele-donnees.md#installation-et-exploitation)), avec le port publié **uniquement sur la machine** (`127.0.0.1:5433`).

### Avec `psql` dans le conteneur (rien à installer)

```text
docker exec -it triage-postgres psql -U triage_readonly -d <nom de la base>
```

Le nom de la base est la variable `POSTGRES_DB` du `.env`. Dans le conteneur, la connexion passe par la socket locale et ne demande pas de mot de passe : celui qui peut lancer `docker exec` administre déjà la machine. Elle reste limitée par les droits du rôle.

### Avec `psql` installé sur le poste

```text
psql -h 127.0.0.1 -p 5433 -U triage_readonly -d <nom de la base>
```

`psql` demande le mot de passe (`POSTGRES_READONLY_PASSWORD`). Ne pas le passer dans la commande : il resterait dans l'historique du terminal. Pour éviter de le retaper, une ligne `127.0.0.1:5433:<base>:triage_readonly:<mot de passe>` dans le fichier `pgpass` de l'utilisateur (`%APPDATA%\postgresql\pgpass.conf` sous Windows, `~/.pgpass` sous Linux, droits `600` sous Linux) convient.

### Avec DBeaver

1. Nouvelle connexion, type **PostgreSQL**.
2. Hôte `127.0.0.1`, port `5433`, base = `POSTGRES_DB`, utilisateur `triage_readonly`, mot de passe = `POSTGRES_READONLY_PASSWORD`.
3. Dans les paramètres généraux de la connexion, choisir le type « Production » (ou cocher « Lecture seule ») : DBeaver demande alors confirmation avant toute modification. Le rôle les refuserait de toute façon.
4. Le bouton « Tester la connexion » valide le tout.

### Premières requêtes

```sql
-- tables lisibles par ce rôle
\dt

-- tickets ouverts par mois pour une entreprise
SELECT date_trunc('month', date_ouverture) AS mois, count(*)
FROM ticket
WHERE id_client = 7
GROUP BY mois
ORDER BY mois;

-- tickets de priorité P1 non résolus, avec leur entreprise
SELECT t.id_ticket, c.raison_sociale, t.date_ouverture, t.echeance
FROM ticket t
JOIN client c USING (id_client)
WHERE t.code_priorite = 'P1' AND t.statut NOT IN ('resolu', 'clos')
ORDER BY t.echeance
LIMIT 20;
```

Ces requêtes ne doivent pas viser `identite_demandeur` : la base répond `permission denied`, ce qui est le comportement voulu (vérifié par les tests, voir ci-dessous).

## En pré-production

L'hébergeur n'est **pas encore choisi** (décision ouverte). Le **principe**, valable chez n'importe quel hébergeur :

| Règle | Pourquoi |
|---|---|
| **Aucun port PostgreSQL public** : la base n'écoute que sur le réseau privé de l'application | Une base exposée sur Internet est attaquée en quelques heures (essais de mots de passe) |
| L'API est le **seul** point d'entrée applicatif ; elle se connecte avec le rôle `triage_app` | Un seul chemin à surveiller et à journaliser |
| L'accès direct en lecture se fait par un **tunnel** (SSH ou outil de l'hébergeur) vers la base, jamais par un port ouvert | La connexion chiffrée et authentifiée sort de la machine, la base reste invisible |
| Le tunnel est ouvert **à la demande** et nominativement, le rôle utilisé est `triage_readonly` | Principe du moindre privilège et traçabilité |
| Connexion avec TLS exigé (`sslmode=require`, ou `verify-full` avec le certificat de l'hébergeur) dès que le trafic quitte la machine | Le mot de passe et les données ne circulent pas en clair |
| Mots de passe des rôles dans les variables d'environnement de l'hébergeur, changés à la mise en place | Les valeurs locales ne sortent jamais du poste |

Exemple de tunnel SSH avec un hébergeur qui donne un accès par SSH (à adapter) :

```text
ssh -N -L 15433:127.0.0.1:5432 utilisateur@serveur-de-preproduction
psql -h 127.0.0.1 -p 15433 -U triage_readonly -d <nom de la base>
```

La première commande ouvre le tunnel (le port local 15433 mène à la base du serveur), la seconde s'y connecte comme en local. Quand l'hébergeur sera choisi, cette section sera complétée par sa procédure exacte.

## Tests

`tests/test_database.py` et `tests/test_migrations.py` vérifient que `triage_readonly` lit les tables prévues, qu'il ne peut ni écrire ni lire `identite_demandeur`, `evenement_original`, `jeton_rafraichissement` ni le haché des mots de passe, et que les nouvelles tables reçoivent leurs droits à chaque migration.
