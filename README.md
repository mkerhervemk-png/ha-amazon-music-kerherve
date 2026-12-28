# Amazon Music pour Home Assistant (non officiel)

Intégration personnalisée qui réutilise la session de **music.amazon.fr**.
Version 0.8.0rc1 (candidat expérimental ; ne pas déployer sur une instance de production sans essai réel) : entités, lecture, écriture et lancement sur Alexa. Voir la [procédure de test en lecture seule](TESTING.md).

> ⚠️ Non officielle. Amazon ne fournit pas d'API publique pour Amazon Music (la Web API est en bêta fermée).
> Cette intégration rejoue les requêtes internes du site. Elle peut cesser de fonctionner à chaque mise à jour du site, et son usage n'est pas prévu par les conditions d'Amazon.

## Entités
Regroupées sous l'appareil « Amazon Music », relues toutes les 30 minutes :
- `binary_sensor.amazon_music_connexion` : session valide ou non.
- `sensor.amazon_music_playlists`, `sensor.amazon_music_playlists_suivies` : nombre, liste en attribut `playlists`.
- `sensor.amazon_music_titres_aimes`, `sensor.amazon_music_dernier_titre_aime` (avec pochette).
- `select.amazon_music_playlist` : choix d'une playlist, identifiant en attribut `playlist_id`.
- `button.amazon_music_actualiser`.

## Services
Lecture (réponse obligatoire) :
- `get_track` : titre, artistes, album, pochette, durée, avis.
- `list_playlists` : playlists créées par le compte, toutes les pages.
- `list_followed_playlists` : playlists suivies, toutes les pages.
- `get_playlist_tracks` : titres d'une playlist avec artistes, pages suivies jusqu'à `limit`.
- `search` : suggestions rapides.
- `search_catalog` : recherche complète par type (`track`, `artist`, `album`, `playlist`).

Écriture (modifient le compte Amazon Music) :
- `create_playlist`, `delete_playlist` (suppression définitive).
- `add_track_to_playlist`, `remove_track_from_playlist`.
- `set_track_like` : `LIKE`, `NEUTRAL` ou `DISLIKE`.

Lecture sur enceinte :
- `play_on_alexa` : transmet une demande à Alexa Media Player (`media_player.play_media`, type `AMAZON_MUSIC`). Alexa cherche par nom : le résultat dépend de sa compréhension du titre.

## Connexion navigateur expérimentale (lecture seule)

Voir [le compagnon navigateur local](experiments/README.md). Le mode historique par cookies reste disponible et conserve les services existants. Le nouveau mode est désactivé tant qu’il n’est pas choisi : aucun cookie Amazon n’est exporté, aucun mot de passe n’est stocké par l’intégration. Les écritures Amazon sont intentionnellement bloquées dans ce mode jusqu’à validation de Guardian et des tests réels. La connexion et l’API officielle restent dépendantes des autorisations Amazon.

## Session expirée
Depuis la version 0.7.0, les cookies qu'Amazon renouvelle (Set-Cookie, notamment `session-token`) sont repris automatiquement et enregistrés dans la configuration, et la session est entretenue toutes les 4 minutes. Avant, la ligne collée restait figée et devenait périmée au bout de quelques minutes.

En 0.7.1, le maintien de session et les requêtes ne se chevauchent plus ; un ancien client ne peut pas écraser une session reconfigurée. Les redirections sont refusées et les expirations explicites respectées. Cela limite les reconnexions évitables, mais ne renouvelle pas une session révoquée par Amazon.

Conseil : copier la ligne `cookie` depuis une **fenêtre de navigation privée**, puis fermer cette fenêtre **sans se déconnecter**. Ainsi le navigateur ne fait plus tourner la même session que Home Assistant.

Quand Amazon refuse la session, Home Assistant affiche une demande de reconnexion : recoller la ligne `cookie`. On peut aussi le faire à tout moment par « Reconfigurer ».

## Ce qui n'est pas fait
- Connexion par identifiant et mot de passe (les cookies restent à copier).
- Albums et artistes de la bibliothèque, podcasts, file d'attente.
- Entité lecteur multimédia propre à l'intégration (l'état de lecture passe par Alexa Media Player).

## Installation
1. Copier `custom_components/amazon_music` dans `/config/custom_components/`.
2. Redémarrer Home Assistant.
3. Paramètres → Appareils et services → Ajouter une intégration → « Amazon Music (non officiel) ».

## Récupérer les cookies
Depuis la version 0.4.0, un seul champ est demandé : la ligne `cookie` de la session.

1. Ouvrir `music.amazon.fr` dans une fenêtre de navigation privée et se connecter.
2. F12, onglet **Réseau**, recharger la page.
3. Cliquer sur la requête `config.json` (ou une requête `gql`).
4. Dans **En-têtes de requête**, copier toute la valeur de la ligne `cookie`.
5. La coller dans le champ de l'intégration.
6. Fermer la fenêtre privée sans cliquer sur « Déconnexion » (la déconnexion invaliderait la session).

Les jetons CSRF, l'appareil et la session sont lus automatiquement sur `config.json` et renouvelés par le composant.

## Points non vérifiés
- Liste exacte des cookies exigés par Amazon : non déterminée, d'où la ligne complète.
- Durée de vie de la session Amazon : inconnue. À l'expiration, recoller les cookies.
- Requêtes GraphQL écrites à la main (`const.py`) : vérifiées le 13/11/2026. Le schéma peut changer lors d'une mise à jour du site.

## Dépannage
- « Cookies refusés » : reconnectez-vous sur le site et recopiez les cookies.
- Erreur GraphQL : le schéma du site a probablement changé ; les requêtes sont dans `const.py`.
