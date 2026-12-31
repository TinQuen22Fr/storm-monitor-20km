# Storm Monitor — Déploiement & exploitation (BI-SERVEURS)

Guide opérationnel : installation, mises à jour, réplication, bascule automatique.

**Repo** : https://github.com/TinQuen22Fr/storm-monitor-20km
**URL prod** : https://storm-monitor.quentin-astro.fr
**Branche prod (figée)** : `Version_With_Detector`

## Architecture bi-serveurs (depuis le 09/08/2026)

| Rôle | Machine | IP | CPU | Connexion |
|---|---|---|---|---|
| **PRINCIPAL** | Serveur dédié OVH | `193.70.34.190` | Intel Xeon E-2274G @ 4.00 GHz, 8 threads (SSE4.2, AVX, AVX2) | connue de l'utilisateur |
| **SECOURS** | Kimsufi OVH | `5.135.160.56` | Intel Atom D425 (SSSE3 max) | connue de l'utilisateur |

- DNS `storm-monitor.quentin-astro.fr` (Ionos, TTL 1 min) → serveur actif (dédié OVH en temps normal).
- Le Kimsufi héberge AUSSI le projet SQM (vhost nginx séparé — jamais touché par les scripts).
- HTTPS obligatoire des deux côtés (certificats gérés manuellement par l'admin).

## Mises à jour courantes (sur le serveur dédié OVH)
```bash
sudo bash /opt/storm-monitor/upgrade.sh --with-deps
# puis réplication vers le Kimsufi (code adapté à SON CPU + fichiers runtime + base) :
sudo bash /opt/storm-monitor/scripts/sync-to-kimsufi.sh
```
Options : `--db-only` (base seule, pour cron), `--files-only`.
Cron horaire optionnel (base du secours à ≤ 1 h près) :
```bash
echo '15 * * * * root bash /opt/storm-monitor/scripts/sync-to-kimsufi.sh --db-only >> /var/log/storm-sync.log 2>&1' | sudo tee /etc/cron.d/storm-sync
```

## Surveillance & bascule automatique (watchdog — sur le KIMSUFI)
Les deux machines sont chez OVH : le **dédié OVH** est le serveur de production, surveillé ;
le **Kimsufi** est le secours, c'est lui qui exécute le watchdog.
```bash
bash /opt/storm-monitor/scripts/watchdog-dedie-ovh.sh --install   # timer systemd 1 min
bash /opt/storm-monitor/scripts/watchdog-dedie-ovh.sh --status    # état courant
```
- 3 échecs consécutifs de la sonde `https://…/api/health` (directe sur l'IP du dédié OVH) → **email + DNS → Kimsufi**
- 5 succès consécutifs ensuite → **email + retour DNS → dédié OVH**
- Journal : `/var/log/storm-watchdog.log`. Sans clé API Ionos : l'email indique la bascule manuelle.

### ⚠️ Migration depuis l'ancien nommage (une seule fois, sur le Kimsufi)
Le Kimsufi tourne encore avec les noms de l'ancien serveur (Dedibox). À faire **avant** tout
lancement de `sync-to-kimsufi.sh` sans option, qui met aussi à jour le code du Kimsufi :
l'unité systemd pointe sur l'ancien chemin `watchdog-dedibox.sh`, supprimé par la mise à jour.
Sans réinstallation, la surveillance s'arrête **sans aucun email**.

```bash
# 1. Suspendre la surveillance
systemctl stop storm-watchdog.timer

# 2. Nouveaux noms de variables et nouvelles adresses, mode 600 conservé
sed -i -e 's|^DEDIBOX_IP=.*|DEDIE_OVH_IP="193.70.34.190"|' \
       -e 's|^DEDIBOX_IP6=.*|DEDIE_OVH_IP6="2001:41d0:303:6be::"|' /etc/storm-monitor/dns.env
chmod 600 /etc/storm-monitor/dns.env

# 3. Mettre à jour le code
bash /opt/storm-monitor/upgrade.sh

# 4. Contrôler : l'adresse du dédié OVH s'affiche, et il répond
bash /opt/storm-monitor/scripts/dns-switch.sh status
curl -fsS --resolve storm-monitor.quentin-astro.fr:443:193.70.34.190 https://storm-monitor.quentin-astro.fr/api/health

# 5. Réinstaller le watchdog (réécrit l'unité systemd avec le nouveau chemin)
bash /opt/storm-monitor/scripts/watchdog-dedie-ovh.sh --install
bash /opt/storm-monitor/scripts/watchdog-dedie-ovh.sh --status
```
- Si l'étape 2 est oubliée, `dns-switch.sh` n'a plus d'adresse pour le dédié OVH : il refuse le
  retour DNS avec une erreur, au lieu d'envoyer une adresse vide à Ionos.
- Si le `curl` de l'étape 4 échoue, ne pas passer à l'étape 5 : le DNS basculerait vers le
  Kimsufi après 3 échecs.

## Bascule DNS automatique — configuration de l'API Ionos
1. Se connecter sur **https://developer.hosting.ionos.fr** (identifiants Ionos habituels)
2. Menu **« API Keys » → « Create Key »** → noter le **préfixe public** et le **secret** ;
   la clé complète = `prefixe.secret`
3. Sur le **Kimsufi** (là où tourne le watchdog) :
```bash
mkdir -p /etc/storm-monitor
cat > /etc/storm-monitor/dns.env <<'EOF'
IONOS_API_KEY="prefixe.secret"
DNS_ZONE="quentin-astro.fr"
DNS_RECORD="storm-monitor.quentin-astro.fr"
DEDIE_OVH_IP="193.70.34.190"
KIMSUFI_IP="5.135.160.56"
DEDIE_OVH_IP6="2001:41d0:303:6be::"
KIMSUFI_IP6="2001:41d0:8:e338::1"
DNS_TTL="60"
EOF
chmod 600 /etc/storm-monitor/dns.env
```
4. Test (lecture seule) : `bash /opt/storm-monitor/scripts/dns-switch.sh status`
5. Bascule manuelle possible : `dns-switch.sh to-kimsufi` / `dns-switch.sh to-dedie-ovh`

Fichier `dns.env` déjà présent avec les anciens noms : voir « Migration depuis l'ancien nommage » ci-dessus.

### Gestion du champ AAAA (IPv6)
Le AAAA de storm-monitor pointe vers l'IPv6 du **dédié OVH** (`2001:41d0:303:6be::`). Lors d'une bascule vers le
Kimsufi : si `KIMSUFI_IP6` est vide, le AAAA est **désactivé** (trafic 100 % IPv4 vers le
Kimsufi) puis **réactivé vers le dédié OVH** au retour. Si le Kimsufi a une IPv6, la renseigner
dans `KIMSUFI_IP6` et le AAAA basculera comme le A.

## Notifications push & montre connectée (Glory Fit Pro)
### Après (ré)installation d'un APK
1. Ouvrir l'app → se reconnecter → **désactiver puis réactiver** les notifications
2. Envoyer un test → doit arriver (le compteur d'appareils se purge seul des tokens morts)

### ⚠️ Faire apparaître Storm Monitor dans Glory Fit Pro (procédure validée le 09/08/2026)
Pour que Storm Monitor apparaisse dans **Rappel d'application → Plus de rappels**, déclencher
le test de notification **depuis la version WEB** (navigateur ordinateur ou mobile sur
https://storm-monitor.quentin-astro.fr) — **PAS depuis l'APK**. Le téléphone enregistré reçoit
la notification test, et Storm Monitor apparaît ensuite dans la liste des applications du
menu « Communiquer » de Glory Fit Pro.

### Signature APK
`frontend/android/debug.keystore` (versionné) = signature FIXE : les APK se mettent à jour
par-dessus l'existant sans désinstallation. **Ne jamais supprimer ce fichier du dépôt.**

## Contraintes matérielles (rappel vital)
- **Interdits partout** (SIGILL sur l'Atom D425) : shapely, numpy, toute lib binaire compilée
  SSE4/AVX. Venv forcé en Python **3.11/3.12**. MongoDB **4.4** (pas d'AVX). Node ≥ 18 conservé.
- `upgrade.sh`/`install.sh` testent chaque module binaire + `import server` complet sur le CPU
  réel AVANT tout restart : un upgrade ne peut plus casser la prod.

---

## Architecture des dossiers

Deux dossiers, deux rôles **strictement séparés** :

| Dossier | Rôle | Modifié par |
|---|---|---|
| `/opt/storm-monitor` | **WORK_DIR** — clone git, source de vérité pour `git pull`. Aucun runtime ici. | Vous, à la main (`git`) |
| `/var/www/storm-monitor` | **APP_DIR** — runtime servi par Nginx + systemd. Contient le venv Python, le build du front, la configuration locale, les caches et les données d'exécution. | Les scripts `install.sh` / `upgrade.sh` (via `rsync`) |

Le script `install.sh` fait `git pull` dans `/opt`, puis `rsync` vers `/var/www` en **excluant** les fichiers runtime :
la configuration locale et ses sauvegardes, le venv Python, le build et les dépendances du front, les caches et les données d'exécution.

Conséquence : **vos secrets, votre venv Python, votre build front, vos données — rien n'est jamais écrasé par une mise à jour.**

---

## Branches Git

Le repo a deux branches d'usage **strictement séparé**. **Le choix se fait au moment du `git clone` initial** : la branche que tu clones définit la version que tu auras, et tu y restes.

| Branche | Pour qui | Contient |
|---|---|---|
| `Testing` | Quiconque veut la web app sans matériel | Carte, alertes, vigilance, replay. **Pas** de firmware, **pas** de route `/api/upload_storm`, **pas** de page `/detector`. Scripts d'install figés sur `Testing`. |
| `Version_With_Detector` | Moi (dédié OVH, prod) avec détecteur AS3935 | Tout `Testing` **PLUS** : route `/api/upload_storm`, page `/detector`, autotune wizard, dossier `hardware/` (sketches Arduino). Scripts d'install figés sur `Version_With_Detector`. |

> Le firmware Arduino dans `hardware/` est temporairement cohabité dans le repo principal. À terme il sera extrait dans un repo dédié (`storm-monitor-firmware`). En attendant il est **uniquement présent sur `Version_With_Detector`**.

**Principe** : chaque branche est **autonome**.
- Si tu clones `Testing` → tu installes la version sans détecteur, point. Ses scripts `install.sh`/`upgrade.sh` resteront sur `Testing`.
- Si tu clones `Version_With_Detector` → tu installes la version avec détecteur, point. Ses scripts resteront sur `Version_With_Detector`.

Pas de bascule à chaud entre les deux via une variable d'env : c'est la branche que tu as clonée qui décide. Si un jour tu veux changer de version, tu repars d'un clone propre sur l'autre branche.

Sur le dédié OVH, garder `sudo` ; sur le Kimsufi, le retirer.

```bash
# Vérifier sur quelle branche tu es actuellement
sudo git -C /opt/storm-monitor rev-parse --abbrev-ref HEAD
```

---

# Installation & exploitation détaillées

> Sur le Kimsufi, retirer `sudo` des commandes ; sur le dédié OVH, le garder. Les éléments de connexion sont connus de l'utilisateur.

---

## A) Installation propre (serveur vierge)

**Serveur** : nouveau serveur de production, `193.70.34.190`.

Se connecter au serveur 193.70.34.190 (éléments de connexion connus de l'utilisateur).

### Pré-requis (à installer avant de lancer `install.sh`)

- **nginx** compilé depuis les sources officielles nginx.org, avec le module HTTP/3 (`--with-http_v3_module`) : binaire `/usr/sbin/nginx`, vhosts uniquement dans `/etc/nginx/conf.d/` (pas de `sites-available` ni `sites-enabled`). Ses mises à jour sont faites à la main par l'administrateur, jamais par apt.
- **Node** via nvm sous l'utilisateur `ubuntu` (26 en production), avec **yarn**.
- **Certbot** et son plugin nginx.

Le script s'arrête avec une erreur si nginx, Node ou yarn est absent : il ne les installe pas.

### Cloner et lancer l'installation

```bash
# 1. Cloner le repo dans /opt (WORK_DIR)
sudo git clone -b Version_With_Detector https://github.com/TinQuen22Fr/storm-monitor-20km.git /opt/storm-monitor

# 2. Lancer l'install
cd /opt/storm-monitor && sudo bash install.sh
```

Le script va, dans l'ordre :
1. Installer les paquets apt : `git`, `curl`, `ca-certificates`, `gnupg2`, `lsb-release`, `ubuntu-keyring`, `build-essential`, `ffmpeg`, `python3`, `python3-venv`, `python3-pip`, `python3-dev`, `fonts-dejavu`.
2. Détecter nginx, Node (nvm de `ubuntu`) et yarn, conservés tels quels.
3. Conserver MongoDB s'il est présent, sinon l'installer selon la détection AVX (8.0 si AVX, sinon 4.4), puis activer le service `mongod`.
4. Mettre à jour le clone `/opt/storm-monitor`, puis le synchroniser vers `/var/www/storm-monitor` (`rsync`, installé par apt s'il manque).
5. Créer le venv avec le Python système (3.11 à 3.14 acceptés, 3.14 en production) + `pip install -r requirements.txt`.
6. Générer `/var/www/storm-monitor/backend/.env` avec des secrets aléatoires (JWT, VAPID, UPLOAD_API_KEY) s'il est absent ; sinon le sauvegarder et ajouter seulement les variables manquantes.
7. Builder le frontend (`yarn install` + `yarn build`).
8. Écrire le vhost `/etc/nginx/conf.d/storm-monitor.conf` (HTTP seul tant que les certificats n'existent pas), sans toucher aux autres vhosts, puis tester et recharger nginx.
9. Écrire le service systemd `storm-monitor`, exécuté sous l'utilisateur `ubuntu`, backend sur `127.0.0.1:8010`.
10. Tester l'import complet de l'application, démarrer le service, puis sonder `/api/health`. Un échec arrête le script avec une erreur.

### Fichier `.env`

Emplacement : `/var/www/storm-monitor/backend/.env`. Deux cas :

- **Première installation** : renseigner les clés tierces dans le fichier généré (ci-dessous).
- **Migration** : reprendre le `.env` de l'ancien serveur, ce qui conserve les clés VAPID (et donc les abonnements push existants).

```bash
sudo nano /var/www/storm-monitor/backend/.env
```

À renseigner :

```env
RESEND_API_KEY="re_xxx"                            # https://resend.com/api-keys
ADMIN_EMAIL="..."                                  # compte super-admin

# Optionnels — webhooks d'alerte
DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."
TELEGRAM_BOT_TOKEN="..."
TELEGRAM_CHAT_ID="..."
```

Puis, dans les deux cas :

```bash
sudo chown ubuntu:ubuntu /var/www/storm-monitor/backend/.env
sudo chmod 600 /var/www/storm-monitor/backend/.env
sudo systemctl restart storm-monitor
curl http://127.0.0.1:8010/api/health
```

### Activer HTTPS (Certbot)

Une fois que le DNS pointe sur le serveur :

```bash
sudo certbot --nginx -d storm-monitor.quentin-astro.fr
```

### Activer HTTP/3 (QUIC)

Ouvrir le port UDP 443 dans le pare-feu :

```bash
sudo ufw allow 443/udp
```

Puis ajouter les directives HTTP/3 au vhost (commande relançable sans risque : elle ne fait rien si elles sont déjà présentes) :

```bash
sudo grep -q quic /etc/nginx/conf.d/storm-monitor.conf || sudo sed -i "/listen \[::\]:443 ssl;/a\   listen 443 quic;\n   listen [::]:443 quic;\n   http3 on;\n   add_header Alt-Svc 'h3=\":443\"; ma=86400';" /etc/nginx/conf.d/storm-monitor.conf
sudo nginx -t && sudo systemctl reload nginx
```

Vérification :

```bash
curl -sI https://storm-monitor.quentin-astro.fr | grep -i alt-svc
```

### Relancer `install.sh` sur une installation existante

Quand les certificats existent déjà, le script réécrit entièrement `/etc/nginx/conf.d/storm-monitor.conf` avec le vhost HTTPS + HTTP/3 (QUIC) complet : les modifications de Certbot ou faites à la main dans ce fichier sont remplacées, et la commande `sed` ci-dessus n'est plus nécessaire.

---

## Reprise de la base depuis un ancien serveur (une seule fois, lors d'une migration)

Une installation propre ne rapatrie aucune donnée : la base de la nouvelle machine est vide ou incomplète. Tant que ce transfert n'a pas été fait, l'application répond normalement mais aucun compte ne peut se connecter.

Dans les commandes ci-dessous, `ANCIEN` et `CIBLE` désignent la façon dont vous vous connectez à chacune des deux machines, et `BASE` la valeur de `DB_NAME` de la configuration locale. Les éléments de connexion sont connus de l'utilisateur.

**1. Inventaire des deux côtés.** Sur l'ancien serveur, puis sur la cible :

```bash
mongosh --quiet --eval 'var d=db.getSiblingDB("BASE"); print("collections : "+d.getCollectionNames().join(", ")); print("nb users : "+d.users.countDocuments({}));'
```

Sur une machine dont la version de MongoDB est ancienne, remplacer `mongosh` par `mongo`. Comparer les deux listes : les collections absentes de la cible sont celles à transférer.

**2. Archive sur l'ancien serveur.**

```bash
mongodump --db BASE --gzip --archive=$HOME/BASE-AAAAMMJJ.gz
```

**3. Transfert, depuis le poste de l'utilisateur**, en deux temps :

```bash
scp ANCIEN:CHEMIN/BASE-AAAAMMJJ.gz .
scp BASE-AAAAMMJJ.gz CIBLE:~/
```

**4. Restauration sélective sur la cible.** Ne restaurer que les collections manquantes, et **sans `--drop`**, car cette option effacerait les collections déjà alimentées sur la nouvelle machine avant de les remplacer par celles de l'archive. Répéter `--nsInclude` autant de fois que nécessaire, en reprenant ce que l'inventaire a montré comme absent.

```bash
mongorestore --gzip --archive=$HOME/BASE-AAAAMMJJ.gz --nsInclude='BASE.users' --nsInclude='BASE.favorites'
```

**5. Vérification.**

```bash
mongosh --quiet --eval 'var d=db.getSiblingDB("BASE"); print("collections : "+d.getCollectionNames().join(", ")); print("nb users : "+d.users.countDocuments({}))'
```

Aucun redémarrage n'est nécessaire : la connexion fonctionne immédiatement.

> `mongorestore` affiche un avertissement dès que les versions majeures de MongoDB diffèrent entre la source et la cible. Ce qui fait foi est la ligne finale du rapport : `0 document(s) failed to restore`.

---

## B) Mise à jour d'une install existante

**Mode rapide (recommandé pour les déploiements routiniers)** :

```bash
sudo bash /opt/storm-monitor/upgrade.sh
```

Ne pas faire de `git pull` avant : le script le fait lui-même, et un pull manuel l'empêche de détecter les changements.

Quand `backend/requirements.txt` a changé, ajouter `--with-deps` (sans cette option, le script le signale mais ne touche pas au venv) :

```bash
sudo bash /opt/storm-monitor/upgrade.sh --with-deps
```

`upgrade.sh` ne touche **que** au code applicatif. Il prend ~30 s à 2 min selon ce qui a changé. Concrètement il :

1. Contrôles du début : droits root, utilisateur et port lus dans l'unité systemd installée, Node (>= 18), yarn, clone Git et installation existante. Une erreur arrête le script avant toute mise à jour.
2. `git pull` dans `/opt/storm-monitor`. La branche `Version_With_Detector` est forcée par le script, qui se relance seul si `upgrade.sh` a changé.
3. Détecte quels fichiers ont changé via `git diff` entre l'ancien et le nouveau HEAD.
4. **Backup auto du `.env`** dans `/var/www/storm-monitor/backend/.env.backups/.env.YYYYMMDDTHHMMSSZ` (rotation : 10 derniers).
5. `rsync` synchronise `/opt` → `/var/www` en préservant runtime (`.env`, `venv/`, `cache/`, `storm_data.json`, `build/`, `node_modules/`).
6. **`pip install`** **seulement avec** `--with-deps` (crée aussi le venv s'il est absent).
7. **`yarn install`** **seulement si** `frontend/package.json` ou `frontend/yarn.lock` a changé, ou si des dépendances manquent dans `node_modules/`.
8. **`yarn build`** **seulement si** un fichier de `frontend/` a changé, ou si le build en place est absent ou périmé.
9. Test d'import des modules Python puis de l'application complète. En cas d'échec, le script s'arrête et le service n'est pas redémarré.
10. Rend les fichiers de `/var/www/storm-monitor` à l'utilisateur du service.
11. `systemctl restart storm-monitor` (toujours, pour recharger les modules Python).
12. Sonde `/api/health` sur le port du service (environ 24 s d'essais). Sans réponse, le script s'arrête avec une erreur.
13. `nginx -t` puis `nginx reload` **seulement si** `install.sh` ou un fichier de config Nginx/systemd du dépôt a changé.

À utiliser **dans 95% des cas**.

**Mode complet (réinstall système)** :

```bash
sudo git -C /opt/storm-monitor pull && sudo bash /opt/storm-monitor/install.sh
```

`install.sh` reprend toute l'installation : paquets apt (Python, ffmpeg, outils de compilation…), MongoDB seulement s'il est absent, `pip install`, `.env` (généré si absent, sinon sauvegardé et complété), build du frontend. Il réécrit le vhost Nginx et l'unit systemd de Storm Monitor, sans toucher aux autres vhosts. Il n'installe ni nginx, ni Node, ni yarn, ni snap. À utiliser :
- Après une migration de serveur
- Si tu as bidouillé Nginx / systemd à la main et veux les remettre d'aplomb
- Si `install.sh` lui-même a changé dans la release

**Comparaison rapide** :

| Étape | `upgrade.sh` | `install.sh` |
|---|---|---|
| `apt install` paquets système | non | oui |
| Installer nginx, Node, yarn | non | non |
| Installer MongoDB | non | si absent |
| `git pull` + `rsync` | oui | oui |
| Backup `.env` | oui | oui |
| `pip install` | avec `--with-deps` | toujours |
| `yarn install` + build | si package.json/frontend changé | toujours |
| Réécrire le vhost Nginx de Storm Monitor | non | oui |
| Réécrire l'unit systemd de Storm Monitor | non | oui |
| Test d'import avant restart | oui | oui |
| Restart backend | oui | oui |
| Sonde `/api/health` | oui | oui |
| Durée typique | 30 s — 2 min | 5 — 15 min |

> Le `.env` n'est jamais écrasé. Les nouveaux champs sont ajoutés vides à la fin **uniquement par `install.sh`**. `upgrade.sh` ne touche pas du tout au contenu du `.env` (il fait juste un backup avant chaque sync).

### Restaurer un `.env` depuis un backup

```bash
ls -lt /var/www/storm-monitor/backend/.env.backups/
cp /var/www/storm-monitor/backend/.env.backups/.env.YYYYMMDDTHHMMSSZ \
   /var/www/storm-monitor/backend/.env
systemctl restart storm-monitor
```

### Vérifier sur quelle branche/commit tourne la prod

```bash
git -C /opt/storm-monitor rev-parse --abbrev-ref HEAD   # → Version_With_Detector
git -C /opt/storm-monitor rev-parse --short HEAD
```

> Note : `/var/www/storm-monitor` n'a **pas** de `.git/` (exclu du rsync). La seule source de vérité branche/commit est `/opt/storm-monitor`.

---

## Diagnostic

```bash
# Service backend
systemctl status storm-monitor
journalctl -u storm-monitor -f
tail -f /var/log/storm-monitor.err.log

# Nginx
nginx -t
tail -f /var/log/nginx/error.log

# MongoDB
systemctl status mongod

# Test API local
curl http://127.0.0.1:8010/api/health
curl 'http://127.0.0.1:8010/api/weather/current?lat=43.0951&lon=-0.0434'
curl 'http://127.0.0.1:8010/api/weather/severe?lat=43.0951&lon=-0.0434&hours=48'
```

---

## En cas de problème

| Symptôme | Action |
|---|---|
| `storm-monitor.service` en boucle de crash | `journalctl -u storm-monitor -n 200` → lire la stack. Souvent : variable `.env` manquante ou venv corrompu. |
| 502 Bad Gateway | Backend down → `systemctl restart storm-monitor`. |
| 404 sur l'app | Build front absent → `cd /var/www/storm-monitor/frontend && yarn build`. |
| Nginx reload échoue | `nginx -t` pour voir l'erreur de syntaxe. |
| `.env` corrompu / mal édité | Restaurer un backup (voir section B). |
| Update a cassé un truc | `cd /opt/storm-monitor && git log --oneline -10`, `git checkout <commit_précédent>`, `bash install.sh`. |

### Reset complet (dernier recours)

```bash
systemctl stop storm-monitor
rm -rf /var/www/storm-monitor
cd /opt/storm-monitor && bash install.sh
```

⚠️ Régénère les secrets `.env` (JWT, VAPID, UPLOAD_API_KEY). Les abonnements push existants deviendront invalides. **Pensez à `cp /var/www/storm-monitor/backend/.env ~/env.save` avant** si vous voulez les conserver.

---

## Pourquoi des dizaines de warnings au `yarn install` ?

Court résumé : **react-scripts (Create React App) est en mode maintenance depuis 2023**. Il embarque des versions figées de :

- `eslint@8.57.1` (l'équipe ESLint a marqué la branche 8 comme non supportée)
- `workbox-*@6.6.1` (toute la famille marquée deprecated)
- `glob@7.2.3`, `rimraf@3.0.2` (versions pré-v4)
- `@babel/plugin-proposal-*` (renommés en `plugin-transform-*` côté Babel)
- `abab`, `svgo@1.x`, `q`, `stable`, `sourcemap-codec`…

Ces packages **fonctionnent toujours** mais ne reçoivent plus de mises à jour. Tant que tu restes sur CRA, ils sont **scellés** dans `react-scripts@5.0.1`. Yarn affiche le warning par hygiène, c'est tout.

### Ce qui a déjà été fait (cosmétique)

1. **Bloc `resolutions` dans `frontend/package.json`** — force les versions corrigeant des CVE sur les sous-dépendances safe :
   - `nth-check@^2.1.1` · `postcss@^8.4.49` · `cookie@^0.7.2`
   - `semver@^7.6.3` · `serialize-javascript@^6.0.2`

   Aucune de ces résolutions ne casse CRA, elles font juste taire les outils d'audit type `npm audit`/`yarn audit`.

2. **Filtre dans `install.sh`** — les lignes `warning …` sont archivées dans `/var/log/storm-monitor-yarn-install.log` au lieu d'inonder le terminal. Le récap final affiche juste `[yarn] N warnings cosmétiques filtrés`.

### Inspecter les warnings après installation

```bash
# Tous les warnings du dernier yarn install
sudo tail -n 100 /var/log/storm-monitor-yarn-install.log | grep '^warning'

# Compter par catégorie
sudo grep '^warning' /var/log/storm-monitor-yarn-install.log | sort | uniq -c | sort -rn | head -20
```

---

## Arborescence cible

```
/opt/storm-monitor/                  # WORK_DIR (git, jamais de runtime ici)
├── .git/
├── backend/
├── frontend/
├── hardware/                        # firmware AS3935 (Version_With_Detector)
├── install.sh
└── upgrade.sh

/var/www/storm-monitor/              # APP_DIR (runtime, géré par les scripts)
├── backend/                         # code backend, venv Python, configuration locale et ses sauvegardes
├── frontend/                        # sources et build servi par Nginx
└── ...                              # caches et données d'exécution

/etc/nginx/
├── conf.d/storm-monitor.conf
├── snippets/storm-monitor-app.conf
└── conf.d/00-default-catchall.conf

/etc/systemd/system/storm-monitor.service
/var/log/storm-monitor.{log,err.log}
```

---

## Aide-mémoire

| Action | Commande |
|---|---|
| **Déployer la dernière version** | `sudo bash /opt/storm-monitor/upgrade.sh --with-deps` |
| Répliquer vers le Kimsufi | `sudo bash /opt/storm-monitor/scripts/sync-to-kimsufi.sh` |
| Réinstall complète (système) | `sudo bash /opt/storm-monitor/install.sh` |
| Redémarrer le backend | `sudo systemctl restart storm-monitor` |
| Recharger Nginx | `sudo systemctl reload nginx` |
| Voir les 100 dernières lignes de logs | `sudo journalctl -u storm-monitor -n 100` |
| Renouveler le certif SSL | `sudo certbot renew` |
| Vérifier branche en prod | `sudo git -C /opt/storm-monitor rev-parse --abbrev-ref HEAD` |
