- **Intention** : Synthétiser et fusionner l'historique de conversation selon les consignes strictes (condensé, puces, faits techniques, décisions, points ouverts).
- **Friction** : Aucune.
- **Suite** : Fournir la réponse résumée directe et concise à l'utilisateur.

### Adaptation install.sh (nouveau serveur)
- **Intention** : Adapter `install.sh` : utilisateur `ubuntu`, port 8010, Python 3.14, nginx existant conservé, vhost dans `conf.d/`, sans Snap.
- **Friction** : `bash -n` OK, script non exécuté. `pydantic-core 2.16.3`, `pymongo 4.5.0`, `pillow 10.4.0` sans wheel cp314 sur PyPI.
- **Suite** : Décision de l'utilisateur sur les pins de `requirements.txt`.

### install.sh : Node nvm et message certbot
- **Intention** : Utiliser le Node nvm de `ubuntu` sans rien installer ; retirer `apt install python3-certbot-nginx`.
- **Friction** : Script non exécuté sur le serveur ; `runuser` exige root, donc non testable en sandbox.
- **Suite** : Décision de l'utilisateur sur les pins de `requirements.txt`.
### requirements.txt : Python 3.14 + 3.11/3.12
- **Intention** : Relever pydantic 2.12.0, pymongo 4.15.2, pillow 11.3.0, motor 3.7.0 (imposé par pymongo).
- **Friction** : Résolution pip à blanc OK, aucune installation ni import réel. `py-vapid` et `http-ece` en sdist pur Python.
- **Suite** : Installer dans un venv 3.14 sur le nouveau serveur et lancer `import server`.

### [2026-12-31] Renommage Dedibox vers dédié OVH
- **Intention** : Renommer watchdog, variables et sous-commande, nouvelles adresses, `DEPLOY.md` et note de migration du Kimsufi.
- **Friction** : `bash -n` et simulation (`curl` factice) OK ; API Ionos, systemd et `dns.env` réels du Kimsufi non testés.
- **Suite** : Appliquer la note de migration sur le Kimsufi avant tout `sync-to-kimsufi.sh` complet.

### [2027-01-01] Vigilance : alertes MeteoAlarm ignorées
- **Intention** : Mapper les codes 7, 12 et 13, garder le niveau des codes inconnus, rapprocher par nom les zones sans géocode.
- **Friction** : `.venv` cassé (`/usr/bin/python3.12` absent), tests lancés avec le `python3` système et les paquets du `.venv`. Tests API non lancés.
- **Suite** : Ajouter le filtre « Vagues-submersion » dans `VigilancePage.jsx`.

### [2027-01-01] Vigilance : intégration de vagues-submersion
- **Intention** : Ajouter le filtre de la page Vigilance et passer la liste stricte des tests à 9 phénomènes.
- **Friction** : Backend complet non démarrable (`pydantic_core` compilé pour Python 3.12) : suite complète 48 réussis, 151 échecs, 15 erreurs. Tests vigilance rejoués sur un serveur local minimal : 22 réussis, 1 échec lié à la météo du jour.
- **Suite** : Relancer la suite complète avec un venv Python 3.14 et une base de test.

### [2027-01-01] Web push : clé VAPID rejetée
- **Intention** : Passer à `webpush()` un objet `Vapid01` construit au premier envoi et mis en cache, au lieu du PEM.
- **Friction** : 3 tests hors ligne réussis ; envoi réel non testé. `Vapid01` émet l'ancien en-tête `WebPush`, pas `vapid t=,k=` (RFC 8292).
- **Suite** : Vérifier un envoi réel sur chaque navigateur abonné.

### [2027-01-01] Web push : passage à Vapid02
- **Intention** : Remplacer `Vapid01` par `Vapid02` dans `push.py` et son test, pour émettre l'en-tête de la RFC 8292.
- **Friction** : Envoi réel non testé.
- **Suite** : Vérifier un envoi réel sur chaque navigateur abonné.

### [2027-01-01] Couche Nuages : VIIRS NOAA-20
- **Intention** : Remplacer la couche GIBS MODIS Terra, arrêtée, par VIIRS NOAA-20 et corriger les libellés.
- **Friction** : Aucune ; tuiles NOAA-20 servies (200) du 29 au 31/12/2026, Terra en 404.
- **Suite** : Contrôler la couche « Nuages » en production après déploiement.
