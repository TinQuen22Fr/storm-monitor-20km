# Migration Dedibox vers nouveau serveur (ns3062706)

Procédure de référence : `DEPLOY.md`, section A. Ce fichier ne liste que les écarts à adapter pour ce serveur. Remplace les copies de `plans/plans/` et `plans/plans/plans/`.

## 1. Cible confirmée

| Élément | Valeur |
|---|---|
| OS | Ubuntu 26.04.1 LTS, x86_64, AVX |
| Ressources | 8 threads, 31 Gi RAM, 3,4 To libres |
| IPv4 | `193.70.34.190` |
| IPv6 | `2001:41d0:303:6be::` |
| Utilisateur | `ubuntu`, sudo sans mot de passe |
| Python / Node | 3.14.4 / 26.13.1 |
| nginx / MongoDB | 1.31.11 / 9.0.9 (compilé main) |
| Pare-feu ufw | inactif |
| Ports pris | 80, 443, 4000, 8001 (uvicorn, a priori la Forge), 8787, 11434, 20128, 20130, 27017 |
| Ports libres | 8003 (API), 8080 (détecteur), 443/udp (HTTP/3) |
| Cohabitation | Forge, previews Docker/bwrap, futurs sites |
| Kimsufi | secours, inchangé : `5.135.160.56`, `2001:41d0:8:e338::1` |
| Domaine | `storm-monitor.quentin-astro.fr`, DNS IONOS |
| Arrêt Dedibox | 31/12/2026 |

## 2. Problèmes constatés dans les scripts

| Priorité | Fichier | Constat | Correction |
|---|---|---|---|
| Critique | `install.sh` | Retire `default_server` (port 80) des autres vhosts, supprime `sites-enabled/default`, installe un catch-all 444 | Ne toucher à aucun vhost tiers |
| Critique | `install.sh` | `apt-get purge 'nginx*'` si nginx n'est pas détecté ou trop ancien | Interdire la purge, arrêter avec une erreur |
| Critique | `upgrade.sh`, `sync-to-kimsufi.sh` | Port de repli 8001 : sur ce serveur, une autre appli répond, la sonde peut valider à tort | 8003 |
| Bloquant | `install.sh`, `upgrade.sh` | Python 3.11/3.12 exigé, système en 3.14 | Accepter 3.14 et adapter les pins incompatibles par marqueur `python_version` (Kimsufi inchangé) |
| Haute | `install.sh`, `upgrade.sh` | `RUN_USER=root`, unité systemd `User=root` | Service sous `ubuntu` |
| Haute | `sync-to-kimsufi.sh` | Réplication 9.0 vers version plus ancienne, avec `--drop` et erreurs masquées | Restaurer dans une base temporaire, vérifier, puis basculer |
| Moyenne | `install.sh` | Vhost 8080 du détecteur absent | L'ajouter, limité à `/api/upload_storm` |
| Moyenne | `install.sh` | Snap curl installé et alias système `curl` | Supprimer |
| Moyenne | `upgrade.sh` | Build limité à 1024 Mo | 4096 sur ce serveur, 1024 conservé sur le Kimsufi |
| Moyenne | `watchdog-dedibox.sh`, `dns-switch.sh` | Ancienne IP Dedibox | Nouvelles IPv4 et IPv6 |

Rien à corriger : nginx 1.31 et Node 26 passent les contrôles de version, `mongod` présent donc non réinstallé.

## 3. Étapes

### Étape 1 : sauvegarder la Dedibox
- **Objectif** : conserver tout ce qui est absent du dépôt.
- **Éléments** : `.env`, `firebase-admin.json`, `proxies.json` si présent, `storm_data.json`, uploads, dump `storm_lourdes`, `/etc/letsencrypt`, `/etc/storm-monitor`, crons du watchdog et de la réplication.
- **Vérification** : sommes de contrôle identiques des deux côtés.
- **Fin** : copie complète sur le nouveau serveur, droits 600 sur les secrets.

### Étape 2 : adapter `install.sh`
- **Objectif** : installer sans perturber la Forge.
- **Fichier** : `install.sh`.
- **Actions** :
  1. Utilisateur du service : `SUDO_USER`, sinon `root` (Kimsufi inchangé).
  2. Unité systemd : utiliser cet utilisateur, garder `NoNewPrivileges`, interdire l'accès aux sockets Docker et LXD.
  3. Python : utiliser le 3.14.4 du système, garder 3.11/3.12 acceptés pour le Kimsufi. Adapter `backend/requirements.txt` par marqueur `python_version` pour les pins incompatibles, au minimum `pydantic`.
  4. nginx : ne plus purger, ne plus modifier les vhosts tiers, supprimer le catch-all. Tester la configuration avant tout rechargement.
  5. HTTP/3 : l'activer seulement si le module est compilé.
  6. Ajouter le vhost 8080.
  7. Retirer snap et l'alias `curl`.
- **Vérification** : `bash -n install.sh`, puis `sudo nginx -t`.
- **Fin** : deux exécutions sans erreur, Forge accessible après chacune.

### Étape 3 : adapter `upgrade.sh`
- **Requiert** : étape 2.
- **Fichier** : `upgrade.sh`.
- **Actions** : lire l'utilisateur dans l'unité systemd installée (fiable aussi depuis un cron), port de repli 8003, mémoire de build selon la RAM, même recherche de Python qu'à l'étape 2.
- **Vérification** : `bash -n upgrade.sh`, puis exécution avec `--with-deps`.
- **Fin** : `/api/health` répond sur 8003, fichiers toujours à `ubuntu`.

### Étape 4 : adapter les scripts de secours
- **Requiert** : version MongoDB réelle du Kimsufi.
- **Fichiers** : `scripts/dns-switch.sh`, `scripts/watchdog-dedibox.sh`, `scripts/sync-to-kimsufi.sh`.
- **Actions** : nouvelles IP, port de repli 8003, réplication sécurisée. Conserver les noms `DEDIBOX_*` et `to-dedibox` pour ne pas casser crons et `dns.env`.
- **Vérification** : `bash -n` sur chaque script, `dns-switch.sh status`, réplication vers une base de test.
- **Fin** : nombres de documents identiques des deux côtés.

### Étape 5 : installer sur le nouveau serveur
- **Requiert** : étapes 1 à 3.
- **Actions, dans l'ordre** : déposer les fichiers runtime dans `/var/www/storm-monitor/backend`, restaurer les certificats, lancer `sudo bash install.sh`, restaurer la base, redémarrer le service.
- **Attention** : sans `.env` déposé avant, le script génère de nouvelles clés et les abonnements push sont perdus.
- **Vérification** : `/api/health` en local, puis HTTPS avec `curl --resolve` vers la nouvelle IP.
- **Fin** : API, interface, base et push de test corrects avant tout changement DNS.

### Étape 6 : basculer
- **Requiert** : étapes 4 et 5.
- **Actions, dans l'ordre** : baisser le TTL la veille, suspendre watchdog et réplication sur la Dedibox, arrêter son API, dernier dump et dernière copie de `storm_data.json`, restaurer, changer A et AAAA, activer watchdog et réplication avec les nouvelles IP.
- **Vérification** : `dig` A et AAAA, `/api/health` en HTTPS, réception d'un envoi du détecteur.
- **Fin** : trafic et détecteur sur le nouveau serveur.
- **Retour arrière** : remettre les IP Dedibox, redémarrer son API.

### Étape 7 : finaliser
- **Requiert** : étape 6.
- **Fichiers** : `DEPLOY.md`, `hardware/README.md`.
- **Actions** : documenter, tester le renouvellement TLS, observer au moins une semaine.
- **Fin** : Dedibox résiliée avant le 31/12/2026.

## 4. Risques

- **MongoDB du Kimsufi** : sans AVX, `install.sh` y installe la 4.4, pas la 8. MongoDB 5.0 et suivants exigent AVX sur x86_64. Un dump 9.0 vers 4.4 n'est pas garanti.
- **Pilotes** : `pymongo` 4.5.0 et `motor` 3.3.1 sont antérieurs à MongoDB 9.0, à tester.
- **Service sous `ubuntu`** : mieux que root, mais ce compte appartient aux groupes `docker` et `lxd`, équivalents à root. D'où le blocage des sockets à l'étape 2.
- **Détecteur** : si le firmware vise le domaine, le DNS suffit. S'il vise une IP, il cessera d'émettre à l'arrêt de la Dedibox.
- **ufw inactif** : les ports 8080/tcp et 443/udp sont ouverts côté ufw. Si ufw est activé un jour, autoriser d'abord le port 22.

## 5. Non vérifiable en lecture seule

- Configuration nginx de la Forge et de cloudflared.
- Modules compilés dans nginx.
- Installation des dépendances et `import server` sous Python 3.14.4.
- Build frontend sous Node 26.
- Adresse réellement flashée dans le détecteur.
