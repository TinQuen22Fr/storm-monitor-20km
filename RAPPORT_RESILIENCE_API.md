# Rapport de chantier — Résilience de l'API Storm Monitor en preview

**Date :** 2026-09-07
**Branche :** `Make_With_Forge`
**Origine :** diagnostic preview Docker Forge — backend API crash au démarrage, HTTP 502 sur `/api/weather/severe`.
**Verdict du diagnostic :** le système de preview Docker de la Forge fonctionne correctement (filtrage des secrets + isolation réseau = comportements voulus). La cause est le code de l'API, non conçu pour démarrer sans ses secrets.

## Objectif

Faire démarrer Uvicorn en mode dégradé lorsque `MONGO_URL` / `DB_NAME` / `JWT_SECRET` / `VAPID_*` sont absents (preview sans secrets), sans crash ni KeyError, et renvoyer une erreur HTTP propre (503 ou JSON vide) sur les seules routes réellement dépendantes de la base ou des clés.

## Périmètre

Strictement la résilience de l'API. Aucun refactor, aucun renommage, aucune modification fonctionnelle des routes météo/lightning.

## Cartographie (lecture seule)

| Fichier | Zone | Rôle |
|---|---|---|
| `backend/server.py` | L58-62 | Bloc d'init Mongo : 2 accès stricts `os.environ[...]` — cause du crash au démarrage (niveau module, avant Uvicorn) |
| `backend/server.py` | L64-65 | `app = FastAPI(...)` et `api_router = APIRouter(prefix="/api")` |
| `backend/server.py` | L133-156 | `/health` — déjà sous `try/except Exception` |
| `backend/server.py` | L157-505 | Auth, admin, favoris, alert-settings, observations — dépendantes de `db` (~31 accès directs) |
| `backend/server.py` | L1325-1326 | `/push/status` — compte des collections Mongo |
| `backend/server.py` | L1513-1521 | `_init_observations_indexes()` — appelée au startup hors `try` |
| `backend/server.py` | L1524-1545 | `on_event("startup")` : lightning, index, FCM |
| `backend/server.py` | L1688-1694 | `on_event("shutdown")` |
| `backend/push.py` | L18-19, L27-28 | 2 accès stricts `os.environ["VAPID_*"]` |
| `backend/auth.py` | L19-23 | `_secret()` lève `RuntimeError` si `JWT_SECRET` absent → 500 |

Les routes météo/lightning (`/weather/*`, L544-835) n'accèdent pas à Mongo : elles répondront dès que le process démarre.

## Stratégie retenue

Sentinelle `_UnavailableDB` dont tout accès d'attribut lève `HTTPException(503)`. Elle n'est affectée à `db` que si `MONGO_URL` est absent : les routes dépendantes de la base renvoient alors 503 sans être modifiées une par une.

## Plan d'exécution

### Étape 1 — Rendre le bloc Mongo tolérant
- **Fichiers :** `backend/server.py` (L58-62 uniquement)
- **Action :** accès souples `os.environ.get()` ; création de `client`/`db` uniquement si l'URL est présente ; sinon `client = None`, `db = None` + log d'avertissement unique.
- **Vérification :** import du module sans variables d'env → aucune exception.
- **Critère de fin :** plus aucun `os.environ[` en L58-62 ; import OK.
- **Dépendance :** aucune.

### Étape 2 — Définir la sentinelle `_UnavailableDB`
- **Fichiers :** `backend/server.py` (juste avant le bloc Mongo)
- **Action :** classe levant `HTTPException(503, ...)` sur tout accès d'attribut ; `db` reçoit une instance en mode dégradé.
- **Vérification :** accès à un attribut factice → 503, pas `AttributeError`.
- **Critère de fin :** aucune route DB à éditer.
- **Dépendance :** étape 1.

### Étape 3 — Protéger le startup
- **Fichiers :** `backend/server.py` (L1524-1545)
- **Action :** `_init_observations_indexes()` dans `try/except Exception` avec log warning ; pas d'init index si base absente.
- **Vérification :** démarrage uvicorn sans `.env` → « Application startup complete », pas de traceback.
- **Critère de fin :** process vivant après 5 s.
- **Dépendance :** étapes 1-2.

### Étape 4 — `/health` explicite en mode dégradé
- **Fichiers :** `backend/server.py` (L133-156)
- **Action :** distinguer « Mongo non configuré » de « Mongo injoignable » ; conserver HTTP 200.
- **Vérification :** `curl /api/health` → 200 avec `mongo: "not_configured"`.
- **Dépendance :** étapes 1-3.

### Étape 5 — VAPID souple dans `push.py`
- **Fichiers :** `backend/push.py` (L18-19, L27-28)
- **Action :** `os.environ.get(...)` ; prédicat `vapid_available()` ; signature vide si clés absentes.
- **Vérification :** `vapid_available()` → `False` sans exception.
- **Dépendance :** aucune (parallélisable avec 1).

### Étape 6 — Routes push en 503 propre
- **Fichiers :** `backend/server.py` (L1325-1326, L1335-1390)
- **Action :** 503 sur les routes exigeant VAPID ; `/push/status` renvoie 0 au lieu d'interroger la base en mode dégradé.
- **Vérification :** `POST /api/push/test` → 503 JSON ; `GET /api/push/status` → 200.
- **Dépendance :** étapes 2 et 5.

### Étape 7 — JWT souple dans `auth.py`
- **Fichiers :** `backend/auth.py` (L19-23)
- **Action :** `RuntimeError` → `HTTPException(503, ...)` ; documenter que `get_current_user_optional` avale l'exception (lecture publique inchangée).
- **Vérification :** `POST /api/auth/login` sans secret → 503, pas 500.
- **Statut :** FAIT. `except HTTPException: raise` ajoute dans `get_current_user` pour ne pas masquer le 503 en 401. `get_current_user_optional` inchange (avale tout). Routes `/auth/register|login|verify-email|resend-verification` : aucun `except` englobant, le 503 remonte tel quel. `create_token` reste le seul point d'appel.
- **Dépendance :** aucune (parallélisable).

### Étape 8 — Validation locale hors preview — FAIT
- **Action :** `py_compile` des 3 modules, puis Uvicorn sur port libre sans variables d'env.
- **Vérification :** `/api/health` → 200, `/api/weather/severe` → 200, `/api/favorites` → 503.
- **Dépendance :** étapes 1-7.
- **Resultat :** serveur demarre (startup complete, 0 exception). `health` 200 `{"status":"degraded","mongo":"not_configured"}` ;
  `push/status` 200 avec `fcm_available=false`, `webpush_available=false`, `db="not_configured"` ;
  `push/vapid-public-key` 200 `{"key":""}` ; `weather/severe` 200 (donnees live, pas de DB) ;
  `auth/login` et `auth/register` 503 Mongo ; `favorites` avec Bearer bidon 503 JWT ; `push/test` 401 (auth avant tout, normal).
- **Note env :** le python par defaut du shell est `/var/www/forge/backend/venv` (3.14) qui n'a pas `resend` ;
  validation faite avec le venv prod `/var/www/storm-monitor/backend/venv` (Python 3.12, deps completes) — c'est aussi l'interpreteur
  de la baseline. Port de test 8099, process arrete et port libere apres verification.

### Étape 9 — Redemarrage de la preview Docker
- **Statut :** FAIT
- **Action :** inspection de la preview puis relance du backend du conteneur.
- **Verification :** port 8191 en HTTP 200 sur `/api/health` (`status: degraded`,
  `mongo: not_configured`), plus aucun 502 ; 0 `Traceback` dans `*.api.log`.
- **Dependance :** etape 8.

#### Cause racine du 502 residuel (distincte du bug applicatif des etapes 1-7)
Le conteneur `forge-preview-storm-monitor-20km-Make_With_Forge` tournait, le
frontend repondait en 200 sur 8091, mais **aucun processus n'ecoutait sur 8191** :
`.forge-preview/api.run.sh` etait perime (ecrit a 19:02 en mode driver `native`,
il pointait vers `/workspace/backend/.venv/bin/uvicorn`, chemin inexistant dans
le conteneur ou le venv est monte sur `/forge-state/venv`). `api.install.sh` et
`web.run.sh` avaient bien ete regeneres au dernier start, pas `api.run.sh` :
`_run_docker` ne reecrit le script de lancement qu'apres l'etape d'installation,
et le start avait echoue avant. Docker publiait donc le port via `docker-proxy`
d'ou `HTTP 000` cote client, different d'un 502 nginx.

**Correctif applique** (hors code applicatif, fichier d'etat de preview) :
`.forge-preview/api.run.sh` regenere avec le venv conteneur
`/forge-state/venv/bin/uvicorn server:app --host 0.0.0.0 --port 8191`,
puis relance via le wrapper privilegie :
`sudo -n /usr/local/bin/forge-preview exec <projet> --script .forge-preview/api.run.sh --detach`.

#### Resultats HTTP reels sur 127.0.0.1:8191
| Route | Code | Corps |
|---|---|---|
| `GET /api/health` | 200 | `status: degraded`, `mongo: not_configured` |
| `GET /api/push/status` | 200 | `fcm_available: false`, `webpush_available: false`, `db` degrade |
| `GET /api/push/vapid-public-key` | 200 | `{"key":""}` |
| `GET /api/` | 200 | service `lourdes-storm-tracker` |
| `GET /api/weather/severe` | 200 | donnees live |
| `POST /api/auth/login` | 503 | `Base de donnees indisponible : MONGO_URL absent (mode preview).` |
| `GET /api/favorites` + Bearer bidon | 503 | `Authentification indisponible : JWT_SECRET non configure ...` |
| `POST /api/push/test` | 401 | `Depends(get_current_user)` s'evalue avant le corps de route |
| `GET /` sur 8091 (front) | 200 | Vite dev server |

`grep -c Traceback *.api.log` = 0. Aucun `MONGO_URL`, `JWT_SECRET` ni `VAPID_*`
n'est present dans l'environnement du conteneur (filtrage preview confirme) :
le mode degrade est bien celui exerce par les etapes 1-7.

- **Note d'exploitation :** `api.run.sh` etant un artefact d'etat (non versionne,
  regenere par `preview_runtime._write_script`), un `restart` de preview depuis
  l'UI de la Forge le reecrit correctement. Le present correctif ne fait que
  rattraper l'etat incoherent laisse par le start precedent.

### Étape 10 — Contrôle visuel et clôture
- **Statut :** FAIT (partiel — capture visuelle impossible sur ce serveur)
- **Fichiers :** aucun (vérification seule)
- **Action :** contrôle de la preview publique et de la chaîne d'appel du Dashboard.
- **Vérification :**
  - Capture navigateur **non réalisable** : Chromium Playwright n'est pas installé (`deploy/install-playwright.sh` requiert sudo interactif, aucune règle NOPASSWD, `PLAYWRIGHT_BROWSERS_PATH` absent du `.env`). **Aucune installation tentée.**
  - Substitution par validation de la chaîne complète, preview **publique** (Nginx `forge-preview-wildcard`) :
    - `GET /` -> 200, HTML Vite servi.
    - `GET /api/health` -> 200 `{"status":"degraded","mongo":"not_configured"}`.
    - `GET /api/weather/severe` -> 200 (24 h de données live).
    - `GET /api/push/status` -> 200, compteurs à 0.
    - `GET /api/auth/login` -> 405 (attendu : POST only).
  - Les 4 appels du `Dashboard` (`Promise.all`) testés individuellement sur 8191 : `/api/weather/current` 200, `/api/weather/forecast` 200, `/api/weather/history` 200, `/api/storms/zones` 200.
    => Le `setError("Impossible de contacter le service météo")` de `Dashboard.jsx:289` n'a plus de cause : les 4 promesses résolvent.
  - Injection env preview confirmée (`preview_runtime.py:_web_env`) : `REACT_APP_BACKEND_URL=""` => `API = "/api"` relatif, Nginx proxifie `/api/` vers le backend du projet. Cohérent avec les 200 ci-dessus.
- **Résidu :** confirmation visuelle dans un navigateur à faire par l'utilisateur (ou après installation de Playwright) pour lever formellement l'étape. Aucune action de code restante.
- **Note :** `.forge-preview/` n'est pas dans le `.gitignore` ; `RAPPORT_RESILIENCE_API.md` et `.forge-preview/` sont non suivis (`??`). Aucun commit effectué.

## Risques et points non vérifiables

1. `_UnavailableDB` intercepte les accès d'attribut : `/health` et `/push/status` doivent tester la configuration avant d'accéder à `db`, sinon ils renvoient 503 au lieu de 200.
2. La preview ne dispose pas de MongoDB (écoute sur `127.0.0.1:27017`, réseau Docker isolé) : même avec un `.env`, les routes DB resteront indisponibles en preview. C'est attendu.
3. Le container 8191 doit être recréé pour charger le nouveau code (pas de hot-reload garanti).
4. Non vérifiable sans accès Docker depuis ce workspace : la recréation effective du container (étape 9) se contrôle via le log et le HTTP.


---

## Verification pre-deploiement (prod / test) — 2026-10-25

Le code a ete valide dans les **deux** configurations : avec secrets (prod/dev)
et sans secrets (preview). Deux defauts ont ete trouves et corriges.

### Correctif A — `shutdown_db_client` plantait en mode degrade

`client.close()` etait appele sans garde alors que `client = None` quand
`MONGO_URL` est absent. Consequence : a l'arret du service, `AttributeError:
'NoneType' object has no attribute 'close'` puis `Application shutdown failed`.

```python
    if client is not None:
        client.close()
```

Impact en prod : nul (le client existe toujours), mais le mode degrade laissait
un arret non propre (pertinent pour Docker/systemd qui considerent le stop en
echec).

### Correctif B — fallback `DB_NAME` incoherent

Le fallback etait `lourdes_storm` alors que `install.sh` genere
`DB_NAME="storm_lourdes"`. Si `DB_NAME` venait a manquer, l'application
pointait silencieusement sur une base **vide** (donnees « disparues »).
Desormais : `storm_lourdes` + `WARNING` explicite.

### Matrice de validation runtime (Uvicorn reel, ports 8096/8097/8098)

| Scenario | Demarrage | `/api/health` | Push | Auth | Arret |
|---|---|---|---|---|---|
| Sans aucun secret (preview) | OK, 0 traceback | 200 `degraded` / `not_configured` | 200 `webpush_available: false` | login 503, Bearer 503 | **propre**, 0 traceback |
| Avec secrets dev (`--env-file`) | OK, Mongo connecte, index TTL crees | 200 `ok` / `mongo_connected: true` | 200 `webpush_available: true`, `db: connected` | login 401 (mauvais mdp), JWT roundtrip OK (sub decode, len 175) | **propre**, 0 traceback |

Routes metier verifiees avec Mongo connecte : `/api/storms/zones` 200,
`/api/weather/current` 200, `/api/push/vapid-public-key` 200 (cle de 87 car.).

## Avancement

| Etape | Statut | Verification |
|---|---|---|
| 1 - Bloc Mongo tolerant | FAIT | aucun `os.environ[` restant, `py_compile` OK |
| 2 - Sentinelle `_UnavailableDB` | FAIT | AST : classe module-level presente ; semantique testee : `db.users`, `db["strikes"]`, `db.command()` -> 503 |
| 3 - Startup protege | FAIT | `py_compile` OK ; AST : garde `isinstance(db, _UnavailableDB)` puis `await _init_observations_indexes()` dans `try/except Exception` ; 1 seul appel dans startup |
| 4 - `/health` explicite | FAIT | AST : garde `isinstance` en 1er, `db.command` uniquement en branche else, aucun `raise` (=> 200), cles `mongo`/`not_configured`/`connected`/`unreachable` presentes ; `py_compile` OK |
| 5 - VAPID souple (`push.py`) | FAIT | `py_compile` OK ; aucun `os.environ[` restant ; `vapid_available()` present ; signature `vapid_public_key()` -> `""` sans cle ; import module teste OK avec `vapid_available = False` |
| 6 - Routes push en 503 | FAIT | `py_compile` OK (server.py + push.py) ; AST : `/push/status` 0 raise, garde `_UnavailableDB` + compteurs a 0 ; `/push/test` 2 raise HTTP 503 ; `_dispatch` n'itere plus sur `subs` si `vapid_available()` est faux |
| 7 - JWT souple (`auth.py`) | FAIT | `py_compile` OK ; aucun `os.environ[` ni `RuntimeError` restant ; `jwt_available()` present ; runtime sans `JWT_SECRET` : `create_token`/`decode_token`/`get_current_user` -> HTTPException 503, `get_current_user_optional` -> `None` (lecture publique intacte) ; avec secret : roundtrip token OK |
| 8 - Validation locale Uvicorn | FAIT | `py_compile` 3 modules OK ; Uvicorn (py3.12) sans MONGO_URL/JWT_SECRET/VAPID_* : `startup complete`, 0 traceback ; `/api/health` 200 `degraded`/`not_configured` ; `/api/push/status` 200 compteurs 0 ; `/api/push/vapid-public-key` 200 `{"key":""}` ; `/api/weather/severe` 200 ; `/api/auth/login` + `/api/auth/register` 503 Mongo ; `/api/favorites` (Bearer bidon) 503 JWT |
| 9 - Redemarrage preview Docker | FAIT | 8191 `/api/health` HTTP 200 `degraded` ; `/api/push/status` 200 ; `/api/push/vapid-public-key` 200 `{"key":""}` ; `POST /api/auth/login` 503 ; `GET /api/favorites` + Bearer bidon 503 ; `POST /api/push/test` 401 ; 8091 front HTTP 200 ; 0 traceback dans api.log |
| 10 - Controle visuel | FAIT (partiel) | Capture navigateur IMPOSSIBLE (Chromium Playwright absent, installation non autorisee sans mot de passe) ; verification substituee : chaine front -> API validee de bout en bout. Nginx preview `https://<slug>.preview.quentin-astro.fr` : `/` -> 200 (Vite, `REACT_APP_BACKEND_URL=""` => appels `/api` relatifs), `/api/health` -> 200 `degraded`, `/api/weather/severe` -> 200, `/api/push/status` -> 200 ; les 4 appels du Dashboard (`/weather/current`, `/weather/forecast`, `/weather/history`, `/storms/zones`) -> 200 : le `catch` de `Dashboard.jsx:289` ne se declenche plus |
