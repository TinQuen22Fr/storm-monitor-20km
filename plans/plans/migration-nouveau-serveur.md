# Migration — Dedibox → nouveau serveur AVX

> REMPLACÉ par `plans/migration-nouveau-serveur.md` dans le sous-dossier `plans/` voisin. Ne plus suivre cette version.

**Objet** : la Dedibox (principal actuel, `51.158.154.131`) ferme fin du mois. Un nouveau
serveur AVX (plus de RAM) la remplace. Corriger `install.sh`, `upgrade.sh` et les 3 scripts
bi-serveurs pour installer/reprendre la prod sur ce nouveau serveur.

---

## 1. Infos à collecter avant toute correction (bloquant)

### 1.1 Nouveau serveur (principal)
| # | Info | Valeur actuelle Dedibox | À fournir |
|---|---|---|---|
| 1 | IPv4 publique | `51.158.154.131` | ? |
| 2 | IPv6 (optionnelle) | `2001:0bc8:1600:4:208:a2ff:fe0c:6708` | ? (vide si aucune) |
| 3 | OS + version | — | Ubuntu 22.04 / 24.04 / Debian 12 ? |
| 4 | Accès : root direct ou user+sudo | `quentin` + sudo | nom d'utilisateur réel |
| 5 | CPU AVX confirmé | non (SSE4.2) | `grep -o '\bavx\b' /proc/cpuinfo` |
| 6 | RAM / disque | — | taille (ajuste build + cache Mongo) |
| 7 | Firewall actif | — | ufw ? ports 80, 443/tcp, 443/udp, 8080/tcp |
| 8 | snapd disponible | — | oui/non (curl3 HTTP/3, cosmétique) |

### 1.2 Kimsufi (secours)
| # | Info | Valeur actuelle | À confirmer |
|---|---|---|---|
| 9 | Kimsufi conservé comme secours ? | `5.135.160.56`, root direct | oui/non |
| 10 | Si oui : IP/IPv6 inchangées | `2001:41d0:8:e338::1` | ? |

### 1.3 DNS / domaine
| # | Info | Valeur actuelle | À confirmer |
|---|---|---|---|
| 11 | Domaine conservé | `storm-monitor.quentin-astro.fr` | oui/non |
| 12 | API Ionos (dns-switch) | clé + zone `quentin-astro.fr` | migrer `/etc/storm-monitor/dns.env` |

### 1.4 Secrets / runtime à récupérer sur la Dedibox AVANT fermeture
| # | Fichier | Rôle | Conséquence si perdu |
|---|---|---|---|
| 13 | `/var/www/storm-monitor/backend/.env` | JWT, VAPID, UPLOAD_API_KEY, Resend, webhooks, Xweather | regénérer tout, abonnements push VAPID invalides |
| 14 | `/var/www/storm-monitor/backend/firebase-admin.json` | push FCM | notifications Android mortes |
| 15 | `/var/www/storm-monitor/backend/proxies.json` (si existe) | — (référencé par sync, absent du repo) | vérifier existence |
| 16 | `/var/www/storm-monitor/backend/storm_data.json` | données détecteur AS3935 | historique détecteur perdu |
| 17 | Base MongoDB complète | impacts/historique 30 j | `mongodump --db storm_lourdes --archive` |
| 18 | Certificats Let's Encrypt | HTTPS | sinon regénérer après bascule DNS |

### 1.5 Détecteur AS3935
| # | Info | À vérifier |
|---|---|---|
| 19 | `hardware/*.ino` : `SERVER_HOST`/`SERVER_PORT` | IP codée en dur ou domaine ? reflash si IP change |
| 20 | Port 8080 (upload HTTP clair) | ouvrir + vhost `/api/upload_storm` sur nouveau serveur |

---

## 2. Cartographie des points codés en dur

| Fichier | Points durs |
|---|---|
| `install.sh` | `RUN_USER=root`, `DOMAIN`, `BACKEND_PORT=8003`, `WORK_DIR=/opt/storm-monitor`, `APP_DIR=/var/www/storm-monitor`, `User=root` systemd, `STORM_DATA_FILE` hardcodé dans `.env` généré |
| `upgrade.sh` | `RUN_USER=root`, fallback `SVC_PORT=8001` (FAUX → réel 8003), `NODE_OPTIONS=--max-old-space-size=1024` |
| `scripts/sync-to-kimsufi.sh` | `KIMSUFI_HOST=5.135.160.56`, `KIMSUFI_USER=root`, `APP_DIR`/`REMOTE_*` |
| `scripts/watchdog-dedibox.sh` | `DEDIBOX_IP=51.158.154.131`, `DOMAIN`, nom « dedibox » partout |
| `scripts/dns-switch.sh` | `DEDIBOX_IP`, `KIMSUFI_IP`, `DEDIBOX_IP6`, `KIMSUFI_IP6`, `DNS_ZONE`, `DNS_RECORD` |

Déjà compatible AVX : `install.sh` sélectionne MongoDB 8.0 si `avx` présent dans `/proc/cpuinfo`
(le fallback 4.4/libssl1.1 ne se déclenchera pas sur le nouveau serveur — le garder pour portabilité).

---

## 3. Corrections — étapes numérotées

### Étape 1 — Paramétrer `install.sh`
Objectif : rendre user, domaine, port, chemins surchargeables ; ne plus forcer root.
- Fichier : `install.sh`.
- Modifs :
  - `RUN_USER` = détecté : `SUDO_USER` si défini, sinon `root`.
  - `DOMAIN`, `BACKEND_PORT`, `WORK_DIR`, `APP_DIR` lisibles depuis env (défauts = valeurs actuelles).
  - `User=`/`Group=` systemd → `$RUN_USER`.
  - `STORM_DATA_FILE` dans le `.env` généré → dérivé de `$APP_DIR` (pas de chemin figé).
  - Commentaires « Kimsufi/Atom » → génériques (principal AVX).
- Vérification : `bash -n install.sh` ; relance idempotente.
- Critère : le script installe avec un user non-root sans `chown` cassé.

### Étape 2 — Paramétrer `upgrade.sh` + corriger le fallback port
Objectif : même user détecté ; sonde santé sur le bon port.
- Fichier : `upgrade.sh`.
- Modifs :
  - `RUN_USER` détecté (idem étape 1).
  - `SVC_PORT` fallback `8001` → `8003` (ou constante partagée avec install).
  - `NODE_OPTIONS` : relever `1024` → `4096` ou retirer (RAM abondante).
  - `chown -R "$RUN_USER"` cohérent avec step 1.
- Vérification : `bash -n upgrade.sh` ; run `--with-deps` sur nouveau serveur.
- Critère : `/api/health` répond réellement (port 8003).
- Dépendance : étape 1.

### Étape 3 — Corriger les scripts bi-serveurs
Objectif : remplacer IP/`dedibox` par « principal » et nouvelles IP.
- Fichiers : `scripts/sync-to-kimsufi.sh`, `scripts/watchdog-dedibox.sh`, `scripts/dns-switch.sh`.
- Modifs :
  - `KIMSUFI_HOST`/`KIMSUFI_USER` → env override (défauts actuels si Kimsufi conservé).
  - `DEDIBOX_IP` → `PRIMARY_IP` (nouvelle IP du serveur AVX), nom « dedibox » → « primary ».
  - `dns-switch.sh` : nouvelles IP v4/v6 principal + secours.
- Vérification : `bash -n` chaque script ; `dns-switch.sh status` en lecture seule.
- Critère : watchdog sonde la bonne IP ; DNS bascule vers la bonne cible.
- Dépendance : infos 1.1, 1.2.

### Étape 4 — Migration des secrets/runtime (opérationnelle, hors code)
Objectif : recopier les fichiers listés en 1.4 depuis la Dedibox AVANT fermeture.
- Fichiers : `.env`, `firebase-admin.json`, `storm_data.json`, dump Mongo, certs.
- Vérification : `systemctl restart storm-monitor` + `/api/health` + push test.
- Critère : abonnements push et détecteur fonctionnels sans regénération.
- Dépendance : étapes 1-2 (install sur nouveau serveur) puis bascule DNS.

### Étape 5 — Vhost détecteur (port 8080)
Objectif : rouvrir l'upload HTTP clair du détecteur sur le nouveau serveur.
- Fichier : `hardware/README.md` (doc) + vhost nginx + firewall.
- Vérification : `curl -X POST .../api/upload_storm` → 200.
- Critère : détecteur « EN LIGNE » sur `/detector`.
- Dépendance : étape 4 (UPLOAD_API_KEY identique).

### Étape 6 — Docs
Objectif : mettre à jour `DEPLOY.md`, `README` bi-serveurs.
- Fichiers : `DEPLOY.md`, `hardware/README.md`.
- Vérification : relecture.
- Critère : plus aucune mention `51.158.154.131`.

---

## 4. Ordonnancement

1. Collecter infos §1 (bloquant tout).
2. Étapes 1 → 2 (code install/upgrade).
3. Étape 3 (bi-serveurs) en parallèle de 1-2.
4. Installer sur nouveau serveur → Étape 4 (migration runtime + dump Mongo) → certbot HTTPS.
5. Étape 5 (détecteur) → Étape 6 (docs).
6. Bascule DNS finale (Ionos) → watchdog re-sonde → fermeture Dedibox.

## 5. Points non vérifiables en lecture seule

- Existence réelle de `backend/proxies.json` et `backend/firebase-admin.json` sur la Dedibox (absents du repo).
- Version nginx.org stable installable et support réel de `http3 on;` sur le nouvel OS.
- Disponibilité de `snapd` (curl3) et de Python 3.11/3.12 sur le nouvel OS.
- Contenu exact du `.env` prod (masqué) — à copier tel quel, jamais régénérer.

## 6. Commandes de vérification

```bash
bash -n install.sh upgrade.sh scripts/*.sh
grep -o '\bavx\b' /proc/cpuinfo          # nouveau serveur : doit renvoyer avx
mongodump --db storm_lourdes --archive=/tmp/storm.arc   # AVANT fermeture Dedibox
curl -fsS http://127.0.0.1:8003/api/health
bash scripts/dns-switch.sh status
```
