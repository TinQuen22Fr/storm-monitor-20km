# Renommage Dedibox vers dédie OVH : scripts et DEPLOY.md

Branche `Version_With_Detector`. Remplace, pour le nommage, les consignes des anciens plans (`DEDIBOX_*` conservé, `PRIMARY_IP`).

## Valeurs

| Élément | Ancien | Nouveau |
|---|---|---|
| IPv4 principal | `51.158.154.131` | `193.70.34.190` |
| IPv6 principal | `2001:0bc8:1600:0004:0208:a2ff:fe0c:6708` | `2001:41d0:303:6be::` |
| Script | `scripts/watchdog-dedibox.sh` | `scripts/watchdog-dedie-ovh.sh` |
| Variables | `DEDIBOX_IP`, `DEDIBOX_IP6` | `DEDIE_OVH_IP`, `DEDIE_OVH_IP6` |
| Sous-commande | `to-dedibox` | `to-dedie-ovh` |

Inchangés : adresses Kimsufi, `sync-to-kimsufi.sh`, `storm-watchdog.{service,timer}`, `/var/lib/storm-watchdog`, `/var/log/storm-watchdog.log`, `/etc/cron.d/storm-sync`.

## Cartographie

| Fichier | Références | Couplage |
|---|---|---|
| `scripts/watchdog-dedibox.sh` | l. 3, 7, 9, 14, 16, 21, 61, 64, 68, 78, 92, 102-107, 118-127 | Appelle `dns-switch.sh` ; génère l'unité avec son propre chemin |
| `scripts/dns-switch.sh` | l. 4, 10, 12, 15, 21, 33, 35, 71, 101 | Lit `/etc/storm-monitor/dns.env` |
| `scripts/sync-to-kimsufi.sh` | l. 3, 4, 10, 49 | Libellés seulement |
| `install.sh` | l. 54, 184 | Message et commentaire seulement |
| `DEPLOY.md` | l. 13, 16, 20-67, 95 | Documentation |
| `upgrade.sh` | aucune | - |

`deploy/` n'existe pas dans le dépôt. Aucun fichier cron ni unité systemd versionné ne cite les noms renommés.

## Étapes

### 1. Renommer le watchdog et adapter la bascule DNS

- **Objectif** : appliquer la convention aux deux scripts dans un seul commit, car ils s'appellent l'un l'autre.
- **Fichiers** : `scripts/watchdog-dedibox.sh` (via `git mv`, mode 755 conservé), `scripts/dns-switch.sh`.
- **Actions** :
  - Watchdog : nom, variable, IP par défaut, appel `to-dedie-ovh`, chemin `ExecStart`, descriptions systemd, journaux et emails. Libellé affiché : « dédie OVH ».
  - DNS : variables, sous-commande, libellé, message d'usage, exemple de configuration en en-tête.
  - DNS, garde-fou : si l'IPv4 cible est vide, arrêt avec erreur avant tout appel d'écriture à l'API. Sans lui, un `dns.env` resté à l'ancien nommage ferait envoyer un champ A vide à Ionos.
- **Vérification** : `bash -n` sur les deux scripts ; `to-dedibox` renvoie l'usage et le code 1 ; `to-dedie-ovh` sans clé API affiche la bascule manuelle.
- **Fin** : aucune occurrence de `dedibox` ni des anciennes adresses dans ces deux fichiers.

### 2. Mettre à jour les libellés restants

- **Fichiers** : `scripts/sync-to-kimsufi.sh`, `install.sh`.
- **Actions** : remplacer Dedibox par dédie OVH. Dans `install.sh`, l. 54 et 184, retirer aussi le compte `quentin`. Aucun changement de logique.
- **Vérification** : `bash -n` ; `git diff` limité aux commentaires et messages.
- **Fin** : aucune occurrence de `dedibox` dans `scripts/`, `install.sh`, `upgrade.sh`.

### 3. Corriger les quatre sections de DEPLOY.md

Requiert l'étape 1.

- **Mises à jour courantes** : titre « (sur le serveur dédie OVH) ». Commandes conservées.
- **Surveillance** : nouveau nom de script, sonde sur l'IP du dédie OVH, retour DNS vers le dédie OVH. Préciser que le Kimsufi, lui aussi chez OVH, est le secours.
- **API Ionos** : nouvelles variables et adresses, `to-dedie-ovh`.
- **AAAA** : IPv6 du serveur dédie OVH, réactivation vers celui-ci au retour.
- **Vérification** : `git diff DEPLOY.md` ; aucun « OVH » seul pour désigner la production.
- **Fin** : seules ces sections changent, hors étape 5.

### 4. Ajouter la note de migration

Requiert l'étape 3. Emplacement : fin de la section Surveillance, avec renvoi depuis la section API Ionos.

Ordre à documenter, sur le Kimsufi :

1. Arrêter `storm-watchdog.timer`.
2. Dans `/etc/storm-monitor/dns.env`, renommer `DEDIBOX_IP` et `DEDIBOX_IP6`, mettre les nouvelles adresses, puis réappliquer le mode 600.
3. Mettre à jour le code avec `upgrade.sh`.
4. Contrôler avec `dns-switch.sh status`.
5. Lancer `watchdog-dedie-ovh.sh --install`, qui réécrit l'unité, puis `--status`.

- **Fin** : la note explique que l'unité actuelle pointe sur un script disparu, donc que la surveillance s'arrête tant que le watchdog n'est pas réinstallé.

### 5. Retirer les informations de connexion de DEPLOY.md

- **Lignes** : l. 13 et 14 (colonne « Accès SSH »), l. 95.
- **Actions** : remplacer uniquement le compte et la méthode par « connus de l'utilisateur ». La règle absolue prime ici sur « aucune autre section ».
- **Vérification** : `grep -nE 'quentin`|root. direct|Accès SSH' DEPLOY.md`.
- **Fin** : aucun compte, port ou méthode de connexion.

### 6. Contrôle final

Requiert les étapes 1 à 5.

```bash
git grep -niE 'dedibox|51\.158\.154\.131|2001:0?bc8' -- . ':!plans' ':!memory' ':!.forge-context'
bash -n install.sh && for f in scripts/*.sh; do bash -n "$f" || exit 1; done
git ls-files -s scripts
```

**Fin** : seuls restent les anciens noms cités par la note de migration de DEPLOY.md ; l. 13, 16 et 95 corrigées.

## Risques

- **Surveillance muette** : `sync-to-kimsufi.sh` sans option met à jour le code du Kimsufi. Le lancer avant la note de migration supprime l'ancien script et fait échouer la sonde chaque minute, sans email.
- **Bascule intempestive** : le dédie OVH doit répondre en HTTPS sur `/api/health` avant la réinstallation, sinon le DNS part vers le Kimsufi après trois échecs.
- **Variables** : le watchdog ne lit pas `dns.env`. Son IP vient de la valeur par défaut du script ; les deux doivent concorder.

## Points à trancher

- TRANCHÉ : l. 13 et 16 de DEPLOY.md à corriger, uniquement la désignation du serveur de production (nom et IPv4), reste inchangé hors étape 5.
- TRANCHÉ : `2001:41d0:303:6be::` est l'adresse réelle, à utiliser telle quelle.
- TRANCHÉ : l. 13, 14 et 95, aucun port, compte ni méthode de connexion ; écrire que ces éléments sont connus de l'utilisateur.
- À TRANCHER : branche `vibecoding-newserv` demandée, absente en local et des références distantes connues.
- `memory/PRD.md` et `memory/kimsufi_constraints.md` : historique, non modifiés.

## Non vérifiable en lecture seule

- Contenu réel de `dns.env` et état du watchdog sur le Kimsufi.
- Restauration sur le Kimsufi d'un dump issu de MongoDB 9.0.9 : DEPLOY.md y indique MongoDB 4.4, écart de versions à tester sur une base d'essai.
