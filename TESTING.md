# Procédure de test dans Home Assistant

Cette procédure concerne le mode historique de la version 0.8.0rc1. Pour le mode navigateur expérimental, suivre `experiments/README.md` ; aucun essai d’écriture Amazon n'est pris en charge dans ce mode. Les vérifications ordinaires (parties 3 et 4) n'altèrent ni playlists ni avis. La mise en service et le renouvellement des cookies peuvent toutefois actualiser la configuration locale de Home Assistant. Les essais d'écriture (parties 5 et 6) et de lecture sur enceinte sont hors procédure par défaut. Voir aussi le [README](README.md).

## Contrôles hors connexion avant installation
Le workflow Session regression tests exécute les tests Python avec des réponses fictives, sans compte Amazon et sans écriture sur le compte. En local : `python -m unittest discover -s tests -v` après installation d'aiohttp. Un résultat vert ne prouve pas la durée réelle d'une session Amazon.

## 0. Sauvegarde
Paramètres → Système → Sauvegardes → « Sauvegarder maintenant ». Conserver une sauvegarde de la configuration et de la version précédente du composant avant toute mise à jour. Protéger la sauvegarde : elle peut contenir des cookies de session.

## 1. Copier le composant
Copier le dossier `custom_components/amazon_music` du dépôt vers `/config/custom_components/amazon_music` (par exemple via l'add-on Samba ou File editor).
Vérifier que le dossier contient `__init__.py`, `api.py`, `config_flow.py`, `const.py`, `manifest.json`, `services.yaml`, `strings.json`.

## 2. Redémarrer Home Assistant
Paramètres → Système → Redémarrer. Ne pas le faire pendant une coupure ou une automatisation sensible.

## 3. Ajouter l'intégration
Paramètres → Appareils et services → Ajouter une intégration → « Amazon Music (non officiel) ».
Coller la ligne `cookie` complète (récupération décrite dans le README, section « Récupérer les cookies »). Pour une installation existante, ne pas créer de doublon : utiliser « Reconfigurer » si la session doit être renouvelée. Les jetons CSRF sont récupérés automatiquement depuis `config.json` ; à partir de la version 0.7.0, les cookies renouvelés sont enregistrés automatiquement et la session est entretenue toutes les 4 minutes.

Résultats attendus :
- L'intégration se crée sans erreur.
- Si les cookies sont refusés, reconnecte-toi sur `music.amazon.fr` puis recopie la ligne `cookie` complète d’une requête récente dans l’intégration.
- Si « Connexion impossible » : vérifier l'accès réseau de HA vers `gql.music.amazon.fr`.

## 4. Tester les services de lecture (procédure par défaut)
Outils de développement → Actions. Activer « Afficher la réponse ». Commence par `list_playlists` et `search` pour obtenir les identifiants à réutiliser dans les autres actions.

| Service | Données | Attendu |
|---|---|---|
| `amazon_music.get_track` | `track_id` obtenu dans les résultats de recherche | titre, artistes, album et pochette selon le résultat |
| `amazon_music.list_playlists` | `limit: 10` | jusqu’à 10 playlists du compte |
| `amazon_music.get_playlist_tracks` | `playlist_id` obtenu dans la réponse précédente, `limit: 5` | jusqu’à 5 titres de la playlist choisie |
| `amazon_music.search` | `query: bach` | suggestions selon les résultats disponibles |
| `amazon_music.list_followed_playlists` | `limit: 10` | jusqu’à 10 playlists suivies |
| `amazon_music.search_catalog` | `query: bach`, `types: [track]`, `limit: 5` | jusqu’à 5 résultats de type titre, regroupés dans `results` |

Ces six services ne modifient ni les playlists ni les avis. Une liste vide peut être normale. Ne pas utiliser d'identifiant d'exemple provenant d'un autre compte.

## 5. Tester les services d'écriture (facultatif, après accord explicite)

Ne lancer ces essais qu'après accord explicite du titulaire du compte. Ils s'effectuent exclusivement sur une nouvelle playlist de test, jamais sur une playlist personnelle ni sur « Mes Likes ». Les actions d'écriture acceptent l'affichage d'une réponse ; vérifier son contenu avant de passer à l'étape suivante.

| Service | Données | Effet et réversibilité |
|---|---|---|
| `amazon_music.create_playlist` | `title: TEST ADRIA` (ajouter un suffixe unique) | crée une playlist ; conserver l'`id` renvoyé |
| `amazon_music.add_track_to_playlist` | `playlist_id` de test, `track_id` choisi, `reject_duplicates: true` | ajoute à la fin de la playlist ; retirer uniquement le titre ajouté |
| `amazon_music.remove_track_from_playlist` | mêmes `playlist_id` et `track_id` | retire la première occurrence ; un nouvel ajout ne restaure pas nécessairement la position initiale |
| `amazon_music.set_track_like` | `track_id`, `state: LIKE`, `NEUTRAL` ou `DISLIKE` | modifie l'avis au niveau du compte, même pour un titre de la playlist de test |
| `amazon_music.delete_playlist` | `playlist_id` de test | suppression définitive ; voir partie 6 |

Déroulé minimal : créer une playlist vide, relever son identifiant exact, vérifier qu'elle est vide, ajouter un seul titre et confirmer sa présence en lecture seule, retirer ce même titre et confirmer son absence. Ne pas réessayer automatiquement une écriture dont le résultat est incertain. Vérifier après chaque action la réponse et les entités concernées.

L'essai de changement d'avis nécessite un accord distinct. Relever au préalable la valeur `like_state` via `get_track` ; si elle est inconnue, ne pas modifier l'avis. Si l'essai est autorisé, rétablir l'état initial et le contrôler en lecture seule.

`play_on_alexa` n'est pas un test de consultation : il demande une lecture sur les enceintes choisies. Le tester séparément, uniquement après accord, avec `entity_id` et un seul des paramètres `playlist_id`, `track_id` ou `query`.

## 6. Tester la suppression de playlist (facultatif, définitif)

La suppression ne fait pas partie des tests ordinaires. Ne supprimer la playlist de test qu'après un accord explicite distinct et en ayant vérifié son identifiant et son titre avec une action de lecture. Contrôler `deleted: true` dans la réponse puis son absence de la liste. Une sauvegarde de Home Assistant ne restaure pas une playlist supprimée côté Amazon. En cas de doute, conserver la playlist de test.

## 7. Vérifier les journaux
Paramètres → Système → Journaux. Filtrer sur `amazon_music`. Aucune erreur attendue après les tests.

## 8. En cas de problème
- « Erreur GraphQL » : le schéma du site a probablement changé. Ne pas insister, noter le message exact et le renvoyer.
- `invalid_auth` : cookies incomplets ou session Amazon expirée. Suivre la demande de réauthentification de Home Assistant ou utiliser « Reconfigurer », selon le README. Ne pas divulguer les cookies ou jetons ni les copier dans les journaux.

## 9. Retour arrière
1. En cas de régression après mise à jour, restaurer le dossier du composant de la version précédente depuis la sauvegarde, sans supprimer l'entrée de configuration existante.
2. Redémarrer Home Assistant à un moment approprié et vérifier les entités et les actions de lecture.
3. Si nécessaire, restaurer la sauvegarde de configuration après validation du titulaire de l'instance. Les changements effectués sur le compte Amazon ne sont pas annulés par la restauration locale.

## Sécurité
- Ne jamais mettre les cookies dans une automatisation, un script ou un fichier YAML. Ils restent dans la configuration de l'intégration.
- Ne pas partager les captures d'écran de la configuration de l'intégration.
