- **Intention** : Résumer l'historique de conversation pour libérer la fenêtre de contexte.
- **Friction** : Informations du nouveau serveur (IP, OS, accès) et fichiers de sauvegarde Dedibox non vérifiables en lecture seule.
- **Suite** : Fournir la synthèse demandée sous forme de puces courtes.

- **Intention** : Caler la migration sur `DEPLOY.md`, avec Python 3.14.4 comme cible.
- **Friction** : `install.sh` et `upgrade.sh` refusent Python 3.14 ; compatibilité des pins non testée.
- **Suite** : Adapter `install.sh` et `requirements.txt` avant l'étape A.2 de la doc.
