# Procédure de test dans Home Assistant

Cette procédure utilise les actions de lecture de la version 0.7.0. Les actions qui modifient une playlist ou un avis sont listées dans le [README](README.md).

## 0. Sauvegarde
Paramètres → Système → Sauvegardes → « Sauvegarder maintenant ».

## 1. Copier le composant
Copier le dossier `custom_components/amazon_music` du dépôt vers `/config/custom_components/amazon_music` (par exemple via l'add-on Samba ou File editor).
Vérifier que le dossier contient `__init__.py`, `api.py`, `config_flow.py`, `const.py`, `manifest.json`, `services.yaml`, `strings.json`.

## 2. Redémarrer Home Assistant
Paramètres → Système → Redémarrer. Ne pas le faire pendant une coupure ou une automatisation sensible.

## 3. Ajouter l'intégration
Paramètres → Appareils et services → Ajouter une intégration → « Amazon Music (non officiel) ».
Coller la ligne `cookie` complète (récupération décrite dans le README, section « Récupérer les cookies »).

Résultats attendus :
- L'intégration se crée sans erreur.
- Si les cookies sont refusés, reconnecte-toi sur `music.amazon.fr` puis recopie la ligne `cookie` complète d’une requête récente dans l’intégration.
- Si « Connexion impossible » : vérifier l'accès réseau de HA vers `gql.music.amazon.fr`.

## 4. Tester les services
Outils de développement → Actions. Activer « Afficher la réponse ». Commence par `list_playlists` et `search` pour obtenir les identifiants à réutiliser dans les autres actions.

| Service | Données | Attendu |
|---|---|---|
| `amazon_music.get_track` | `track_id` obtenu dans les résultats de recherche | titre, artistes, album et pochette selon le résultat |
| `amazon_music.list_playlists` | `limit: 10` | jusqu’à 10 playlists du compte |
| `amazon_music.get_playlist_tracks` | `playlist_id` obtenu dans la réponse précédente, `limit: 5` | jusqu’à 5 titres de la playlist choisie |
| `amazon_music.search` | `query: bach` | artistes, playlists et titres |

Les services ne modifient rien : ils se lisent seulement.

## 5. Vérifier les journaux
Paramètres → Système → Journaux. Filtrer sur `amazon_music`. Aucune erreur attendue après les tests.

## 6. En cas de problème
- « Erreur GraphQL » : le schéma du site a probablement changé. Ne pas insister, noter le message exact et le renvoyer.
- `invalid_auth` : cookies incomplets ou session Amazon expirée, recoller la ligne `cookie`.

## 7. Retour arrière
1. Paramètres → Appareils et services → Amazon Music → Supprimer.
2. Supprimer le dossier `/config/custom_components/amazon_music`.
3. Redémarrer Home Assistant.

## Sécurité
- Ne jamais mettre les cookies dans une automatisation, un script ou un fichier YAML. Ils restent dans la configuration de l'intégration.
- Ne pas partager les captures d'écran de la configuration de l'intégration.
