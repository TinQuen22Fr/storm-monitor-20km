# PRD — Suivi d'orage en temps réel (Lourdes)

## Problème original
Application de suivi d'orage en direct dans un rayon de 20 km autour de Lourdes, avec :
- Carte interactive (impacts foudre Blitzortung + météo Open-Meteo)
- Notifications push (VAPID)
- Historique multi-jours + prévisions risque orage 7 jours
- Export PDF "bulletin orage" en heure locale
- Curseur rayon ajustable (20–70 km)
- Route API `/api/upload_storm` sécurisée + page historique avec graphiques
- Branche `Version_With_Detector` pour intégration matériel AS3935
- Auth + validation email (Resend) + Dashboard Admin

## Architecture
```
/app
├── backend/  (FastAPI : server.py, severe.py, weather.py, reports.py, lightning.py)
├── frontend/ (React CRA : Dashboard, GrelePage, PrevisionsPage, AdminPage…)
├── install.sh + upgrade.sh + DEPLOY.md
```

## Stack
React CRA, FastAPI, MongoDB, Leaflet, Leaflet WMS (EUMETSAT Meteosat MSG), Canvas IDW, Open-Meteo, Blitzortung, MeteoAlarm, Resend.

## ✅ Implémenté
- Multi-zones (combine plusieurs régions, focus auto sur changement)
- PDF multi-zones via `/api/reports/bulletin?z=...`
- Pages avancées `/grele` et `/previsions` (48h variables Jet/Shear/VV/T° 850hPa)
- FranceMapPanel (Canvas IDW Windy-style) + VerticalProfileChart
- Synergie hail = Blitzortung surges + Open-Meteo wind shear
- Couche nuages EUMETSAT Meteosat MSG géostationnaire (15 min)
- Scripts `install.sh` (full reset) + `upgrade.sh` (git pull + rsync rapide)
- **[2026-02-28] Phase 36 — 4 patches chirurgicaux GEMINI verrouillés dans le repo (branche Version_With_Detector)** :
  1. `server.py:_degraded('severe-grid')` retourne maintenant la forme exacte du bulk endpoint (`lats/lons/times/per_param/units/grid_cols/grid_rows`) → plus de "Snapshot bulk invalide" même si Open-Meteo plante.
  2. `severe.py:GRID_COLS=10`, `GRID_ROWS=8` → grille 80 points (vs 192 avant), payload Open-Meteo 60% plus léger.
  3. `severe.py:BULK_TTL_S = 7200.0` (2h vs 10min) → ≤12 hits Open-Meteo/jour par IP VPS, hors quota.
  4. `install.sh` : `systemctl daemon-reload && systemctl enable && systemctl restart storm-monitor.service` (l'ancien `enable --now` ne redémarrait PAS si déjà actif → uvicorn restait sur l'ancien code en RAM, c'est pour ça que les fixes précédents ne prenaient pas effet sur le Kimsufi).
  4bis. `install.sh` + `upgrade.sh` créent `backend/cache/` chown RUN_USER + chmod 755 → www-data peut écrire `grid_bulk.json`.
  - **Validé testing agent (iteration_31.json) — 100% backend (16/16 pytest)** + live evidence des 7 clés présentes dans `_degraded`, `france_grid_len=80`, `BULK_TTL_S=7200.0`, `bash -n` OK sur les deux scripts.

- **[2026-02-28] Phase 35bis — Frontend bulk fetch + écriture disque non-bloquante (fix 504 Kimsufi)** :
  - **Bug** : iteration_28 avait mis en place le bulk côté backend, mais `FranceMapPanel.jsx` continuait à appeler `getSevereGrid(param, hour)` dans un `useEffect([param, hour])`. À chaque mouvement du slider sur l'Intel Atom Kimsufi → cascade de micro-requêtes (?hour=5, hour=6...) → backend saturé pendant le premier bulk fetch → 504 Gateway Timeout nginx.
  - **Fix frontend** (`FranceMapPanel.jsx`) : remplacement du `useEffect([param, hour])` par (a) `useEffect([])` qui fetche `/api/weather/severe/grid/bulk` UNE SEULE FOIS au mount, (b) `useMemo([bulk, param, hour, ...])` qui slice le snapshot in-memory côté JS. Plus aucun appel API au mouvement du slider ou changement de param.
  - **Fix backend** (`severe.py`) : `_save_bulk_to_disk_async` wrappe l'écriture sync dans `asyncio.to_thread`, `_get_or_refresh_bulk` lance la persistance en `asyncio.create_task` (fire-and-forget) — la requête HTTP ne bloque jamais sur l'I/O disque (critique sur Atom). `_save_bulk_to_disk` catch explicitement `PermissionError` et `OSError` avec log warning, jamais raise — fallback gracieux en in-memory only si www-data n'a pas les droits sur `cache/`.
  - **Nouveau endpoint** : `GET /api/weather/severe/grid/bulk` retourne le snapshot complet (192 locs × 48h × 9 params, ~450 KB).
  - **Validé testing agent (iteration_29.json) — 100%** : mount = 1 seul appel bulk (legacy `grid?param=X&hour=Y` à 0), slider 8 positions = 0 nouveau appel, switch 5 params = 0 nouveau appel.

- **[2026-02-28] Phase 35 — Bulk Fetch & Local Storage (architecture stricte demandée par user)** :
  - **Cause racine définitivement réglée** : avant chaque mouvement de slider/param pouvait déclencher un appel Open-Meteo → rate-limit 429 récurrent. Maintenant : **1 seul appel** ramène TOUS les params × TOUTES les heures × TOUS les 192 points d'un coup (~448 KB JSON), persisté sur disque dans `/app/backend/cache/grid_bulk.json`. Les requêtes (param, hour) sont des pures slices in-memory.
  - **Nouveau dans `severe.py`** : `_fetch_bulk_impl`, `_get_or_refresh_bulk` (lock + double-check + fallback disque + stale fallback), `_compute_param_values`, `_slice_bulk`, `get_bulk_status`. Écriture atomique tempfile+rename. TTL 600s.
  - **Nouveau endpoint diagnostic** : `GET /api/weather/severe/grid/status` (âge, fraîcheur, in_memory/on_disk, n_hours, run_iso).
  - **Frontend NON modifié.**
  - **Validé testing agent (iteration_28.json)** : 100% backend + frontend.
    - Cold start : 1 appel upstream, 12 vars hourly
    - Burst 50 requêtes variées : **0 appel upstream**, avg 107.6ms / max 187.5ms
    - Restart backend avec cache disque : 0 upstream, 112ms
    - Frontend stress : 0 badge ambre, 0 ErrorBoundary, 0 console error

- **[2026-02-28] Fix racine rate-limit Open-Meteo (carte Prévisions vide passée H+4)** :
  - **Cause racine** : cache indexé par `(param, hour_offset)` → 9 × 48 = 432 clés distinctes. Chaque mouvement du slider = nouvel appel multi-location → Open-Meteo 429 → `_degraded` → carte vide. L'iteration_26 ne faisait que masquer le crash, pas régler la cause.
  - **Fix backend** (`severe.py`) : `fetch_severe_grid` refactoré — 1 seul appel par `param` qui ramène les 48 heures d'un coup, cache TTL 600s par `param` uniquement. Le `hour_offset` devient une simple indexation post-cache → après le premier appel, le user peut scrubber le slider H+0→H+47 sans aucun appel API supplémentaire. Idem `fetch_temp_profile` cache par `(lat,lon)`.
  - **Fix backend** (`weather.py`) : `get_with_retry` durci — retries 2→4, backoff exponentiel 1/2/4/8 s (worst case ~15s). Absorbe les 429 transients.
  - **Frontend NON modifié** (consigne stricte de l'user).
  - **Validé testing agent** (iteration_27.json) — 27/27 pytest backend + 100% frontend stress test. Vraies données 192 points pour les 9 params, valeurs physiques cohérentes, profil vertical -37°C à 300hPa. Plus de badge ambre.

- **[2026-02-28] Fix crash FranceMapPanel `lats is undefined` (preview overlay rouge + Kimsufi page blanche)** :
  - Backend `server.py:_degraded` étendu pour les cas `severe`, `severe-grid`, `severe-profile` → renvoie maintenant des arrays vides au lieu d'un payload sans clés.
  - Frontend `FranceMapPanel.jsx` : `valueAt` + rendu `IdwOverlay` + `.map(favorites)` guardés avec `Array.isArray(grid.lats) && grid.lats.length > 0`. Badge ambre `Données indisponibles pour ce paramètre/échéance` non-bloquant en cas de payload dégradé.
  - Nouveau `components/ErrorBoundary.jsx` wrappant `FranceMapPanel` et `VerticalProfileChart` dans `PrevisionsPage.jsx` → plus jamais de white screen en prod, fallback card avec bouton "Réessayer".
  - Validé par testing agent (iteration_26.json) — 100% backend + frontend, 2 régressions guard (arrays vides + clés manquantes) PASS.

- **[2026-02-28] Purge branche `Testing` + retrait `sudo`** : `install.sh` et `upgrade.sh` ont maintenant `BRANCH="Version_With_Detector"` **hardcodé** (plus de fallback `${BRANCH:-...}`, plus possible de redéployer sur `Testing` par accident). Tous les `sudo ` ont été retirés des scripts et de `DEPLOY.md` (Kimsufi/OVH est déjà root par défaut). Validé par testing agent (iteration_25.json) — 13/13 critères PASS, `bash -n` OK, git status scope-limited aux 3 fichiers.

- **[2026-02-28] Fix UX message d'erreur Prévisions** : amélioration de `PrevisionsPage.jsx`, `FranceMapPanel.jsx` et `VerticalProfileChart.jsx` pour distinguer un 404 (endpoint absent côté backend) d'une autre erreur. En cas de 404 sur `/api/weather/severe`, affichage de la procédure shell de remediation directement à l'écran. Validé par testing agent (iteration_24.json, 100%) — preview nominal OK + 404 simulé affiche le bon message.
  - **Diagnostic VPS Kimsufi** : le backend tournait sur la branche github `Testing` au lieu de `Version_With_Detector` → routes severe/grid/profile, reports/bulletin, share/snapshot etc absentes. **Fix utilisateur** : `sudo BRANCH=Version_With_Detector bash /opt/storm-monitor/upgrade.sh`.

- **[2026-02-27] Rollback calque nuages → NASA MODIS Terra** : Après plusieurs essais de filtres CSS sur Meteosat MSG (`blur` 3/5/18/30 px ± contrast), abandon du calque géostationnaire à cause de sa résolution native trop faible (~3 km/px) qui crée une grille de gros blocs inexploitables à l'échelle 20 km. Restauration du calque NASA GIBS MODIS Terra (polar orbit, ~250 m/px) : haute résolution spatiale, contours nuageux organiques, pas de pixelation. App.css entièrement nettoyé de tous les filtres `.meteosat-smooth-tile`. Cadence : ~1 pass/jour, timeline 5 jours navigables.

- **[2026-06] Application Android (Capacitor + GitHub Actions)** : Frontend React embarqué dans un APK natif via Capacitor 7 (`fr.quentinastro.stormmonitor`, nom "Storm Monitor"). Projet `frontend/android/` committé, icône éclair/orage générée à toutes les densités (launcher + round + adaptive foreground + splash screens fond navy #1A1A2E). Workflow `.github/workflows/android-build.yml` : build React avec `REACT_APP_BACKEND_URL=https://storm-monitor.quentin-astro.fr` → `cap sync` → Gradle (Java 21, ubuntu-latest) → artifacts `storm-monitor-debug` (toujours) + `storm-monitor-release` signé (si secrets `KEYSTORE_BASE64/KEYSTORE_PASSWORD/KEY_ALIAS/KEY_PASSWORD` configurés). Doc complète dans `/app/ANDROID.md`. Vérifié en sandbox : build CRA prod + cap sync OK, URL Kimsufi bien embarquée dans le bundle, YAML valide. Compilation APK finale à valider sur GitHub Actions (pas de SDK Android en sandbox). L'utilisateur pourra fournir sa propre image d'icône plus tard.

- **[2026-06] Bouton Quitter natif + Release GitHub** : Fix workflow (yarn.lock + gradle-wrapper.jar jamais commités → cache CI plantait, corrigé + cache retiré). APK publié automatiquement en Release GitHub tag `android-latest` (téléchargeable depuis mobile, contrairement aux artifacts). Nouveau composant `NativeAppExit.jsx` : bouton flottant « Quitter » (Power → confirmation rouge 3.5s → exitApp) visible UNIQUEMENT dans l'APK (`Capacitor.isNativePlatform()`), + gestion du bouton/geste retour Android (`@capacitor/app` : historique back sinon exit). Vérifié : invisible sur web, plugin enregistré dans le projet Android.

- **[2026-06] Fix son mode soirée (jamais fonctionné depuis ~1,5 mois)** : Cause racine = `AudioContext` créé au moment de l'impact (hors geste utilisateur) → bloqué en état « suspended » par la politique autoplay des navigateurs/webview Android → silence total. Fix : nouveau `lib/thunderSound.js` avec AudioContext partagé + `unlockAudio()` appelé à l'ouverture du mode soirée et au clic sur l'icône son. Nouveau son de tonnerre réaliste synthétisé (craquement highpass + grondement lowpass ~1,6s) remplaçant le bip 880Hz. Son de confirmation immédiat quand on active l'icône son. Réparé aussi : encodage UTF-8 corrompu de NightStormMode.jsx (octet 0xb7). Vérifié : compile OK, mode soirée s'ouvre, toggle son OK, invisible régression web.

- **[2026-06] Notifications push natives Android (Firebase FCM)** : Nouveau `backend/fcm.py` (init lazy si `backend/firebase-admin.json` présent, sinon no-op silencieux ; envoi via `messaging.send_each_for_multicast` dans `asyncio.to_thread` pour Kimsufi Atom ; purge auto des tokens invalides — testé). `push.py send_to_all` relaie automatiquement toutes les alertes (transitions orage, impacts, test) vers FCM en plus du web push VAPID. Endpoints `POST /api/push/fcm/subscribe|unsubscribe`. Frontend `lib/push.js` : branche native Capacitor (`@capacitor/push-notifications`, canal Android « storm_alerts » importance max + son + vibration) derrière le même toggle « Push serveur (même fermé) ». `google-services.json` committée (config client, requise par le CI) ; clé admin dans `.gitignore` + exclusions rsync ajoutées à `install.sh`/`upgrade.sh` pour la préserver en prod. Testé e2e via curl : subscribe → envoi réel Firebase → purge token invalide OK. Doc Kimsufi dans ANDROID.md.

- **[2026-06] Root cause FCM "ne marche pas chez moi" identifiée** : `backend/firebase-admin.json` est gitignoré ET exclu du rsync d'`upgrade.sh` → il n'arrive JAMAIS sur le Kimsufi automatiquement. Le fichier n'existait qu'en sandbox. Procédure de déploiement manuel unique écrite dans `/app/PROCEDURE_FCM_KIMSUFI.md` (diagnostic `ls`, génération clé console Firebase, scp, chmod 600, upgrade.sh, vérif journalctl, nouvelle APK, test e2e bouton "Envoyer un test"). En attente d'exécution par l'utilisateur sur son serveur.

- **[2026-06] Diagnostic production "Test envoyé (0 appareils)"** : Vérifié en direct sur le Kimsufi via l'API publique → `fcm_available:false` = `firebase-admin.json` toujours absent du serveur (la chaîne téléphone→serveur fonctionne, tokens bien stockés/supprimés en base). Ajouts : endpoint public `GET /api/push/status` (fcm_available + compteurs tokens/subs) et toasts explicites dans `sendTestPush` (FCM désactivé serveur / aucun appareil / x/y délivrés). Action utilisateur restante : déposer la clé Firebase sur le Kimsufi (console Firebase → Comptes de service → scp → chmod 600 → restart).

- **[2026-06] Fix root cause FCM + observabilité Kimsufi** : (1) Découvert que l'unit systemd prod redirige stdout/stderr vers `/var/log/storm-monitor.err.log` → journalctl était inutilisable, toutes les procédures corrigées. (2) Bug réel corrigé dans `fcm.py` : `_init_tried` cachait l'échec définitivement si la clé apparaissait après le boot — init désormais retentée à chaque appel, testé (dépôt du fichier détecté sans restart). (3) `fcm.diagnose()` + `GET /api/push/status` enrichi (path, file_exists, valid_json, project_id, sdk_installed, last_error nommant le problème exact) — testé sur 4 cas d'échec. (4) `upgrade.sh` force pip si `firebase_admin` absent du venv. (5) Toast subscribe natif avertit si FCM désactivé côté serveur. `PROCEDURE_FCM_KIMSUFI.md` réécrite (logs fichiers + diagnostic curl).

- **[2026-06] Fix crash build prod "Can't resolve @capacitor/core"** : la dépendance était bien dans package.json/yarn.lock depuis le début, mais `upgrade.sh` ne lançait `yarn install` que si package.json changeait dans le diff courant → node_modules de prod périmé (deps Capacitor jamais installées). Ajout d'un garde-fou : vérification que chaque dépendance de package.json existe dans node_modules, sinon yarn install forcé (testé : dep manquante → forcé ; env sain → pas de faux positif). Déblocage immédiat côté user : `yarn install --frozen-lockfile && yarn build` manuel.

## 🔴 CONSIGNE UTILISATEUR STRICTE (2026-06) — GEL DE LA PRODUCTION
L'utilisateur a finalisé lui-même la mise en production (install manuelle de firebase-admin dans le venv, build, nettoyage). Le système est 100% opérationnel.
- INTERDICTION de modifier le backend sans demande explicite de l'utilisateur.
- INTERDICTION d'appeler l'API de production (https://storm-monitor.quentin-astro.fr) pour des tests/diagnostics — aucun POST subscribe/test.
- Ne proposer AUCUNE "réparation" non sollicitée. Attendre ses demandes.
- Audit sécurité réalisé : 4 findings P2 documentés (injection Mongo unsubscribe, /push/test non admin, pas de rate-limit subscribe, email admin exposé dans /api/health) — corrections NON appliquées, en attente de décision utilisateur.

- **[2026-07] Ordre de mission utilisateur — unicast + protection venv (SOUMIS EN RELECTURE, non déployé)** : (1) Fix purge FCM : `Requested entity was not found` (UnregisteredError) désormais reconnu → tokens d'anciennes APK purgés au 1er envoi, fin de la pollution des logs. (2) `/push/test` en unicast (`send_to_user`, filtre user_id) — les alertes orage restent broadcast volontairement. (3) `rebindToken()` au login (frontend) pour lier le token de l'appareil au compte. (4) `upgrade.sh` : venv PROTÉGÉ (pip uniquement via flag explicite `--with-deps`, sinon message informatif), anti-OOM `NODE_OPTIONS=--max-old-space-size=1024` sur yarn build. Testé sandbox : unicast prouvé (total=1 sur 2 tokens), purge prouvée, syntax bash OK, frontend compile. RÈGLE : l'utilisateur relit, valide et déploie lui-même (aucun push auto).

- **[2026-07] Fix bug critique : mutation des points d'analyse au changement de rayon (SOUMIS EN RELECTURE)** : cause racine dans `weather.py` — `sampling_grid` avait un pas dépendant du rayon (`step=max(4, r/4)`) → grille recalculée à des positions différentes à chaque rayon + cache indexé par rayon. Correctif : grille maîtresse ABSOLUE (maillage fixe 14 km, couverture 70 km, cache unique `zones-master`), sévérité calculée une fois par point, le rayon = pur filtre spatial (haversine). Agrégats (storm_active, max_cape) calculés sur le sous-ensemble filtré → alertes push inchangées sémantiquement. Prouvé sandbox : 9/13/37/71 points à 20/30/50/70 km, sous-ensembles stricts, sévérités identiques. Bonus : moins d'appels Open-Meteo (1 fetch partagé entre tous les rayons). FCM non touché (vérifié). Backend uniquement, API contract identique.

- **[2026-07] Fix backup .env "silencieusement" perdu (upgrade.sh, SOUMIS EN RELECTURE)** : cause = `cp -a` préservait le mtime (juin) du .env source → backup du jour invisible dans `ls -lt` ET supprimable par la rotation triée par mtime (`ls -1t`). Fix : `cp` simple (mtime = création), vérification `test -s` avec ERROR+exit si échec, `ls -l` du backup affiché, rotation triée par NOM (horodatage dans le nom). Prouvé par simulation : backup du jour conservé, 3 plus vieux purgés, 10 restants.

- **[2026-07] Densification maillage + chunking Open-Meteo (SOUMIS EN RELECTURE)** : grille maîtresse 60 km / pas 8 km = 177 points, découpés en lots de ≤85 (`ZONE_CHUNK_SIZE`) pour respecter la limite 100 coords/requête Open-Meteo, réponses concaténées dans l'ordre. Aide upgrade.sh corrigée (`ls -lta`). Testé : 21/45/121/177 points à 20/30/50/60 km, sous-ensembles stricts, sévérités invariantes, 70 km plafonné à la grille 60 (signalé à l'utilisateur), FCM intact.

- **[2026-07] Slider 60 km max + son tonnerre .wav mode soirée (SOUMIS EN RELECTURE)** : presets rayon 20-60 (70 retiré, aligné sur la grille maîtresse). Fichier utilisateur `public/sounds/thunder-strike.wav` (15,9s stéréo) joué à chaque nouvel impact en mode soirée via AudioContext partagé ; anti-superposition stricte (flag isPlaying + onended + timeout de sécurité), préchargement à l'ouverture du mode, repli synthétisé pendant le décodage. Vérifié : presets corrects en live, wav servi HTTP 200, compile OK. Note : édition RADIUS_STEPS perdue une 1re fois en batch parallèle, réappliquée et re-vérifiée.

- **[2026-07] Diagnostic "rien n'a changé en prod" + 2 fixes (PRÊTS À PUSHER)** : GitHub et /opt étaient à jour, backend prod à jour (177 pts vérifiés), mais build web prod daté du 10/07 — un run upgrade.sh avait pull puis planté avant le build (OOM), les runs suivants disaient "Déjà à jour" et sautaient yarn build. Preuve : /sounds/thunder-strike.wav servi en text/html (fallback SPA). Fix 1 : empreinte `build/.build-commit` comparée au dernier commit touchant frontend/ → rebuild forcé si périmé. Fix 2 : bouton son mode soirée muet car le flag anti-superposition bloquait les clics répétés → `playThunder(force)` coupe et relance (bouton), impacts toujours sans superposition. Procédure donnée : nettoyage artefacts Gemini dans /opt (yarn.lock, package-lock.json, keystore à l'abri), `rm -rf build` + upgrade.sh, vérif content-type du wav, APK v10 déjà complète pour le téléphone.

- **[2026-07] Son tonnerre v2 : FLAC utilisateur → MP3 universel (PRÊT À PUSHER)** : "Tonnerre 3 LaSonothèque" (11,2s) converti en MP3 192kbps (263 Ko) car décodage FLAC non garanti partout (exigence "son PARTOUT") ; remplace le .wav (supprimé). Bouton d'activation : attend désormais `ensureThunderBuffer()` avant de jouer → joue LE fichier utilisateur, plus le repli synthétisé. Testé en vrai navigateur : decodeAudioData OK 11,2s/2ch. Déploiement web réparé côté user (build 338s OK, wav servi en octet-stream = normal). Reste : push + upgrade.sh + APK v11.

- **[2026-07] Fix son impacts + label vent (PRÊT À PUSHER)** : (1) mode soirée — la règle cachée distance<30km bloquait le son des impacts visibles plus lointains ; désormais tout nouvel impact joue le tonnerre avec volume dégressif selon distance (0.9*(1-d/100), plancher 0.25), anti-superposition conservé. (2) calque vent — l'animation CSS wind-drift sur le conteneur écrasait le transform:rotate inline (rotation + label cassés) ; animation déplacée sur le SVG interne, rotation sur conteneur dédié, vitesse dans une pastille lisible "XX km/h" sous la flèche. Compile OK. NB sandbox : Open-Meteo 429 temporaire suite aux tests de grille (cache backend le gère).

- **[2026-07] Radar pluie : zoom libre + pas de dézoom forcé (PRÊT À PUSHER)** : suppression du zoomOverride=7 à l'activation de Pluie (la carte reste sur la zone affichée) ; tuiles RainViewer 512px (tileSize 512 + zoomOffset -1), maxNativeZoom 12 (au lieu de 256px/10) → zoom libre jusqu'à 18 avec agrandissement lissé, plus de tuiles grises/blocage. Vérifié en live : 16 tuiles 512px HTTP 200, zoom rue de Lourdes avec radar actif. Sécurité : les 4 correctifs P2 restent en attente à la demande de l'utilisateur (ne plus relancer le sujet).

- **[2026-07] Fix définitif radar pluie (PRÊT À PUSHER)** : cause réelle mesurée — RainViewer a restreint son cache public au zoom natif ≤7 (tuile image "Zoom Level Not Supported" à z≥8, en 256 et 512px ; sondage complet z5-13 effectué). Le correctif précédent (natif 12/512px) empirait donc. Réglage final : 256px, maxNativeZoom=7, Leaflet agrandit lissé jusqu'à 20 (comme le site de référence). Vérifié en live : zoom niveau rue → uniquement des requêtes z7, 0 erreur, 0 tuile d'erreur. Pas de dézoom au toggle Pluie (conservé).

- **[2026-07-19] Fix page Prévisions figée (PRÊT À PUSHER)** : données bloquées au 15/07 sur prod — cause : cache bulk local uniquement rafraîchi à la demande ; la nuit (quota Open-Meteo dispo, reset 00:00 UTC) aucune requête → pas de refresh ; le jour quota épuisé (429, ~63k appels/j par la grille 177 pts vs 10k gratuits) → stale servi silencieusement. Correctif : `bulk_refresher_loop()` autonome (30 min, 24h/24) régénérant bulk France + prévisions 48h Lourdes sans visite utilisateur + `fetched_at` exposé dans /weather/severe + logs "Refresher :". Prouvé en sandbox : dernière heure = J+48. RESTE (archivé, non fait) : réduire la conso quota de la grille zones/watcher ; nuages EUMETSAT WMS (option 1 validée d'intérêt, en attente).

- **[2026-07-19] Architecture "bulk local" généralisée zones+vent (PRÊT À PUSHER)** : sur directive utilisateur ferme (1 fetch nocturne → fichier cache → journée servie SANS API). Nouveau `get_zones_bulk` (177 pts × 48h × 7 vars, chunks ≤85, TTL 6h, persisté `cache/zones_bulk.json`, stale fallback) rafraîchi par le refresher autonome ; `fetch_storm_zones` et `fetch_wind_grid` = pures découpes locales à l'heure courante (aucun appel réseau à la consultation). Budget API : ~63k/j → ~2k/j (plafond 10k). Cause du calque vent vide : 429 en journée → 0 flèche ; réglé par le bulk. Vérifié en live : refresher OK, 21 zones + 21 flèches avec pastilles km/h + animation + rotation (screenshot), fichier disque 249 Ko. Foudre reste temps réel (Blitzortung WS).

- **[2026-07-19] Vent repassé en DIRECT sur demande utilisateur (PRÊT À PUSHER)** : `fetch_wind_grid` = appel `current` Open-Meteo en direct sur les points de la grille dans le rayon (cache anti-spam 10 min), repli automatique sur la découpe du bulk local si 429/panne (`source: live|cache_local`). Vérifié : source live, 21 flèches, mesures temps réel. Zones/carte restent sur bulk local.

## 📝 Trace archivée — historique de la grille (demande utilisateur du 19/07)
- Exigence d'origine : grille ABSOLUE (état d'un point invariant au rayon ; rayon = filtre spatial pur).
- v1 : pas 14 km / couverture 70 km → 9 points seulement à 20 km → trop pauvre.
- v2 (actuelle) : pas 8 km / plafond 60 km = 177 points (21 à 20 km), découpés en lots ≤85 (limite Open-Meteo 100 coords/requête), slider plafonné à 60.
- Piste si retour à 70 km souhaité : garder pas 8 km → ~240 points (3 lots), budget bulk ~960 appels/j à 4 refreshs — faisable sans exploser le quota.

- **[2026-07-19] RÈGLE DÉFINITIVE cache vs live (utilisateur)** : le cache journalier = UNIQUEMENT page Prévisions + carte France. Tout le reste = DIRECT LIVE (zones carte via `_fetch_zones_live` chunked + _cached 240s, vent live 10 min, pluie RainViewer, foudre WS). Le snapshot bulk local ne sert plus que de : (1) repli en cas de panne Open-Meteo (`source: cache_local`), (2) source du guetteur d'alertes (`fetch_storm_zones_local`, 0 appel API 24h/24 — c'était lui le dévoreur de quota). Vérifié : zones et vent répondent `source: live`. PRÊT À PUSHER.

- **[2026-07-19] Panne APK "plus de données" + APK non générée** : diagnostic — GitHub à jour (push 14:18) mais prod NON déployée (degraded:true, quota du jour épuisé par l'ancien code) ; l'APK n'y est pour rien. Fix workflow : suppression du filtre `paths: frontend/**` → chaque push déclenche désormais la build APK (+ rappel du déclenchement manuel Actions→Run workflow). Consigne donnée : Save to GitHub → upgrade.sh → reprise complète des données après le reset quota (~00h UTC), puis conso ~2k/j.

- **[2026-07-19] REFONTE FINALE zones/vent — 9 points, 100 % live, zéro cache (PRÊT À PUSHER)** : sur ordre strict utilisateur après 429. Supprimé TOUTE la machinerie bulk zones (grille maîtresse 177 pts, `get_zones_bulk`, `fetch_storm_zones_local`, `cache/zones_bulk.json`, chunking, repli stale). Nouveau `grid_9()` : 3×3 = 9 points (pas = rayon/√2, coins sur le cercle). `fetch_storm_zones` + `fetch_wind_grid` = UNE requête globale Open-Meteo (9 coordonnées), sans `_cached`, sans repli — erreur propre si 429/panne (choix utilisateur explicite). Guetteur d'alertes = 100 % Blitzortung (≥2 impacts réels <15 min dans le rayon = orage actif, 0 appel Open-Meteo). Refresher de fond ne touche plus QUE les Prévisions (bulk France 80 pts + 48h Lourdes). Frontend : plus AUCUN polling auto zones/vent (suppression intervals REFRESH_MS 2 min, overlay favoris 30 s, vent 5 min) — mise à jour uniquement au chargement carte / bouton Actualiser / changement de zone. Impacts foudre restent en quasi temps réel (15 s, WS local). Vérifié en sandbox : 9 zones live (fetched_at différent à chaque appel = zéro cache), 9 flèches vent live, prévisions 48h OK, carte affiche les 9 points (screenshot). Budget quota : ~9 appels pondérés par consultation carte, plus aucune conso de fond hors Prévisions.

- **[2026-07-19] Grille FIXE 5×5 = 25 points (validation config stable utilisateur) (PRÊT À PUSHER)** : `grid_25()` remplace grid_9 — TOUJOURS 25 points quel que soit le rayon (20→60 km), seul l'espacement change (pas = rayon/(2√2), coins sur le cercle). Zones + vent = 1 requête globale Open-Meteo (25 coordonnées), zéro cache, zéro polling de fond. Blitzortung reste prioritaire pour les impacts ; les 25 points servent uniquement au fond convectif. Testé (testing agent iter32) : 25 zones @20km ET @60km, 25 flèches vent, fetched_at différent à chaque appel.

- **[2026-07-19] Badge fraîcheur données Open-Meteo (PRÊT À PUSHER)** : nouveau `DataFreshnessBadge.jsx` (data-testid='data-freshness-badge') en haut de carte — âge exact des données zones (« Open-Meteo · il y a X s/min/h »), vert <5 min, ambre <30 min, rouge ≥30 min ou aucune donnée (= repérage instantané d'un souci de quota). Tick 15 s.

- **[2026-07-19] MIGRATION CRA → VITE 8 TERMINÉE (PRÊT À PUSHER)** : react-scripts/craco/cra-template supprimés ; vite 8.1.5 (rolldown) + @vitejs/plugin-react. `index.html` à la racine, `src/index.jsx` + `src/App.jsx` (renommés), `vite.config.js` (port 3000, allowedHosts, outDir='build' → compatible capacitor webDir + upgrade.sh sans modification, define process.env.REACT_APP_BACKEND_URL/PUBLIC_URL → aucun changement de code applicatif ni de .env). Build prod : 2,3 s (vs plusieurs minutes CRA), RAM minime — parfait pour le Kimsufi Atom. `yarn build`/`yarn start` inchangés → workflow GitHub Actions APK et upgrade.sh fonctionnent tel quel. Régression complète testing agent iter32 : 11/11 backend, 6/6 pages (/,/vigilance,/grele,/previsions,/replay,/detector,/historique), assets fonts/sounds/geo 200, 0 erreur console, 0 polling zones confirmé sur 20 s.

- **[2026-07-19] Gestionnaire dynamique de proxies anti-429 (PRÊT À PUSHER)** : nouveau `backend/proxy_manager.py` + `proxies.json` (liste `[{ip, port, type}]`, éditable à chaud — rechargé sur modification, format dans `proxies.example.json`). Logique : (1) priorité IP principale Kimsufi ; (2) sur 429 Open-Meteo → health-check parallèle de tous les proxys non suspects (ping léger Open-Meteo 1 point, timeout 5 s, lent/mort = ignoré) → bascule immédiate sur le plus rapide ; (3) rotation sticky 30 min puis retour IP principale ; (4) auto-maintenance : proxy en erreur (hors 429) marqué « suspect » 15 min et écarté. Intégré dans `get_with_retry` (weather.py) → couvre TOUS les appels Open-Meteo (zones, vent, prévisions, bulk France). Diagnostic : `GET /api/proxy/status` (IP masquées). Testé : 5/5 tests unitaires (liste vide→direct, proxys morts ignorés, suspect, sticky+expiration, ping 200), endpoints zones/severe/status OK en live. proxies.json livré VIDE — l'utilisateur y ajoute ses propres proxys sur le Kimsufi.

- **[2026-07-19] Persistance définitive de proxies.json (PRÊT À PUSHER)** : cause racine — le fichier était TRACKÉ dans git avec `[]`, donc le stash/pull/reset de upgrade.sh restaurait la version vide du dépôt par-dessus la config admin. Correctif 3 volets : (1) `git rm --cached backend/proxies.json` + `.gitignore` → git ne touche plus jamais ce fichier ; (2) `upgrade.sh` : sauvegarde AVANT toute opération git (source prioritaire /opt, sinon /var/www ; seule une liste JSON non vide est considérée comme config) + restauration APRÈS (avec `git rm --cached` de nettoyage anti-conflit transition tracké→non-tracké) + backup horodaté rotation 10 dans `/var/www/.../backend/.proxies.backups/` + exclude rsync du dossier backups ; le rsync propage ensuite /opt → /var/www ; (3) même protection dans `install.sh`. Testé : bash -n OK sur les 2 scripts, simulation complète cycle sauvegarde→écrasement git→restauration (4 proxys intacts), cas liste vide ignoré, /api/proxy/status OK. Zéro intervention manuelle aux prochains upgrades.

- **[2026-06 session courante] Fallback Xweather (Vaisala) OPÉRATIONNEL (PRÊT À PUSHER)** : `backend/xweather.py` (client fallback `/forecasts/{lat},{lon}` filter=1hr, token combiné `XWEATHER_COMBINED_TOKEN` splitté en client_id/client_secret au runtime) + try/except dans `weather.py` (`fetch_storm_zones` L544, `fetch_wind_grid` L600) : toute exception Open-Meteo (429/timeout/ConnectError) → bascule Xweather si configuré, même schéma JSON, `source: "xweather-fallback"`. Testé : simulation panne Open-Meteo → 25 zones + 25 flèches via Xweather OK ; chemin normal `source: live` intact. `install.sh` : `XWEATHER_COMBINED_TOKEN=""` ajouté au template .env premier install ET à `ensure_env_var` (préservé aux upgrades). Le faux-négatif précédent (`is_configured()` False) venait du script de test sans `load_dotenv()` — le code prod était correct.

- **[2026-06 session courante] Qualité de l'air + Radar X (Xweather) (PRÊT À PUSHER)** : (1) `GET /api/airquality?lat&lon` — AQI US EPA via Xweather `/airquality`, cache serveur 30 min, catégorie traduite FR ; carte `AirQualityCard.jsx` (data-testid `airquality-card`) sur /previsions sous le profil vertical : badge AQI coloré, polluant dominant marqué ◂, barres par polluant (O3, PM2.5, PM10, CO, NO2, SO2). (2) `GET /api/xweather/radar/{z}/{x}/{y}.png` — proxy tuiles radar Xweather (clé masquée serveur), cache mémoire 5 min (max 600 tuiles), zoom limité 3-12 ; nouveau toggle « Radar X » (data-testid `toggle-xradar`) dans le panneau couches de la carte principale, exclusif avec Nuages/Pluie, zéro conso quota tant que désactivé. RainViewer (« Pluie ») conservé tel quel. Testé : AQ live (AQI 55 modérée), tuiles 200 via proxy, zoom 13 → 400, toggle UI vérifié par screenshot.

- **[2026-06 session courante] Animation timeline Radar X (PRÊT À PUSHER)** : le toggle « Radar X » a désormais la même timeline animée que RainViewer — 6 images sur la dernière heure (offsets AMP `-50min` → `current`, pas de 10 min), slider + bouton play/pause réutilisés, label heure locale (« temps réel » sur l'image courante). Route élargie `GET /api/xweather/radar/{z}/{x}/{y}/{offset}.png` avec whitelist d'offsets (hors liste → 400), cache tuiles clé z/x/y/offset. Testé : 3 offsets 200 via proxy, -60min/invalide → 400, slider max=5, animation vérifiée par screenshot (frame 0→3 en lecture).

- **[2026-06 session courante] Prévision radar +10→+30 min (PRÊT À PUSHER)** : timeline Radar X étendue à 9 frames (-50 min → +30 min, pas de 10 min). Offsets futurs (`+10min/+20min/+30min`) routés côté backend vers la couche Xweather `fradar` (radar prévisionnel), passé/présent sur `radar` observé. Curseur initial calé sur « temps réel » (index 5) et non plus la dernière frame ; labels futurs « +10 min ▸ » ; source « -50 min → +30 min (prévision) ». Testé : +10/+20/+30 → 200 via proxy, +40min → 400, UI vérifiée par screenshot (slider max=8, init=5).

- **[2026-07-23] Fix mobile boutons couches + bascule radar-global (PRÊT À PUSHER)** : (1) Panneau couches mobile : les 5 boutons passaient en débordement horizontal (Trajet coupé) → `flex-wrap` + `basis-1/3 grow` quand `isMobile` = 2 lignes (Nuages/Pluie/Radar X puis Vent/Trajet pleine largeur). Vérifié viewport 390px : Trajet bord droit = 390 ≤ 390. (2) Radar X : couche `radar` remplacée par `radar-global` pour le passé/présent — la doc Xweather confirme que `radar` ne couvre PAS le sud de la France (seulement « Northern France », Allemagne, UK…) d'où tuiles vides à Lourdes. `radar-global` = radar réel + dérivé satellite mondial. IMPORTANT (expliqué à l'utilisateur) : même radar-global reste bien moins sensible que RainViewer (composite OPERA/Météo-France/AEMET) en Europe du Sud — test comparatif : cellule Catalogne visible RainViewer (3124 px) mais absente de radar-global (seuls échos mer Ligure). Pas un bug — limitation données Xweather. RainViewer reste la référence pluie observée ; Radar X vaut surtout pour la prévision +30 min (fradar).

- **[2026-07-23] Option A exécutée : suppression Radar X + badge pluie imminente (PRÊT À PUSHER)** : (1) Bouton « Radar X » supprimé du panneau couches + route backend tuiles supprimée (404 vérifié) → zéro conso crédits Xweather possible via tuiles ; fallback Open-Meteo→Xweather et qualité de l'air CONSERVÉS (testés). (2) Timeline Pluie : code prêt pour frames nowcast RainViewer (marquées ▸, curseur calé sur dernière observée) MAIS découverte : RainViewer a retiré le nowcast de l'API gratuite au 01/01/2026 (FAQ transition officielle) — le code se réactivera seul s'ils le remettent ; libellé source dynamique. (3) NOUVEAU badge « pluie imminente » sur le Dashboard (`RainNowcastBadge.jsx`, data-testid `rain-nowcast-badge`, au-dessus de Conditions actuelles) : `GET /api/weather/rain-nowcast` → Open-Meteo `minutely_15` (AROME 1,5 km), 8 pas de 15 min (2 h), 1 point (le centre suivi), refresh 5 min. 3 états : « Pluie en cours » (bleu plein) / « Pluie dans ~X min · Y mm » (bleu clair) / « Pas de pluie prévue · 2 h » (gris). Testé : API OK, badge visible desktop.

- **[2026-07-26] Thème graphique orage — image éclair en fond (PRÊT À PUSHER)** : `body::before` fixe (compatible WebView Android/APK, contrairement à background-attachment:fixed) avec `/frontend/public/storm-bg.jpg` (éclair violet nuit, 1264×848, 80 Ko optimisé). Pages : voile translucide `bg-slate-50/70` sur les 10 racines de pages (Dashboard, Vigilance, Grêle, Prévisions, Replay, Detector, DetectorTune, Historique, VerifyEmail, Admin) ; sidebar Dashboard `bg-white/90`. Cartes/panneaux blancs restent opaques = lisibilité conservée. NOTE : l'image exacte fournie par l'utilisateur n'était pas synchronisée dans le stockage des assets (le fichier hashé récupéré était un ancien screenshot du dashboard — d'où un fond « fantôme » corrigé) → image équivalente générée (Nano Banana). L'utilisateur peut remplacer `/frontend/public/storm-bg.jpg` par son fichier original s'il préfère. Vérifié desktop + mobile 390px.

- **[2026-07-26] Fix thème mobile — transparence des fenêtres (PRÊT À PUSHER)** : sur mobile/APK les cartes pleine largeur masquaient totalement le fond. Correctif : surcharge globale `.bg-white → rgb(255 255 255 / 0.86)` dans index.css (placée après @tailwind utilities, l'ordre source gagne) + sidebar Dashboard `bg-white/90 → /80`. L'éclair transparaît désormais à travers toutes les fenêtres sur mobile ET desktop, lisibilité conservée. Vérifié viewport 390px (dashboard + prévisions).

- **[2026-07-26] Persistance foudre Mongo + heures orageuses réelles + Replay par zone (1A/2B/3C validés user, PRÊT À PUSHER)** :
  (1) `lightning.py` : collecte élargie 120→300 km (Toulouse/Bordeaux/Perpignan couverts), buffer mémoire 5000→20000, persistance MongoDB collection `strikes` (flush batch 10 s pour ménager le SSD, index TTL `dt` 30 j vérifié, index `ts`), rechargement des 24 h en mémoire au démarrage (survit à upgrade.sh), `strikes_between()` pour requêtes multi-jours. Simulés non persistés.
  (2) Heures orageuses réelles : `/weather/history` (+param radius_km) overlay impacts mémoire → `strike_count` par heure, `is_storm=true` si ≥5 impacts/h (STORM_HOUR_MIN_STRIKES=5, cohérent Replay) ; `/weather/history-days` (+radius_km) overlay Mongo → `strike_count`/jour, `storm_hours=max(code OMM, heures à ≥5 impacts)`. weather.py retourne `utc_offset_seconds` (conversion heure locale). Zéro changement frontend charts (is_storm/storm_hours réutilisés).
  (3) Replay par zone : `/replay/events` → check couverture (covered = dist_Lourdes + radius ≤ 300), réponse `coverage{covered, collect_radius_km, distance_from_lourdes_km}` ; ReplayPage suit le 1er favori de l'utilisateur connecté (comme Dashboard), textes dynamiques, encart ambre « Zone hors couverture » (data-testid replay-coverage-warning).
  (4) `/app/EVOLUTIONS_FUTURES.md` créé : 18 propositions classées (Collaboratif C1-C5, Données D1-D4, Confort U1-U5, Technique T1-T4).
  TESTS (seed synthétique puis nettoyé) : rechargement 12/20 strikes <24h ✅, heure 15:00 orageuse (12 impacts) ✅, jours 24+26 juil. orageux 2/8 ✅, replay Lourdes 1 épisode 12 impacts/18.3 min ✅, Toulouse couvert 132.9 km ✅, Grenoble non couvert 515 km ✅, UI Replay vérifiée. NB : les erreurs WS Blitzortung dans l'env de dev sont préexistantes (réseau sandbox) — OK sur le Kimsufi.

- **[2026-08-02] Vidéo Replay centrée sur la zone surveillée + fix bandes noires (PRÊT À PUSHER)** : (1) L'export MP4 des vrais épisodes est désormais centré sur la ZONE SURVEILLÉE de l'utilisateur (1er favori) avec SON rayon Dashboard (20-60 km, persisté en localStorage `storm.radius`) — plus le barycentre des impacts. Les impacts sont récupérés sur le rayon de détection (70 km min ×1.2) autour de la zone → compteur cohérent (fini le « 0/9 vs 13 impacts »). `video_export.py` : nouveau param `view_radius_km` (champ de vue) distinct du cercle. Les DÉMOS restent centrées sur l'orage reconstitué (Pyrénées) — texte de la section clarifié « accessibles quelle que soit votre zone ». (2) BUG PRÉEXISTANT corrigé : le fond de carte assemblé pouvait être plus petit que le cadre 720×720 (bandes noires + carte décalée coin haut-gauche, visible dans la vidéo du user) → calcul des tuiles basé sur le bbox PIXEL du cadre ±1 tuile + zoom auto-ajusté au rayon. (3) ffmpeg installé dans l'env de dev (déjà provisionné par install.sh sur Kimsufi). TESTS e2e : vidéo générée avec seed 12 impacts à 55 km sud — cercle 20 km centré Lourdes au milieu du cadre, impacts visibles au sud, 11/11, plein cadre sans bande noire (frame extraite vérifiée). Seeds nettoyés. Persistance réelle confirmée : 38 vrais impacts en base (orage 02/08), 30 rechargés au restart.

- **[2026-08-03] Fix vigilance : couleur jaune + niveau bannière (PRÊT À PUSHER)** : (1) Couleur vigilance jaune `#F59E0B` (ambre orangé) → `#FFCC00` demandé par user : `LEVEL_COLORS[2]` backend vigilance.py (propage pastilles/légende/carte épinglée via API) + style carte Leaflet VigilancePage (`fillColor #FFCC00`, contour `#CC9F00`) + textes « jaune » de la bannière en `#CC9F00` (doré foncé lisible). Les teintes ambre de MapPanel/NightStormMode (impacts foudre) volontairement non touchées. (2) La bannière Dashboard affichait `overall_level` = max(65 + 6 voisins) → un voisin orange (31/09) affichait « VIGILANCE ORANGE » alors que le 65 était jaune. Corrigé : la bannière utilise `departements[id=65].max_level/max_color/max_label`. Vérifié à l'écran : « VIGILANCE · JAUNE / Soyez attentif », pastilles voisines jaunes vs orange correctes.

## [2026-08-03] HOTFIX PROD — 4 causes racines du "tout est cassé" après upgrade (PRÊT À PUSHER)
1. **Blitzortung mort (prod ET sandbox, même erreur)** : depuis ~début août, les serveurs Blitzortung redirigent vers leur page d'accueil les clients WebSocket sans en-tête `Origin` (erreur « https://www.blitzortung.org/ isn't a valid URI ») — ce n'était PAS le réseau sandbox ni l'upgrade. Fix : `origin="https://map.blitzortung.org"` dans `websockets.connect()` (lightning.py). Prouvé en live : 331 strikes reçus, 67 en zone, 0 erreur après restart.
2. **requirements.txt pollué (freeze sandbox)** : contenait `emergentintegrations` (404 sur PyPI → vérifié) + ~120 paquets inutiles (litellm, boto3, huggingface…) → `pip install -r` plantait FORCÉMENT sur le Kimsufi → `upgrade.sh --with-deps` mourait en plein milieu. Fix : requirements.txt réécrit, 22 deps réelles uniquement (résolution 100% PyPI public vérifiée par dry-run).
3. **Node 20 < 20.19 incompatible Vite 8** : install.sh installait Node 20 figé ; Vite 8 exige ≥20.19 ou ≥22. Un build raté VIDAIT build/ → site blanc (« l'appli ne se charge plus »). Fix : install.sh → Node 22 ; upgrade.sh → garde-fou version Node AVANT yarn install/build avec message clair (commandes de mise à jour affichées).
4. **Build destructif** : upgrade.sh buildait directement dans build/ → échec = site blanc. Fix : build dans `build.new` + vérif index.html + swap atomique → l'ancien build reste servi si le nouveau échoue. Testé sandbox (build 3.9s, swap OK).
**Procédure user Kimsufi** : Save to GitHub → `bash /opt/storm-monitor/upgrade.sh --with-deps` (si erreur Node : exécuter les 2 commandes affichées puis relancer).

## [2026-08-03 soir] ORDRES UTILISATEUR APPLIQUÉS — Atom D425 + suppression replay favoris (PRÊT À PUSHER)
**Contexte** : le serveur a replanté après l'upgrade (logs figés, status "running" mensonger = symptôme typique d'un crash-loop silencieux type `Illegal instruction` sur l'Atom D425, ou build frontend incompatible). L'utilisateur a posé des RÈGLES ABSOLUES → gravées dans `/app/memory/kimsufi_constraints.md` :
- Kimsufi OVH Intel ATOM D425 (pas de SSE4/AVX) → JAMAIS de paquets récents/binaires modernes, uniquement versions stables précompilées manylinux2014.
- JAMAIS de paquets sandbox (`emergentintegrations`…) dans requirements.txt.
- Les tests sandbox ne valident RIEN pour son serveur → toujours fournir un bloc de vérification à exécuter par l'utilisateur (pas d'accès SSH).
**Actions** :
1. **Fonctionnalité "replay par ville favorite" SUPPRIMÉE** (ordre user) : ReplayPage.jsx revient à Lourdes-only (plus de listFavorites/zone/coverage), VideoExportDialog sans prop zone (centrage sur le centroïde de l'épisode, rayon 70), backend `/replay/events` sans params lat/lon ni bloc coverage. Le fix Blitzortung Origin est CONSERVÉ (sans lui : zéro impact foudre, prouvé).
2. **Stack rétrogradée Atom-safe** : Vite 8→**5.4.20** + plugin-react 4.7.0 (compatible Node 20 existant du serveur, **Node 22 banni de l'Atom**) ; install.sh re-pointe Node 20 ; garde upgrade.sh assoupli à Node ≥18. requirements.txt re-pinné génération 2024 éprouvée : pydantic 2.6.4, websockets 12.0, pillow 10.4.0, shapely 2.0.7, cryptography 42.0.8, pywebpush 1.14.1, reportlab 4.2.5, httpx 0.28.1 (exigé par firebase-admin 7.5.0, pur Python), firebase-admin 7.5.0 conservé (prouvé sur son serveur en juin).
3. **Testé sandbox avec ces versions exactes** : login JWT ✅, vigilance dynamique 22 ✅, 25 zones (fallback Xweather) ✅, PDF bulletin ✅, severe ✅, Blitzortung websockets 12 + origin ✅ (319 strikes), build Vite 5 en 10 s ✅, page Replay Lourdes-only ✅.
**Procédure user** : Save to GitHub → `bash /opt/storm-monitor/upgrade.sh --with-deps` (pip DOWNGRADE le venv vers les versions sûres). Bloc diagnostic SIGILL fourni dans kimsufi_constraints.md si ça persiste.

## [2026-08-03 nuit] FIX DÉFINITIF upgrade.sh — conflit stash pop + exigences user (PRÊT À PUSHER)
**Panne** : sur le Kimsufi, le `stash pop` d'upgrade.sh est entré en conflit → marqueurs `<<<<<<<` laissés dans requirements.txt ; l'ancienne restauration `git checkout -- fichier` échoue silencieusement sur un fichier en conflit (`2>/dev/null || true`) → rsync a propagé le fichier corrompu → pip a explosé à l'étape 5.
**Correctifs upgrade.sh (tous simulés/prouvés en repo git de test)** :
1. Auto-heal au démarrage : `git ls-files -u` non vide → `reset --hard origin/BRANCH` + stash drop (le clone /opt de l'utilisateur actuellement en conflit sera réparé automatiquement au prochain run).
2. Stash pop en conflit → reset hard + drop (plus jamais de marqueurs laissés en place).
3. Restauration deps via `git checkout HEAD --` (fonctionne sur fichiers unmerged).
4. Garde anti-marqueurs de conflit sur requirements.txt/package.json avant pip/yarn.
5. **Contrôle CPU demandé par l'utilisateur** : affichage CPU+flags (SSE4.2/AVX) en en-tête ; après pip, import de chaque module binaire — rc=132 (Illegal instruction) → ERROR nommant le paquet exact incompatible CPU.
6. **Sonde santé réelle** post-restart : curl /api/health (12×2 s) — systemd "active" ne suffit plus ; échec → dump des 25 dernières lignes du err.log.
**install.sh** : Node existant ≥18 CONSERVÉ (le Kimsufi tourne en **Node v26.5.0 prouvé fonctionnel** — info user ; plus aucun downgrade forcé). NB : install.sh détectait déjà l'AVX pour choisir MongoDB 8 vs 4.4.
**Réclamation user** transmise : coordonnées support fournies (support@emergent.sh + Job ID).

## [2026-08-03 nuit-2] Contrôle CPU EMPIRIQUE systématique (PRÊT À PUSHER)
Suite au relevé réel des flags CPU par l'utilisateur (plafond **SSSE3** — aucun sse4_1/sse4_2/popcnt/avx, consigné dans kimsufi_constraints.md) :
- upgrade.sh n'affiche plus une supposition mais le **plafond SIMD réellement détecté** (`sse2/ssse3/sse4_2/avx` depuis /proc/cpuinfo) + bannière « MODE CPU ANCIEN » si sse4_2 absent.
- Nouvelle fonction `check_cpu_binaries()` : import réel de chaque module binaire avec le python du venv déployé, rc=132/139 → ERROR nommant le paquet + **exit AVANT le systemctl restart** (l'ancien process reste vivant, le site ne tombe pas). Appelée SYSTÉMATIQUEMENT à l'étape 8 (avec ou sans --with-deps).
- pip : `--prefer-binary` (jamais de compilation source lourde sur l'Atom).
- Prouvé par simulation : module simulé en SIGILL → détecté nommément, restart bloqué (exit 1) ; cas nominal → ✓ et poursuite.

## [2026-08-03 nuit-3] Diagnostic DÉFINITIF via screenshots user : SIGILL confirmé + 2 défauts upgrade.sh corrigés (PRÊT À PUSHER)
**Preuve (journalctl)** : `Main process exited, code=dumped, status=4/ILL` en boucle (restart counter 28+) — un paquet Python du venv crashe en Illegal instruction sur le SSSE3. **Le venv contient encore les wheels récentes du 1er --with-deps** (pydantic 2.12.5, shapely 2.1.2, pillow 12…) car le run suivant (32 s, OK) a SAUTÉ pip : récap sans « deps Python ».
**Défaut 1 corrigé** : pip était gaté sur `REQ_CHANGED && WITH_DEPS` → si requirements.txt inchangé dans LE pull courant, pip sautait même avec --with-deps explicite. Désormais `--with-deps` ⇒ pip TOUJOURS exécuté.
**Défaut 2 corrigé** : upgrade.sh se met à jour lui-même via git pull EN COURS d'exécution (bash lit le fichier au fil de l'eau → la suite du run utilisait l'ancienne version, d'où check_cpu_binaries/sonde santé inopérants sur ce run). Désormais : si upgrade.sh change dans le pull → `exec` immédiat de la NOUVELLE version avec `STORM_UPGRADE_BASE=<ancien commit>` pour préserver la détection des changements.
**Info serveur** : uvicorn tourne sur port 8003 (la sonde santé lit le port depuis l'unit — OK).
**Directive utilisateur consignée** (kimsufi_constraints.md règle 0) : aucune intervention non sollicitée, modifications minimales, l'utilisateur menace de résilier.
**Réparation immédiate donnée à l'utilisateur** (sans dépendre du script) : `venv/bin/pip install --prefer-binary -r requirements.txt` (pins sûrs déjà rsyncés dans /var/www) + boucle diagnostic import par module + restart + journalctl. Plan B si shapely 2.0.7 encore ILL : suppression totale de shapely → point-in-polygon pur Python.

## [2026-08-04] SHAPELY SUPPRIMÉ — geo.py réécrit 100% Python pur (PRÊT À PUSHER)
**Verdict du diagnostic sur le serveur** : `shapely -> ILLEGAL INSTRUCTION` (2.1.2 ET 2.0.7 — GEOS compilé avec SSE4), TOUS les autres paquets pinnés « ok ». Sur ordre utilisateur (règle n°0) :
- `geo.py` réécrit sans AUCUNE extension binaire : point-in-polygon par ray casting (bbox prefilter), repli côtier par distance point-segment en degrés (seuil 0.3° identique), Polygon+MultiPolygon+trous gérés.
- Adjacence des départements PRÉ-CALCULÉE une fois en sandbox → fichier statique `data/departements-adjacence.json` (474 entrées) chargé au boot — zéro géométrie lourde sur l'Atom.
- `shapely==2.0.7` retiré de requirements.txt et de la liste check_cpu_binaries d'upgrade.sh.
- **Prouvé sandbox SANS shapely installé** (pip uninstall) : tests 5/5 (test_vigilance_point.py), API live 6 villes (Lourdes 65/3 voisins, Saint-Brieuc 22, Rennes 35/6, Paris 75, Nice 06, Londres None), comportement historique sans params intact (65 + 6 statiques), perf 100 lookups = 2 ms.
- Nettoyage optionnel serveur : `venv/bin/pip uninstall -y shapely google-genai` (google-genai = reliquat du freeze, source des warnings pip).

## [2026-08-04] 2e tueur : numpy — garde-fou TOTAL dans upgrade.sh (PRÊT À PUSHER)
**Info user (réparé avec l'aide de Gemini)** : après suppression de shapely, nouveau SIGILL au boot via `reports` → `numpy._core.multiarray`. numpy 2.4.4 = reliquat ORPHELIN du vieux freeze (ex-dep de shapely), importé opportunément dans la chaîne — rien dans le projet n'importe numpy directement (vérifié grep).
**Correctifs upgrade.sh (exigences user)** :
1. `numpy` ajouté à la liste de contrôle (SIGILL → bloque ; absent → toléré silencieusement).
2. **Garantie finale** : `import server` COMPLET (la chaîne réelle qu'uvicorn exécute au boot — attrape TOUT, y compris les imports opportunistes de reliquats). rc 132/139 ou tout échec → **UPGRADE BLOQUÉ, service PAS redémarré, prod intacte**, traceback affiché (15 dernières lignes).
**Prouvé** : sandbox `import server` OK (positif) ; simulation SIGILL → upgrade bloqué exit 1 avec message clair (négatif). numpy banni dans kimsufi_constraints.md (si un jour indispensable : 1.26.4 max + test serveur).

## [2026-08-04] Portage bi-serveurs : Dedibox Scaleway C2350 (principal) + Kimsufi (secours) (PRÊT À PUSHER)
Nouveau serveur principal : Dedibox Scaleway, Intel C2350 Avoton (SSE4.2 oui / AVX NON), IP 51.158.154.131, Python système 3.14.4, Node 26 NodeSource, nginx préinstallé. DNS Ionos à repointer. Exigence : dépôt installable sur LES DEUX machines.
**Analyse install.sh** : Mongo AVX→4.4 déjà géré ✅ (avec workaround libssl1.1 focal) ; Node ≥18 conservé ✅ ; contrôle CPU empirique `import server` ✅.
**Blocage trouvé et corrigé** : Python 3.14.4 → AUCUNE wheel cp314 pour pydantic-core 2.16.3/pymongo 4.5/pillow 10.4 (prouvé par `pip download --python-version 3.14` → PAS DE WHEEL ; 3.12 → OK). Correctifs :
- install.sh : `select_python()` (python3.12 > python3.11, tentative apt sinon, ERROR claire sinon) ; venv existant en python incompatible (ex 3.14) **recréé** automatiquement ; `--prefer-binary` sur pip.
- upgrade.sh : même garde à la création de venv (refuse un python ≥3.13, renvoie vers install.sh).
- install.sh : gate `import server` avant démarrage + sonde santé /api/health après restart (parité avec upgrade.sh).
Testé : bash -n OK ×2, select_python → python3.11 en sandbox.
**Reste côté user (procédure donnée)** : DNS avant install (certbot), copie .env (MÊMES clés VAPID sinon les subscriptions push meurent) + firebase-admin.json + proxies.json, mongodump/restore 4.4→4.4.

## [2026-08-04] Support sudo Dedibox (compte quentin, root SSH interdit) (PRÊT À PUSHER)
- Messages EUID des 2 scripts : affichent désormais la syntaxe par machine (Kimsufi `bash …` / Dedibox `sudo bash …`).
- **Guard `git safe.directory`** dans install.sh ET upgrade.sh : si le clone /opt appartient à quentin et que le script tourne en sudo/root, git refusait tout (« dubious ownership ») — reproduit en simulation (chown uid 1000 + accès root refusé), guard validé (accès OK après). Idempotent.
- `git stash push` avec identité inline (`-c user.name/email`) : un root/sudo sans .gitconfig ne peut pas créer les commits du stash sinon.

## [2026-08-05] install.sh : --frozen-lockfile supprimé (ordre user, yarn plantait sur la Dedibox)
`yarn install` simple désormais (ligne build + texte d'aide). upgrade.sh inchangé : il tente frozen puis retombe automatiquement en mode normal (jamais bloquant).

## [2026-08-05] install.sh : auto-mise-à-jour en cours de run corrigée (cause du frozen-lockfile persistant)
L'erreur `--frozen-lockfile` persistait car install.sh fait son propre `git pull` EN COURS d'exécution → bash continuait avec l'ANCIENNE version en mémoire (celle d'avant le fix). Correctifs (parité avec upgrade.sh) : re-exec de la nouvelle version si install.sh change dans le pull (`STORM_INSTALL_REEXEC`) + durcissement du stash pop (reset origin + drop en cas de conflit). Contournement immédiat donné à l'utilisateur : relancer install.sh (le /opt local contient déjà la version corrigée après le pull du run raté) ou `yarn install && yarn build` à la main.

## [2026-08-05] Actualisation totale : tirer-vers-le-bas (mobile) + bouton complet (desktop)
Demande user : pouvoir tout réactualiser sans changer le rayon — pull-to-refresh sur mobile/APK, bouton discret sur desktop (pas sur la carte).
- Nouveau composant `PullToRefresh.jsx` : geste tactile en haut de page (scrollY≤2), seuil 75 px, ignoré si le geste démarre sur `.leaflet-container` (pas de conflit avec la carte), indicateur flottant + spinner pendant l'actualisation.
- `fullRefresh()` dans Dashboard : Promise.all(loadWeather, loadStrikes) + `refreshTick` propagé à VigilanceBanner, RainNowcastBadge et l'effet des zones favorites → TOUT se recharge (météo, impacts, vigilance, pluie AROME, overlays favoris).
- Le bouton « Actualiser » existant (sidebar, discret, horodaté) déclenche désormais fullRefresh au lieu du seul loadWeather.
- Testé : build Vite OK, simulation touch Playwright → indicateur pendant le pull ✓, spinner après release ✓, badge fraîcheur « il y a 0 s » ✓.
- NB APK : si l'APK Capacitor charge l'URL distante, rien à refaire ; s'il embarque le build, régénérer l'APK.

## [2026-08-09] Redondance Dedibox→Kimsufi + zone sûre mobile (PRÊT À PUSHER)
**1. Zone sûre APK (demande user avec capture)** : la carte s'affichait sous la barre d'état Android (heure/batterie). Fix : `viewport-fit=cover` (index.html), variable CSS `--safe-top: env(safe-area-inset-top)` → padding body + bandeau sombre fixe + `.sticky.top-0` décalé (index.css), composant `SafeAreaTop.jsx` (fallback 32 px si WebView native ne remonte pas l'inset — Capacitor only). Testé : web 0px (no-op) ✓, simulé APK 32px + bandeau ✓. **L'APK embarque le build (webDir) → RÉGÉNÉRER L'APK pour en profiter.**
**2. Redondance (réponses user : pas de Cloudflare payant, bascule auto aller-retour, réplication à chaque upgrade)** — 3 scripts créés dans `/scripts/` :
- `sync-to-kimsufi.sh` (sur le Dedibox) : upgrade code Kimsufi via SSH (son upgrade.sh adapté à SON CPU) + copie .env/firebase-admin.json/proxies.json/storm_data.json + mongodump→mongorestore --drop + restart + sonde. Flags --db-only/--files-only, ligne cron horaire fournie en commentaire. Prérequis : clé SSH (commandes dans l'en-tête).
- `watchdog-dedibox.sh` (sur le Kimsufi, timer systemd 1 min via --install) : sonde https --resolve directe sur l'IP Dedibox ; 3 échecs → failover (email Resend + dns-switch to-kimsufi) ; 5 succès → retour (email + to-dedibox). Testé sandbox : cycle complet panne→failover→retour ✓.
- `dns-switch.sh` : API DNS Ionos (config /etc/storm-monitor/dns.env avec IONOS_API_KEY, ips, TTL 300) ; sans config → message « bascule manuelle » dans l'email (testé ✓). Q4 retour après panne = option simple (données créées pendant la panne sur le Kimsufi non rapatriées).
**3. NOTE FUTURE (user)** : migration envisagée vers un autre système de BDD (« genre Tiny… » — nom à préciser avec lui, probablement TinyDB/SQLite). NE RIEN FAIRE maintenant.

## [2026-08-09] Notes user pour la session du soir (rien à faire tout de suite)
- **Kimsufi multi-vhosts** : un projet **SQM** avec son propre virtual host nginx tourne AUSSI sur le Kimsufi (sera migré plus tard sur le Dedibox). Nos scripts ne touchent que le vhost storm-monitor — vérifier ensemble ce soir que la cohabitation est propre.
- **DNS** : pointe déjà vers le Dedibox ; TTL déjà à **1 minute** (minimum Ionos) — parfait pour la bascule.
- **⚠ Certificat TLS Kimsufi** : DNS ne pointant plus vers lui, le renouvellement certbot HTTP de storm-monitor.quentin-astro.fr échouera sur le Kimsufi (~90 j max de validité restante) → en cas de bascule, risque de cert expiré. À traiter ce soir (option simple : sync-to-kimsufi copie aussi /etc/letsencrypt du Dedibox, ou challenge DNS).
- Vigilance orage en cours ce 09/08 — l'utilisateur teste l'appli en conditions réelles.

## [2026-08-09] Bug Glory Fit Pro : signature APK instable — clé debug fixe ajoutée (PRÊT À PUSHER)
**Cause** : le workflow GitHub génère un APK debug signé par une clé debug régénérée à CHAQUE build (runner éphémère) → chaque nouvel APK = signature différente → Android force désinstallation/réinstallation → Glory Fit Pro (montre connectée) perd l'application enregistrée et ne la re-liste plus.
**Fix** : `frontend/android/debug.keystore` créé (keytool RSA 2048, alias androiddebugkey/android, validité 30 ans, versionné — non gitignoré, vérifié) + `signingConfigs.debug` dans app/build.gradle → signature STABLE pour tous les futurs APK (mise à jour par-dessus, plus de désinstallation).
**Transition** : l'APK actuellement installé a encore une vieille signature → LE PROCHAIN APK exigera UNE DERNIÈRE désinstallation/réinstallation, puis plus jamais. Pour Glory Fit immédiatement : rouvrir Storm Monitor, réactiver les notifs, ENVOYER UN TEST (certaines apps montre ne listent que les apps ayant déjà posté une notification), puis forcer l'arrêt/relancer Glory Fit.

## [2026-08-09 soir] DÉPLOIEMENT BI-SERVEURS OPÉRATIONNEL ✅ + DEPLOY.md
- User confirme : upgrade Dedibox + sync-to-kimsufi + watchdog OK après push GitHub, notifications rétablies.
- **Découverte user (Glory Fit Pro)** : pour que Storm Monitor apparaisse dans « Rappel d'application », le test de notification doit être déclenché depuis la VERSION WEB (navigateur), PAS depuis l'APK. Consigné dans DEPLOY.md.
- `DEPLOY.md` créé (racine) : architecture bi-serveurs, upgrades, réplication, watchdog, **procédure API Ionos pas-à-pas** (developer.hosting.ionos.fr → clé → /etc/storm-monitor/dns.env sur le Kimsufi → dns-switch.sh status), Glory Fit, signature APK fixe, contraintes CPU.
- IP Kimsufi corrigée dans sync-to-kimsufi.sh : 5.135.160.56.
- Resterait à faire par le user : créer la clé API Ionos + dns.env (bascule 100 % auto), supprimer un éventuel AAAA storm-monitor, cron horaire --db-only optionnel.

## [2026-08-09 soir-2] AAAA IPv6 géré dans la bascule DNS (PRÊT À PUSHER)
User confirme : AAAA storm-monitor = IPv6 du Dedibox (2001:0bc8:1600:0004:0208:a2ff:fe0c:6708). `dns-switch.sh` réécrit : bascule A + AAAA ; vers Kimsufi sans IPv6 (KIMSUFI_IP6 vide) → AAAA **désactivé** (disabled=true, trafic 100% IPv4) puis **réactivé vers le Dedibox** au retour. dns.env enrichi (DEDIBOX_IP6/KIMSUFI_IP6). DEPLOY.md mis à jour (fusionné avec l'ancien guide mono-serveur conservé en annexe + procédure API Ionos pas-à-pas + astuce Glory Fit). Testé : parsing records A/AAAA/ignore-TXT ✓, fallback manuel sans config ✓, bash -n ✓.

## 🟡 Backlog
- **P1** — Sécurité (EN PAUSE demande user) : injection Mongo unsubscribe, endpoints test publics, rate-limit subscribe, admin email exposé dans /api/health
- **P2** — Partage bulletin (WhatsApp/lien direct) — reporté par l'utilisateur (« on verra plus tard »)
- **P2** — Alertes personnalisées par utilisateur (rayon/seuils)
- **P1** — Valider le 1er run GitHub Actions Android + installer l'APK sur téléphone
- **P2** — Remplacer l'icône générée par l'image personnelle de l'utilisateur (quand fournie)
- **P2** — Réseau collaboratif : permettre aux users de contribuer des données au réseau d'orage
- **P3** — Refactor optionnel : casser `server.py` en `/app/backend/routes/` modulaires
- **P3** — Envisager produit Meteosat HRV/RSS plus haute résolution (suggéré par testing agent) pour éviter le blur hack à long terme

## Credentials test
- Admin : `quentin.dumont.22@gmail.com` (voir `test_credentials.md`)

## API endpoints clés
- `GET /api/weather/severe` — calcul hail base
- `GET /api/weather/severe/grid` — grille multi-points (FranceMapPanel)
- `GET /api/weather/severe/profile` — profil vertical T°
- `GET /api/reports/bulletin?z=...` — PDF multi-zones
- `POST /api/upload_storm` — ingestion data détecteur AS3935

## Notes déploiement
La prochaine MAJ sur Kimsufi doit utiliser `install.sh` une fois pour initialiser, puis `upgrade.sh` pour les MAJ suivantes.

## [2026-08-03] Vigilance dynamique par zone surveillée
- **Nouveauté** : la bannière de vigilance affiche désormais le département de la ville actuellement surveillée (et pas Lourdes/65 par défaut) + les vrais départements limitrophes.
- **Backend** :
  - Nouveau module `/app/backend/geo.py` : chargement au démarrage d'un GeoJSON simplifié (`data/departements-fr.geojson`, ~350 Ko) des contours des 96 dép. métropolitains via Shapely.
  - `find_departement(lat, lon)` : point-in-polygon (avec fallback nearest ≤30 km pour zones côtières).
  - `find_neighbours(code)` : adjacence pré-calculée au démarrage (polygones qui s'intersectent/touchent).
  - `vigilance.compute_vigilance_for_point(lat, lon, zone_name)` : renvoie primaire + jusqu'à 6 voisins réels avec `primary_id`, `primary_name`, `zone_name`.
  - `GET /api/weather/vigilance?lat=&lon=&zone=` : endpoint accepte désormais les params ; sans params → comportement historique préservé (65 + voisins statiques).
- **Frontend** :
  - `VigilanceBanner.jsx` accepte les props `lat`, `lon`, `zoneName` et refetch quand la zone change.
  - Label dynamique : "Saint-Brieuc · Côtes-d'Armor", "Rennes · Ille-et-Vilaine", etc.
  - Le primaire est piloté par `data.primary_id` (fallback 65 pour compat).
  - `Dashboard.jsx` passe `center.lat/lon/name` au composant.
- **Tests** :
  - Nouveau `tests/test_vigilance_point.py` (5 sous-tests, 100% passants) : Lourdes/Saint-Brieuc/Rennes/Paris/Nice + adjacence symétrique + fallback hors-France.
  - `tests/test_vigilance_full.py` mis à jour (`#F59E0B` → `#FFCC00` pour aligner sur la palette actuelle).


## [2026-08-15] Replay : centrage strict ville + Push : rayon strict
- **Frontend** :
  - `TrajectoryLayer.jsx` : `flyToBounds` rendu one-shot (ref `lastFitConsumed`) — ne se redéclenche plus à chaque mise à jour de trajectoire pendant le replay/scrub. La carte ne dézoome plus sur la zone englobant les impacts.
  - `MapPanel.jsx` : prop `recenterSignal` ajoutée à `FitToRadius` → recentrage forcé sur la ville sélectionnée à l'entrée en mode replay (`Dashboard.jsx` passe `replay.start_ts`). Navigation/zoom manuels libres ensuite (choix utilisateur : option a).
  - `Dashboard.jsx` : notification locale « Orage en approche » émise uniquement si `min_distance_km <= rayon configuré`.
- **Backend** (`server.py` `_alert_watcher`) :
  - Alerte push/webhook « Orage en approche » désormais STRICTEMENT limitée au rayon de surveillance (`min_distance_km <= RADIUS_KM`, aucune marge — choix utilisateur : option a). L'analyse 100 km reste disponible pour l'UI (bannière/API), seule la notification est filtrée.
  - `approach_active` ne s'arme que dans le rayon → un orage entrant à 20 km déclenche bien la notification (pas « consommée » à 90 km).
  - Alertes impacts (`lightning-strike`, `storm-active`) : déjà strictes à RADIUS_KM via `store.recent` (haversine pur Python, aucune dépendance C — compatible Kimsufi Atom).
- **Tests** : logique de seuil validée (6/6 : 90 km bloqué, ≤20 km passe, None/absent bloqués) ; replay démo vérifié par captures (carte stable, centrée Lourdes, zoom 11, aucun dézoom pendant lecture).

## [2026-08-15] Replay multi-villes (fin du "tout Lourdes")
- `GET /api/replay/events` accepte désormais `lat`/`lon` (défaut Lourdes = rétro-compatible, aucun changement pour les appels existants). Détection des épisodes autour de la ville surveillée.
- `Dashboard.jsx` persiste la zone surveillée dans `localStorage["storm.center"]` et interroge le compteur replay avec `center.lat/lon` (refetch au changement de ville).
- `ReplayPage.jsx` lit `storm.center` (fallback Lourdes), détecte les épisodes autour de cette ville et affiche son nom dans les textes.
- Le centrage carte en replay utilisait déjà `center` (favori utilisateur) → Tarbes = carte centrée Tarbes.
- 100 % Python pur côté backend (haversine existant), zéro nouvelle dépendance — compatible Dedibox + Kimsufi.
- Tests : filtrage géospatial validé (impacts Tarbes visibles depuis Tarbes/Lourdes r70, invisibles depuis Brest), capture écran "autour de Tarbes" OK, endpoint sans params inchangé.

## [2026-08-15] Fix notifications FCM au premier plan (APK)
- **Cause racine** : Android n'affiche PAS les notifications FCM dans la barre système quand l'app est au premier plan (cas du bouton « Envoyer un test » cliqué depuis l'APK). Aucun listener `pushNotificationReceived` n'existait → notification livrée silencieusement, rien sur téléphone/montre. Depuis Chrome (app en arrière-plan), le système l'affichait → OK.
- **Fix** :
  - Ajout `@capacitor/local-notifications@7` (package.json — embarqué automatiquement par `npx cap sync android` du workflow GitHub Actions).
  - `push.js` : listener `pushNotificationReceived` → rejoue la notif en notification locale (canal `storm_alerts`, visible barre système + relais montre).
  - `initNativePush()` appelé au démarrage (`App.jsx`) : ré-arme les listeners natifs (perdus à chaque relance de l'APK) + re-lie le token FCM au compte connecté (header Authorization) → corrige aussi le unicast test.
  - `subscribeNative()` refactoré sur les mêmes listeners partagés (anti-doublons via `removeAllListeners`).
- **Tests** : build Vite OK, web non régressé (dashboard + `/api/push/test` OK). ⚠️ Le comportement APK premier plan nécessite un test réel sur téléphone après rebuild GitHub Actions (non testable en preview).

## [2026-08-15] Cercle repère fixe 20 km
- `MapPanel.jsx` : quand le rayon de surveillance dépasse 20 km, un cercle rouge pointillé fixe de 20 km (zone cruciale de protection) reste affiché autour du lieu sélectionné, en plus du cercle de surveillance élargi. Frontend uniquement, vérifié par capture (rayon 40 km).
- [2026-08-15 bis] Cercle repère 20 km étendu aux zones favorites secondaires (overlays) dans `MapPanel.jsx` — vérifié par capture avec 2 zones.

## [2026-08-20] Prévisions horaires 24 h grand public
- **Backend** : `GET /api/weather/hourly?lat&lon` (weather.py `fetch_hourly_forecast`) — 1 appel Open-Meteo caché 10 min : T°, ressenti, humidité, precipitation_probability, weather_code (is_storm), UV, pression, vent + daily (sunrise/sunset/uv_max/tmin/tmax). 100 % Python pur.
- **Frontend** : nouveau `HourlyForecastPanel.jsx` en tête de la page Prévisions (zone active du sélecteur) : courbe T° avec labels, bande horaire défilable (icône météo lucide, T°, % précip bleu / rouge+⚡ si orage, vent), badge "Orage prévu à HH:MM · X%", 6 cartes stats (UV, Humidité, Ressenti, Vent+direction, Pression, Lever/Coucher).
- Piège corrigé : les heures Open-Meteo timezone=auto sont déjà locales → extraction directe HH:MM (pas de fmtLocalTime qui redécalait de +2h).
- Testé : curl endpoint (24 h complètes) + captures écran (heures exactes, rendu OK).
- [2026-08-20 bis] Corrections panneau horaire : carte Soleil lever/coucher explicite ; ajout `storm_prob` (%) calculé backend (heuristique CAPE + lightning_potential × prob. précip, code orage → ≥60) affiché ⚡x% par heure (ambre ≥30, rouge ≥60) + badge pic ; Brush recharts (zoom tactile par glissement sur tranche horaire).

## [2026-08-20] Fix export MP4 Replay : cadrage sur la ville
- Cause : `VideoExportDialog.jsx` envoyait le CENTROÏDE des impacts (`event.center_lat/lon`) comme centre vidéo. Le backend cadre strictement sur le lat/lon reçu.
- Fix : le dialog lit désormais `localStorage["storm.center"]` (ville surveillée) + `storm.radius` (fallback Lourdes/20). Vidéo cadrée sur la ville, cercle = rayon utilisateur.
- Testé : génération démo complète via curl (job done 100%) avec centre ville + rayon 20.

## [2026-06-09] Migration fond de carte CARTO → Esri Light Gray (suppression filigrane)
- CARTO (cartocdn.com) exige désormais une clé API sinon filigrane "API Key" incrusté sur toutes les cartes.
- Décision utilisateur (Option B) : basculer sur Esri "Light Gray Canvas" (aucune clé, aucune inscription, gratuit).
- Fichiers modifiés (URL tuiles → server.arcgisonline.com World_Light_Gray_Base/Reference + Dark_Gray pour mode nuit) :
  - frontend: MapPanel.jsx, FranceMapPanel.jsx, NightStormMode.jsx, pages/VigilancePage.jsx, pages/GrelePage.jsx
  - backend: video_export.py (TILE_URL) + cache /tmp/storm_videos/tiles vidé
- maxNativeZoom=16 posé (Esri natif jusqu'au z16, Leaflet upscale au-delà).
- Attribution mise à jour "Tiles © Esri © OpenStreetMap contributors".
- Vérifié : Dashboard + Prévisions (carte France) OK, aucun filigrane, labels villes présents.
- Retour arrière possible : réintroduire URL CARTO + clé API gratuite (carto.com/basemaps/apikey) en suffixe ?key=...

## [2026-06-09] Sélecteur de fond de carte (Dashboard)
- Ajout d'un contrôle segmenté (haut-droite carte Dashboard, MapPanel.jsx) : Clair / Sombre / Satellite.
- Tuiles Esri 100% gratuites sans clé : Light Gray / Dark Gray / World_Imagery + labels (Reference/World_Boundaries_and_Places).
- Choix mémorisé via localStorage ("storm_basemap"). Icônes lucide Sun/Moon/Globe. data-testid: basemap-selector, basemap-clair/sombre/satellite.
- Badges impacts/erreur repositionnés (top-[188px]/top-48) pour ne pas chevaucher la colonne de contrôles.
- Testé (captures) : les 3 fonds s'affichent correctement avec cercles/marqueurs.

## [2026-12-31] Production sur le dédié OVH : scripts et DEPLOY.md
- Implémenté : `watchdog-dedibox.sh` → `watchdog-dedie-ovh.sh`, `DEDIBOX_IP`/`DEDIBOX_IP6` → `DEDIE_OVH_IP`/`DEDIE_OVH_IP6`, `to-dedibox` → `to-dedie-ovh`, nouvelles adresses, refus d'envoyer une IPv4 vide à Ionos.
- En attente : migration du Kimsufi (`dns.env`, réinstallation du watchdog), procédure dans `DEPLOY.md`.

## [2027-01-01] Vigilance : alertes MeteoAlarm ignorées
- Implémenté (`backend/vigilance.py`) : codes 12 et 13 → `pluie`, code 7 → `vagues-submersion`, niveau conservé pour les codes inconnus, rapprochement par nom des zones sans géocode NUTS3.
- Implémenté : filtre « Vagues-submersion » dans `VigilancePage.jsx`, liste stricte de 9 phénomènes dans `test_storm_tracker.py`.

## [2027-01-01] Web push : clé VAPID rejetée
- Implémenté (`backend/push.py`) : objet `Vapid02` (RFC 8292) construit au premier envoi et mis en cache, FCM préservé si la clé est inutilisable, tests hors ligne dans `test_push_vapid.py`.
- En attente : vérification d'un envoi réel en production.

## [2027-01-01] Couche Nuages : fin de MODIS Terra
- Implémenté (`frontend/src/components/WeatherLayers.jsx`) : couche GIBS `VIIRS_NOAA20_CorrectedReflectance_TrueColor` à la place de MODIS Terra (acquisition arrêtée le 01/12/2026), libellés mis à jour.
