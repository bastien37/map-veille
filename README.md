# MAP – Monitoring de l'Actualité Planétaire

Prototype de l'outil de veille du projet pluridisciplinaire (EAE). Une carte du monde en 6 zones et un fil d'actualité, alimentés automatiquement par des flux RSS de médias et par des API ouvertes.

## Architecture

```
                 ┌──────────── collecte (1 fois par jour) ────────────┐
Flux RSS + API ──► collecteur/collect.py ──► donnees/map.sqlite
(table sources)    tri zone + thème                 │
                   (regles.json, pays.json)         │ lecture seule
                                                    ▼
                         navigateur ◄── JSON ── serveur/app.py (API FastAPI)
                         site/index.html         /api/referentiel, /api/synthese,
                         (aucune donnée)         /api/articles, /api/collectes
```

Le front ne contient **aucune donnée**, ni actualité, ni liste de zones ou de thèmes, ni tracé de la carte. Il demande tout à l'API, qui lit la base SQLite. Les filtres, les comptages et le repère « Nouveau » sont calculés côté serveur.

1. **Sources** : la table `sources` de la base liste les sources, chacune avec un type et un interrupteur « active ». Elle se gère depuis l'onglet **Sources** de l'administration.
2. **Collecte** : le script interroge chaque source. Une source en panne ne bloque pas les autres, et son erreur est notée dans le journal de la base.
3. **Tri** : chaque article reçoit une zone et un thème.
   - Si l'API donne le pays (GDACS, ReliefWeb), la zone vient de `pays.json` et elle est exacte.
   - Sinon, la zone et le thème viennent des mots-clés de `regles.json`. Un mot dans le titre vaut 3 points, dans le résumé 1 point.
4. **Stockage** : la base `donnees/map.sqlite` ne garde que le titre, la source, la date, la zone, le thème et le lien (C03). Les doublons sont écartés, qu'ils aient le même lien ou le même titre (D03).
   **À chaque collecte, les articles publiés il y a plus de 30 jours sont supprimés définitivement (D05)**, y compris ceux classés à la main ou masqués. Un article déjà vieux de plus de 30 jours n'est pas enregistré. Le nombre d'articles supprimés est noté dans le journal des collectes.
5. **Diffusion** : l'API sert le fil des 30 derniers jours. Un article sans zone ou sans thème reste dans la base, mais elle ne le diffuse pas (D04).

## La base de données

`donnees/map.sqlite` est créée automatiquement au premier lancement. Le schéma est décrit dans `collecteur/base.py`.

| Table ou vue | Contenu |
|---|---|
| `articles` | Tous les articles collectés : lien (unique), titre, source, date de publication, zone, thème, date d'ajout, correction manuelle, masquage |
| `zones`, `themes` | Les 6 zones et les 5 thèmes. Les clés étrangères empêchent un code inconnu. |
| `collectes` | Journal des passages du collecteur : date, éléments lus, nouveaux articles, doublons, articles supprimés |
| `sources` | Les sources à interroger : nom, type (RSS, GDACS, ReliefWeb), adresse, active ou non, paramètres, notes. Remplie au départ avec les 7 sources d'origine. |
| `collectes_sources` | Pour chaque passage, le résultat de chaque source (ok ou erreur, avec le message) |
| `syntheses` | Une synthèse IA par jour : texte, modèle, nombre d'articles résumés, date de rédaction |
| `fil` (vue) | Les articles publiables, c'est-à-dire avec une zone et un thème, et non masqués |
| `a_trier` (vue) | Les articles que le tri n'a pas su classer |

On peut ouvrir la base avec [DB Browser for SQLite](https://sqlitebrowser.org/) ou n'importe quel outil SQL, par exemple pour compter les articles par zone et par semaine.

Outil d'administration en ligne de commande :

```bash
uv run collecteur/admin.py stats                # chiffres par zone et thème, dernières collectes et sources en erreur
uv run collecteur/admin.py a-trier              # articles non classés, avec leur numéro
uv run collecteur/admin.py classer 42 asi def   # classe l'article 42 en Asie / Conflits et défense
uv run collecteur/admin.py chercher "Taïwan"    # recherche dans les titres
```

Un article classé à la main n'est plus jamais modifié par le collecteur, et il apparaît tout de suite sur le site.


## Les sources branchées

| Type | Source | Clé | Ce qu'elle apporte |
|---|---|---|---|
| `rss` | Le Monde, France 24, RFI, franceinfo | aucune | Actualité internationale des grands médias français |
| `rss` | BBC News (World), Al Jazeera English, Deutsche Welle (World) | aucune | Points de vue internationaux, en anglais. Le tri reconnaît aussi des mots-clés anglais ; le sport et la culture d'Al Jazeera restent « à trier ». |
| `gdacs` | [GDACS](https://www.gdacs.org/) (ONU / Commission européenne) | aucune | Alertes orange et rouges : séismes, cyclones, inondations, volcans, sécheresses, feux, tsunamis. Pays fourni par l'API. |
| `reliefweb` | [ReliefWeb](https://apidoc.reliefweb.int/) (OCHA, ONU) | **appname** | Rapports humanitaires en français, pays fourni par l'API. Désactivé tant que l'appname n'est pas obtenu. |

**ReliefWeb** demande un `appname` approuvé pour chaque requête. Pour l'activer :
1. Demander un appname via le formulaire indiqué sur https://apidoc.reliefweb.int/parameters (par exemple `eae-map-veille`, avec une adresse de contact).
2. Définir la variable d'environnement `RELIEFWEB_APPNAME` sur la machine qui lance la collecte : `$env:RELIEFWEB_APPNAME="..."` (PowerShell) ou `export RELIEFWEB_APPNAME=...`.
3. Dans l'administration, onglet **Sources**, activer la source ReliefWeb.

**GDACS** demande de citer la source sous la forme « Global Disaster Alert and Coordination System, GDACS ». C'est fait automatiquement, car c'est le nom de la source affiché sous chaque alerte.

## Synthèse quotidienne par l'IA (API Albert)

Après chaque collecte, si la variable `ALBERT_API_KEY` est définie, le collecteur demande à [Albert](https://albert.api.etalab.gouv.fr), l'IA de l'État (DINUM), une synthèse des **nouveaux articles**, c'est-à-dire ajoutés depuis moins de 24 h (les mêmes que le repère « Nouveau » du site). Seuls les titres, sources, zones et thèmes des articles sont envoyés. La synthèse est enregistrée dans la table `syntheses` (conservée 30 jours, comme les articles) et s'affiche dans l'onglet **Synthèse du jour** du site, avec un sélecteur de jour.

- Une synthèse par jour : l'IA n'est rappelée que si le nombre de nouveaux articles a changé depuis la dernière synthèse.
- **Synthèse de la semaine** : au premier passage de la collecte après le dimanche, Albert résume la semaine écoulée (lundi-dimanche). `uv run collecteur/synthese.py --semaine` la refait à la demande.
- Chaque point de synthèse commence par son thème (« - [Conflits et défense] … »). Sur le site, la synthèse affichée suit la zone et le thème sélectionnés.
- **E-mails personnalisés** : dans « Mon compte », chacun choisit la synthèse quotidienne et/ou hebdomadaire, et éventuellement ses zones et thèmes. L'e-mail ne contient alors que les parties correspondantes ; s'il n'y a rien sur ses choix, aucun e-mail n'est envoyé.
- Si Albert est en panne, la synthèse est retentée deux fois (après 1 puis 2 minutes). Si elle échoue encore, la collecte se termine normalement et l'erreur s'affiche dans l'onglet **Collectes** de l'administration (« Synthèse Albert »). Aucun e-mail ne part alors : relancer une collecte refait la synthèse et l'envoie.
- Avec `--jour` pour un jour passé, la synthèse porte sur les articles ajoutés ce jour-là (jour UTC, décalage d'une heure avec Paris).

| Variable | Rôle |
|---|---|
| `ALBERT_API_KEY` | Clé de l'API, à créer sur https://albert.playground.etalab.gouv.fr/keys (accès réservé aux agents de l'État) |
| `ALBERT_MODELE` | Facultatif : modèle à utiliser. Sinon, le premier modèle `text-generation` renvoyé par `/v1/models` |
| `ALBERT_URL` | Facultatif : adresse de l'API (défaut `https://albert.api.etalab.gouv.fr/v1`) |

```powershell
$env:ALBERT_API_KEY = "..."
uv run collecteur/collect.py                                  # collecte, puis synthèse
uv run collecteur/synthese.py                                 # synthèse seule (nouveaux articles du jour)
uv run collecteur/synthese.py --jour 2026-12-03 --forcer      # refaire un jour précis
uv run collecteur/synthese.py --modeles                       # liste les modèles de chat disponibles
$env:ALBERT_MODELE = "nom-du-modele"                          # en choisir un (sinon : le premier de la liste)
```

La réponse d'Albert est reçue en streaming : un modèle lent ne coupe pas la connexion tant qu'il continue d'écrire. S'il ne répond plus pendant 2 minutes, choisissez un modèle plus léger avec `ALBERT_MODELE`.

Sur Alwaysdata, ajouter `ALBERT_API_KEY` dans les variables d'environnement de la tâche planifiée.

## Tri par l'IA (API Albert)

Après chaque collecte (si `ALBERT_API_KEY` est définie), `collecteur/tri_ia.py` envoie à Albert, par lots de 40, les titres des nouveaux articles et des articles à trier. Pour chacun, Albert indique la zone, le thème et le pays (code ISO à 3 lettres).

- Article déjà classé par les mots-clés : seul le **pays** est enregistré (il sert à la carte par pays).
- Article **à trier** : la zone et le thème d'Albert sont une **proposition**, jamais publiée sans validation. Dans l'onglet « À trier », la proposition est présélectionnée (« proposé par Albert ») : on vérifie et on clique sur « Classer », ou « Valider les N propositions d'Albert » pour tout classer d'un coup. Les articles jugés hors du champ de MAP (sport, culture, politique française) sont marqués « hors sujet selon Albert » et peuvent être masqués d'un clic.
- GDACS et ReliefWeb donnent eux-mêmes le pays : il est repris tel quel.
- Le tri s'arrête au bout de 5 minutes par collecte (les articles restants passent à la collecte suivante), pour que la synthèse ait toujours le temps de se faire. `ALBERT_MODELE_TRI` permet d'utiliser un modèle plus rapide pour le tri que pour la synthèse.
- Le journal de chaque collecte indique la durée de chaque étape (sources, tri, synthèse).
- À la main : `uv run collecteur/tri_ia.py`.

## Français et anglais

Le site existe en français et en anglais : sélecteur de langue en haut de page (composant DSFR), langue du navigateur par défaut, puis choix enregistré dans le compte (le même sur tous les appareils, et pour les e-mails). La page d'administration et les mentions légales restent en français.

- **Titres** : chaque source a une langue (onglet Sources). À la collecte, les titres des nouveaux articles du fil sont traduits dans l'autre langue par **MyMemory** (gratuit, sans compte ; même méthode que pea-radar) et gardés en base (`articles.titre_trad`). Quota : 5 000 caractères par jour, **50 000 avec `MAP_TRADUCTEUR_EMAIL`** (une adresse e-mail, sans inscription), soit largement plus que les ~150 titres d'une journée. Si MyMemory est en panne ou que le quota est atteint, les titres restants gardent leur langue et sont traduits à la collecte suivante. Les articles collectés avant la mise en place ne sont pas traduits.
- **Affichage** : un titre traduit s'affiche dans la langue de la page, avec la langue d'origine sous l'article (« Traduit de l'anglais »).
- **Synthèses** : rédigées en français par Albert, puis traduites en anglais par Albert (même structure de zones et de thèmes). Une traduction ratée est retentée à la collecte suivante ; en attendant, la version française s'affiche.
- **E-mails** : synthèses, liens d'activation et de mot de passe sont envoyés dans la langue de chacun.
- **Textes de l'interface** : `site/textes.js` (clé = texte français, valeur = traduction anglaise).

## Nouvelles sources proposées par Albert

Une fois par semaine (à la première collecte qui suit), MAP repère les 3 zones les moins couvertes par le fil des 30 derniers jours et demande à Albert des flux RSS de médias sérieux de ces régions, en français ou en anglais (`collecteur/sources_ia.py`). Albert n'a pas accès à internet et propose de mémoire : chaque adresse est donc **testée** (le flux répond, au moins 5 articles dont un de moins de 7 jours). Celles qui passent sont ajoutées **désactivées** (5 au plus par semaine), avec la pastille « proposée par Albert » et le résultat du test dans leurs notes. À un administrateur de vérifier le sérieux du média, sa langue et ses conditions d'utilisation, puis de l'activer dans l'onglet Sources ; une source supprimée n'est jamais reproposée (table `propositions_sources`).

## Carte par pays

Au-dessus de la carte, « Zones | Pays » change l'affichage. En mode Pays, chaque pays est coloré selon son nombre d'informations (échelle logarithmique) ; un clic filtre le fil sur ce pays. Le pays d'un article vient de GDACS, de ReliefWeb ou du tri par Albert : sans clé Albert, seuls les articles de ces deux API sont situés (la part d'articles situés est indiquée sous la carte).

Les tracés (`donnees/pays_carte.json`) viennent de Natural Earth au 1:110 M (paquet `world-atlas`, domaine public), dans la même projection que `carte.json`. Pour les régénérer : voir l'en-tête de `outils/generer_pays_carte.mjs`.

| Route | Paramètres | Réponse |
|---|---|---|
| `GET /api/pays` | `zone`, `theme`, `jours`, `q` | Articles et nouveautés par pays (code ISO à 3 lettres) |
| `GET /api/carte-pays` | – | Tracé SVG et nom (français et anglais) de chaque pays |

`/api/articles` et `/api/synthese` acceptent aussi `pays` (ex. `UKR`) et `q` (recherche dans les titres, d'origine ou traduits). `/api/referentiel`, `/api/articles` et `/api/resume` acceptent `langue` (`fr` ou `en`).

## Design

Le site public utilise le [Système de design de l'État](https://www.systeme-de-design.gouv.fr/) (DSFR v1.15.4), servi localement depuis `site/dsfr/` (seuls les fichiers utilisés : CSS, JS, police Marianne, icônes). Thèmes clair et sombre via « Paramètres d'affichage ». Mise en page : filtres en haut, carte à gauche, onglets « Fil d'actualité » et « Synthèse du jour » à droite ; tout s'empile sur téléphone.

## Comptes utilisateurs

Le site et l'API sont réservés aux utilisateurs connectés (adresse e-mail et mot de passe).

- **Qui peut s'inscrire** : les adresses des domaines de `MAP_DOMAINES_AUTORISES` (par exemple `ecole-air.fr`), les adresses ajoutées par un administrateur, et l'administrateur par défaut `MAP_ADMIN_EMAIL`.
- **Inscription** : un e-mail de confirmation est envoyé ; le compte est actif après l'ouverture du lien (valable 24 h). Cela prouve que l'adresse appartient bien à la personne.
- **Mot de passe oublié** : lien par e-mail, valable 1 h. Après 8 essais ratés en 15 minutes, la connexion est bloquée 15 minutes pour cette adresse.
- **Mon compte** (en haut du site) : recevoir ou non la **synthèse par e-mail après chaque collecte**, et se déconnecter.
- Les mots de passe sont hachés (scrypt) ; la session dure 30 jours (cookie `HttpOnly`). Retirer une adresse ou un domaine coupe aussi les sessions ouvertes.

### Mentions légales, données personnelles et accessibilité

La page publique `/mentions` (lien en pied de page) présente l'éditeur, l'hébergeur, les données personnelles traitées (avec leurs durées de conservation et les droits des utilisateurs), le cookie de session et l'état d'accessibilité. Deux réglages facultatifs du `.env` : `MAP_RESPONSABLE` (responsable de la publication et du traitement) et `MAP_CONTACT` (adresse de contact). Vides, les phrases qui les citent ne s'affichent pas.

La même page contient la déclaration d'accessibilité (RGAA 4.1.2). Tant qu'aucun audit n'a été réalisé, la loi impose la mention « non conforme » : c'est la valeur par défaut. Après un audit, renseigner `MAP_ACCESSIBILITE` (`partiellement` ou `totalement`), `MAP_ACCESSIBILITE_TAUX` (pourcentage de critères respectés) et `MAP_ACCESSIBILITE_AUDIT` (date et auditeur) : la déclaration et la mention du pied de page se mettent à jour. **À faire valider par le délégué à la protection des données de l'École.**

Chacun peut supprimer son compte depuis « Mon compte » (droit à l'effacement) ; l'administrateur par défaut ne le peut pas.

Accessibilité : pages contrôlées avec axe-core (critères WCAG 2.1 A et AA) sans anomalie ; pas d'audit RGAA complet, d'où la mention « partiellement conforme ».

### Le fichier .env

Les réglages sont dans un fichier `.env` à la racine (modèle : `.env.exemple`). Il n'est **jamais** versionné dans Git. Le serveur et la collecte le lisent ; une variable déjà définie dans l'environnement est prioritaire.

| Variable | Rôle |
|---|---|
| `MAP_ADMIN_EMAIL` | Administrateur par défaut |
| `MAP_DOMAINES_AUTORISES` | Domaines autorisés à s'inscrire, séparés par des virgules |
| `MAP_URL` | Adresse publique du site, utilisée dans les liens des e-mails |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY` | Serveur d'envoi (mêmes réglages que Petit bout). Alwaysdata : `smtp-NOM.alwaysdata.net`, port `587`, `starttls`. Sans `SMTP_HOST`, les e-mails sont affichés dans la console (développement) |
| `SMTP_FROM` | Expéditeur : une adresse qui existe vraiment, par exemple `MAP <NOM@alwaysdata.net>` (boîte créée dans Alwaysdata > E-mails > Adresses). **Pas** `…@NOM.alwaysdata.net` : ce domaine sert aux sites, aucune adresse ne peut y exister, et les messageries écartent alors les e-mails. Obligatoire si `SMTP_USER` est vide |
| `SMTP_USER`, `SMTP_PASSWORD` | À laisser vides sur Alwaysdata : pas d'authentification requise depuis un site ou une tâche planifiée hébergés chez lui |
| `MAP_TRADUCTEUR_EMAIL` | Adresse e-mail donnée à MyMemory pour traduire les titres (quota de 50 000 caractères par jour au lieu de 5 000) |

Un e-mail qui ne part pas ne bloque rien : l'erreur est notée dans les journaux du site (ou dans la sortie de la collecte) avec le message « Envoi de l'e-mail impossible ».

## Interface d'administration

Une console web, réservée à l'équipe, est disponible sur **http://localhost:8000/admin**. Elle a six onglets :

- **Tableau de bord** : chiffres clés, articles visibles par zone et par thème, activité de chaque source.
- **À trier** : les articles que le tri automatique n'a pas su classer. On choisit leur zone et leur thème puis on clique sur « Classer » : l'article apparaît aussitôt sur le site. « Masquer » écarte un article hors sujet (actualité française, culture…).
- **Articles** : recherche dans les titres, filtres par statut, zone et thème. On peut reclasser n'importe quel article, le masquer ou le réafficher. Un article masqué reste dans la base mais disparaît du site.
- **Sources** : la liste des sources, avec pour chacune son dernier passage (ok ou erreur) et son nombre d'articles. On peut en ajouter, les modifier, les activer ou les désactiver d'un clic, et les supprimer (leurs articles déjà collectés restent). Le bouton « Tester sans enregistrer » interroge une source et montre un aperçu des articles et de leur classement, sans rien écrire dans la base : pratique pour vérifier l'adresse d'un nouveau flux RSS.
- **Collectes** : bouton « Lancer la collecte » et journal des passages, avec l'état et le message d'erreur de chaque source.

- **Utilisateurs** : comptes (nommer ou retirer un administrateur, supprimer un compte), adresses autorisées hors domaine de l'École, et statistiques de fréquentation : visites par heure de la journée, par jour de la semaine et par jour, sur 7 jours à 1 an.

L'administration est réservée aux comptes administrateurs : l'adresse `MAP_ADMIN_EMAIL` du fichier `.env` (administrateur par défaut, qui le reste toujours), et les comptes qu'un administrateur a nommés. En production, le site doit être servi en **HTTPS**.

Les mêmes actions existent en ligne de commande avec `collecteur/admin.py` (voir plus haut).

## Installation avec uv

Les bibliothèques du projet sont gérées par [uv](https://docs.astral.sh/uv/). `pyproject.toml` les déclare et `uv.lock` fige leurs versions exactes, pour que tout le monde ait le même environnement.

1. Installer uv (une seule fois par poste), sous Windows (PowerShell) :
   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```
   Sous Linux ou macOS : `curl -LsSf https://astral.sh/uv/install.sh | sh`
2. Dans le dossier `map-veille`, installer Python et les bibliothèques :
   ```bash
   uv sync
   ```
   uv télécharge Python 3.12 (version fixée par `.python-version`) s'il n'est pas déjà présent, puis crée l'environnement `.venv/`.

Bibliothèques utilisées :

| Bibliothèque | Rôle |
|---|---|
| `feedparser` | Lecture des flux RSS et Atom, y compris quand ils sont mal formés |
| `fastapi` | API web qui sert les données au front |
| `uvicorn` | Serveur web qui fait tourner l'API |
| `pytest`, `httpx2` (développement) | Tests automatiques du collecteur et de l'API |

Pour ajouter une bibliothèque : `uv add nom` (ou `uv add --dev nom` pour un outil de développement). Il faut ensuite valider `pyproject.toml` et `uv.lock` dans Git.

## Lancer en local

Deux commandes, dans deux terminaux ouverts dans le dossier `map-veille` :

```bash
uv run collecteur/collect.py                     # 1. remplit la base (à relancer pour mettre à jour)
uv run uvicorn serveur.app:app --reload          # 2. démarre le serveur
```

Ouvrir ensuite http://localhost:8000. La documentation interactive de l'API est sur http://localhost:8000/docs : on peut y essayer chaque requête.

La page ne fonctionne plus en double-cliquant sur `site/index.html` : sans serveur, elle n'a aucune donnée à afficher et elle l'indique.

Tests, sans connexion :

```bash
uv run pytest
uv run collecteur/collect.py --hors-ligne --base test.sqlite   # essai sur les réponses enregistrées de tests/
```

### Les routes de l'API

| Route | Paramètres | Réponse |
|---|---|---|
| `GET /api/referentiel` | – | Zones (nom, libellé court, tracé SVG, position de l'étiquette), thèmes, durée du repère « Nouveau » |
| `GET /api/synthese` | `theme`, `jours` (30) | Nombre d'articles et de nouveautés par zone, date de la dernière collecte, liste des sources |
| `GET /api/articles` | `zone`, `theme`, `jours` (30), `limite` (150), `decalage` (0) | Articles du plus récent au plus ancien, avec le total pour la pagination |
| `GET /api/collectes` | `limite` (5) | Journal des collectes et état de chaque source |
| `GET /api/resume` | `jour` (AAAA-MM-JJ, défaut : le plus récent) | Synthèse IA du jour et liste des jours disponibles |

Un code de zone ou de thème inconnu renvoie une erreur 422. Si la base n'existe pas encore, l'API répond 503.

## Mise en ligne

Le site a maintenant besoin d'un **serveur qui exécute Python** : GitHub Pages, qui ne sert que des fichiers statiques, ne convient plus. Il faut :

1. **Le serveur web**, lancé en permanence, avec un fichier `.env` complété (voir « Comptes utilisateurs ») :
   ```bash
   uv run uvicorn serveur.app:app --host 0.0.0.0 --port 8000
   ```
   En production, on le place derrière un serveur HTTPS (nginx, Apache ou IIS) et on le déclare comme service pour qu'il redémarre seul (systemd sous Linux, NSSM sous Windows).
2. **La collecte quotidienne** (D07), sur la même machine, puisque la base est un fichier local :
   - Linux (cron), chaque jour à 6 h 15 :
     ```
     15 6 * * * cd /chemin/map-veille && /chemin/uv run collecteur/collect.py >> collecte.log 2>&1
     ```
   - Windows (tâche planifiée), à lancer une fois dans PowerShell :
     ```powershell
     schtasks /Create /TN "MAP collecte" /SC DAILY /ST 06:15 /TR "cmd /c cd /d C:\chemin\map-veille && uv run collecteur/collect.py >> collecte.log 2>&1"
     ```
   Le serveur lit la base en lecture seule, et SQLite (mode WAL) autorise cette lecture pendant que la collecte écrit. Il n'y a rien à redémarrer après une collecte.
3. **Le lien Moodle** (C02) pointe vers l'adresse du serveur.

### Exemple : Alwaysdata

Sur Alwaysdata, on n'installe pas uv (66 Mo, trop pour l'offre gratuite). On utilise `pip` avec `requirements.txt`, généré depuis `uv.lock`. Remplacer `NOM` par le nom du compte Alwaysdata.

1. **Environnement > Python** : choisir la version 3.12.
2. **En SSH** (`ssh NOM@ssh-NOM.alwaysdata.net`), récupérer le code et installer :
   ```bash
   git clone git@github.com:bastien37/map-veille.git ~/map-veille   # clé de déploiement GitHub, voir ci-dessous
   cd ~/map-veille
   python -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   .venv/bin/python collecteur/collect.py          # première collecte : crée la base
   ```
3. **Web > Sites > Ajouter un site**, type **Programme utilisateur** :
   - commande : `/home/NOM/map-veille/.venv/bin/uvicorn serveur.app:app --host $IP --port $PORT`
   - répertoire de travail : `/home/NOM/map-veille`
   - les réglages sont lus dans `/home/NOM/map-veille/.env` : le créer en SSH à partir de `.env.exemple` (`cp .env.exemple .env`, puis `nano .env`)
4. **E-mails > Adresses** : créer l'adresse d'envoi (`SMTP_FROM`), par exemple `NOM@alwaysdata.net` (pas `…@NOM.alwaysdata.net`, qui ne peut pas recevoir d'e-mails). Consulter de temps en temps cette boîte : les avis de non-distribution y arrivent.
5. **Avancé > Tâches planifiées**, une commande chaque jour (`15 6 * * *`) ; elle lit le même `.env` et envoie la synthèse aux abonnés :
   `cd /home/NOM/map-veille && .venv/bin/python collecteur/collect.py`
6. **Mise à jour** du code :
   ```bash
   cd ~/map-veille && git pull && .venv/bin/python -m pip install -r requirements.txt
   ```
   puis redémarrer le site dans **Web > Sites**.

Pour un dépôt privé, on donne au serveur une **clé de déploiement** en lecture seule. On la crée en SSH (`ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N ""`), puis on colle `~/.ssh/id_ed25519.pub` dans GitHub, *Settings > Deploy keys*.

Après chaque `uv add`, il faut régénérer `requirements.txt` :
`uv export --no-dev --no-hashes --no-emit-project --format requirements-txt -o requirements.txt`, puis remettre les trois lignes de commentaire en tête du fichier.

Options possibles : un serveur de l'École (le plus adapté au contexte, à voir avec le service informatique), ou un hébergeur Python comme PythonAnywhere, Render ou Alwaysdata. Ce dernier est français et propose une offre gratuite limitée. Dans tous les cas, l'hébergeur doit autoriser une tâche planifiée et l'accès sortant aux sites des sources.

Le workflow GitHub `.github/workflows/tests.yml` ne publie plus le site : il lance seulement les tests à chaque modification du code.

## Ajouter une source

- **Un flux RSS, ou une source GDACS ou ReliefWeb avec d'autres réglages** : dans l'administration, onglet **Sources**, « Ajouter une source ». Testez-la avant de l'enregistrer.
- **Un nouveau type d'API** : il faut du code.
  1. Écrire une fonction `source_xxx(s, hors_ligne, ...)` dans `collect.py`. Elle renvoie une liste construite avec `article(titre, lien, date, source, resume, zone=, theme=)`.
  2. L'appeler dans `collecter_source()`.
  3. Ajouter le type dans `TYPES_SOURCES` et dans la contrainte `CHECK` de la table `sources` (`base.py`).

  Le tri, les doublons et le stockage sont gérés en commun.

## Codes

Codes des zones : `eur` Europe, `rus` Russie et Europe de l'Est, `mena` Moyen-Orient et Afrique du Nord, `afr` Afrique subsaharienne, `asi` Asie et Indo-Pacifique, `ame` Amériques.

Codes des thèmes : `def` Conflits et défense, `dip` Diplomatie et RI, `eco` Économie et énergie, `tec` Sciences, technologies et espace, `cli` Climat et catastrophes naturelles.

## Points à valider (lot LT3)

- Les adresses des flux et les conditions d'utilisation de chaque source (C03, C04).
- Les listes de mots-clés : les enrichir à partir de `admin.py a-trier` après quelques jours de collecte.
- Les cas limites de zones : la Turquie et le Soudan sont classés en Moyen-Orient et Afrique du Nord, le Groenland en Europe.
- Le thème par défaut des rapports ReliefWeb (`theme_defaut`, actuellement Diplomatie et RI).
