# Migration Dedibox vers nouveau serveur AVX

## Infos à fournir
1. Sortie des commandes de diagnostic (OS, CPU, RAM, disque, IP, ports, sudo).
2. Nom de l'utilisateur sudo.
3. Autres sites ou applications sur ce serveur.
4. Kimsufi conservé comme secours, IP inchangées ?
5. Domaine `storm-monitor.quentin-astro.fr` conservé ?
6. Hôte et port réellement flashés dans le détecteur AS3935.
7. Service sous compte dédié `storm` (recommandé) ou root (actuel) ?

## Constats
- `install.sh` et `upgrade.sh` exigent EUID 0 : `sudo bash` suffit, sudo sans mot de passe déjà compatible.
- Service en `User=root` en dur, sans lien avec `RUN_USER`.
- Ne pas lancer le service sous le compte sudo sans mot de passe : une faille de l'API donnerait root.
- Dépôts nginx et MongoDB en dur sur Ubuntu, paquet `ubuntu-keyring` : Debian non géré.
- AVX détecté : MongoDB 8.0 choisi automatiquement.
- Python 3.11 ou 3.12 obligatoire.
- Domaine répété en dur malgré la variable `DOMAIN`.
- `install.sh` retire `default_server` du port 80 des autres vhosts.
- Vhost 8080 du détecteur absent de `install.sh`.
- `upgrade.sh` : repli port 8001 au lieu de 8003 (seulement si l'unité est introuvable), build limité à 1024 Mo.

## Étapes
1. **Sauvegarder la Dedibox.** Fichiers : `.env`, `firebase-admin.json`, `storm_data.json`, uploads, dump MongoDB, `/etc/letsencrypt`, `/etc/storm-monitor`. Vérification : sommes de contrôle, archive lisible. Fin : copie hors Dedibox.
2. **Adapter `install.sh`.** Compte de service, `User=`/`Group=`, propriétaire du `.env` après génération, domaine via `DOMAIN`, dépôts selon l'OS, vhost 8080. Vérification : `bash -n install.sh`. Fin : deux exécutions successives sans erreur. Requiert les infos 1 à 7.
3. **Adapter `upgrade.sh`.** Même compte, repli 8003, mémoire de build selon la RAM, domaine. Vérification : `bash -n upgrade.sh`. Fin : `/api/health` répond après mise à jour. Requiert l'étape 2.
4. **Adapter `scripts/*.sh`.** IP du principal, libellés, suppression si Kimsufi abandonné. Vérification : `bash -n`, `dns-switch.sh status`. Fin : le watchdog sonde la nouvelle IP. Requiert l'info 4.
5. **Installer.** Déposer `.env` et fichiers runtime AVANT `install.sh`, sinon nouveaux secrets générés. Restaurer certificats et base. Vérification : `/api/health`, comptage des collections, push de test. Requiert 1 à 3.
6. **Basculer.** Suspendre le watchdog, dernier dump, DNS A et AAAA, réactiver. Vérification : `dig`, HTTPS, détecteur en ligne. Requiert 4 et 5.
7. **Finaliser.** `DEPLOY.md`, `hardware/README.md`, renouvellement TLS testé, plusieurs jours d'observation, puis résiliation Dedibox. Requiert 6.

## Risques
- Dump MongoDB 4.4 restauré en 8.0, puis réplication 8.0 vers 4.4 : versions majeures différentes, à tester avant bascule.
- Compte non root : droits d'écriture sur `.env`, cache, `storm_data.json` et uploads à vérifier.
- Watchdog actif pendant la bascule : il peut rediriger le DNS.
- Ancien AAAA conservé : les clients IPv6 iraient encore vers la Dedibox.

## Non vérifiable ici
Contenu de la Dedibox et du nouveau serveur, versions MongoDB en production, configuration flashée du détecteur.
