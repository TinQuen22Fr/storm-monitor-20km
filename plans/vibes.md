# Journal de boucle

## Renommage Dedibox vers dédie OVH

- **Intention** : recenser toutes les références à la Dedibox et planifier le renommage des scripts et de DEPLOY.md.
- **Friction** : `dns.env` et unité systemd du Kimsufi non lisibles ; un `dns.env` non migré enverrait une IP vide à Ionos ; IPv6 et compatibilité du dump MongoDB à confirmer sur les serveurs.
- **Suite** : exécuter les étapes 1 à 6 de `migration-dedie-ovh.md`, puis trancher les lignes 13 et 16 de DEPLOY.md.
