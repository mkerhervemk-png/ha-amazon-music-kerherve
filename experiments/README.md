# ADRIA Amazon Music — connexion navigateur (0.8.0rc1, prototype)

## Ce que ce candidat change

Un navigateur Chromium **local et dédié**, lancé sur MINI ADRIA, possède sa
propre session Amazon. L'utilisateur se connecte uniquement sur la vraie page
Amazon, y traite lui-même la MFA ou toute demande de vérification, puis le
profil est conservé sur ce même ordinateur. Le navigateur gère les cookies :
ni extraction, ni export, ni copier-coller vers Home Assistant. Il ne faut
jamais enregistrer le mot de passe dans ADRIA ni automatiser la connexion.

Le compagnon expose seulement six opérations de métadonnées/consultation,
et un état d'authentification, par HTTPS authentifié. L'intégration Home
Assistant vérifie l'empreinte SHA-256 du certificat et l'identité du compte.
Le compagnon ne fournit pas de flux audio, passage de requêtes arbitraires,
interface de contrôle du navigateur, cookies, mots de passe ou jetons Amazon.
Les opérations d'écriture du mode navigateur sont **bloquées** à dessein.
Les 12 services et les sept entités du mode historique restent conservés ;
le service Alexa utilise son chemin existant et n'est pas testé par ce prototype.

Il s'agit toujours d'une intégration non officielle : la compatibilité effective
avec Amazon, la durée de session et la consommation de MINI ADRIA sont à mesurer.
Une reconnexion occasionnelle sur la page Amazon peut rester nécessaire.
Aucune opération automatique ne doit contourner une MFA, une révocation ou une
protection Amazon. OAuth officiel reste la cible quand les scopes sont autorisés.

## Démarrage simplifié (non encore installé)

Sur MINI ADRIA, récupérer le clone de la branche expérimentale et inspecter
le script avant de l'exécuter. Python 3.10+ et l'accès réseau aux dépendances
sont nécessaires. Linux est la plateforme CI ; Windows est prévu par le script
mais n'a pas encore été testé sur une machine réelle.

```bash
git clone --branch experiment/browser-signin-v0.8.0rc1 https://github.com/mkerhervemk-png/ha-amazon-music-kerherve.git
cd ha-amazon-music-kerherve
python3 experiments/launch_companion.py --dry-run
python3 experiments/launch_companion.py
```

Sous Windows, remplacer `python3` par `python`. Le script crée l'environnement
privé hors Git, installe les dépendances manquantes et Chromium si nécessaire,
génère le certificat et le jeton une seule fois, puis ouvre Amazon Music.
Il ne s'exécute pas en root, ne touche ni au pare-feu, ni à HA, ni à Guardian
et ne configure pas de démarrage automatique. Le mode par défaut écoute
sur le poste uniquement ; pour un test HA, ajouter `--host IP_LOCALE_DE_MINI_ADRIA`
avec l'adresse réelle, et vérifier la protection du réseau local. Pour préparer
sans ouvrir Chromium, ajouter `--prepare-only` ; pour un redémarrage après
connexion, reprendre exactement la même commande et le même profil
(`--headless` est optionnel après authentification). Une erreur de certificat,
de permissions ou de profil nécessite une vérification manuelle et ne provoque
jamais le remplacement automatique de l'appairage.

Le certificat et le jeton restent identiques aux relances. Ne jamais transmettre
le contenu du jeton dans un chat. Il est à saisir directement dans HA une seule
fois avec l'adresse et l'empreinte affichées. L'utilisateur se connecte lui-même
à Amazon et traite les éventuelles demandes de sécurité. Ce n'est pas encore
une preuve de session Amazon durable : seul le test réel pourra la fournir.

## Préparation manuelle avancée sur Linux

- Ne pas utiliser le profil Chrome personnel ; créer un profil dédié.
- Exécuter le compagnon en utilisateur non-root, avec le sandbox Chromium actif.
- Laisser le serveur sur loopback pour les premiers essais. Pour le rendre
  accessible à Home Assistant via le réseau domestique, utiliser une **IP locale
  précise** de MINI ADRIA et limiter le pare-feu à l'IP de HA. Ne jamais ouvrir
  le port sur Internet ni créer de redirection Livebox/Freebox.
- Le certificat, sa clé privée, le jeton et le profil doivent rester hors Git,
  hors de tout dossier partagé, en accès limité au compte de service.
- Avant une installation sur HA : sauvegarde ciblée de la configuration,
  possibilité de restaurer le composant précédent, Guardian inchangé.
  Ne pas remplacer le mode de production tant que les tests réels restent incomplets.

Dans un clone de la branche expérimentale, depuis un terminal du poste de test :

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install 'aiohttp>=3.9,<4' 'playwright>=1.50,<2'
python -m playwright install chromium

umask 077
PAIR="$HOME/.local/share/adria-amazon"
mkdir -p "$PAIR"
chmod 700 "$PAIR"
# À faire une seule fois : ne pas écraser un appairage existant.
test -e "$PAIR/pairing.token" || openssl rand -hex 32 > "$PAIR/pairing.token"
chmod 600 "$PAIR/pairing.token"
# Générer uniquement si le certificat et sa clé n'existent pas déjà.
if [ ! -e "$PAIR/bridge.crt" ] && [ ! -e "$PAIR/bridge.key" ]; then
  openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 365 \
    -keyout "$PAIR/bridge.key" -out "$PAIR/bridge.crt" \
    -subj "/CN=adria-amazon-local"
fi
chmod 600 "$PAIR/bridge.key"
openssl x509 -in "$PAIR/bridge.crt" -noout -fingerprint -sha256
```

Démarrer sur le bureau local (éventuels prérequis Chromium à installer selon
l'OS, avec accord de l'utilisateur) :

```bash
python experiments/browser_companion.py \
  --profile "$PAIR/profile" --token-file "$PAIR/pairing.token" \
  --tls-cert "$PAIR/bridge.crt" --tls-key "$PAIR/bridge.key"
```

La fenêtre ouvre Amazon Music. Se connecter manuellement, sans transmettre les
secrets à ChatGPT. Ne pas se déconnecter ; une fois authentifié, il est possible
de naviguer vers un onglet vide dans ce navigateur pour éviter des accès
concurrents pendant le test. Ne pas fermer tout Chromium pendant que le
compagnon est actif. Les redémarrages peuvent utiliser `--headless` si la
session est correcte ; en cas de réauthentification, relancer en mode visible.
Si le navigateur refuse l'accès ou le compte, ne pas insister automatiquement.

## Appairage HA (après test local et validation du déploiement)

Le port d'écoute est 8643. Pour un HA sur un autre ordinateur, ajouter
`--host IP_LOCALE_DE_MINI_ADRIA` (remplacer le nom indicatif avec l'adresse
réelle) au lancement et protéger le port par pare-feu. Dans l'intégration
existante, choisir **Reconfigurer > browser**, donner l'origine
`https://IP_LOCALE_DE_MINI_ADRIA:8643`, le jeton d'appairage local et
l'empreinte TLS SHA-256 (hexadécimal, sans séparateurs deux-points).
Saisir les données directement dans Home Assistant. Ce jeton n'est pas un
mot de passe Amazon. Aucun compte n'est créé automatiquement ; le compte
doit correspondre à celui déjà configuré.

Les trois champs laissés vides lors d'une réauthentification du même mode
réutilisent l'appairage enregistré ; il suffit de se reconnecter normalement
dans la fenêtre Amazon sur MINI ADRIA. Si le TLS change, saisir les trois
champs pour appairer la nouvelle configuration.

## Vérification et critères de promotion

1. Tests unitaires offline et compilation.
2. Smoke test sur un vrai navigateur, uniquement contre un serveur local fictif
   : `python experiments/test_profile_persistence.py`. Aucun vrai cookie
   Amazon ni compte n'est employé.
3. Session réelle : ouverture de la page, connexion interactive, statut puis six
   opérations de consultation, aucune lecture audio automatique et aucune écriture.
4. Redémarrage du compagnon puis de l'intégration (après autorisation),
   sans recopier de cookie. Surveiller la session pendant sept jours ; mesurer
   CPU/RAM du poste de test et confirmer les entités, Guardian et les logs.
5. Les écritures ne pourront être activées qu'après une conception et une
   validation spécifiques du contrôle Guardian et des tests sur compte/playlist
   de test. Aucune modification du mode historique n'est requise pour le prototype.
6. Si un test échoue, revenir au composant précédent sans supprimer l'entrée
   d'intégration ni modifier les playlists. Le profil de test peut être isolé
   ou supprimé par son propriétaire après confirmation.

## OAuth officiel (0.9.0, préalable externe)

La Web API Amazon Music V2 est en bêta fermée. Il faut un profil développeur
Amazon Music explicitement habilité et des scopes Music. Créer un profil Login
with Amazon général ne donne pas cet accès. Ne pas emprunter des identifiants
de l'application officielle, ni automatiser le mot de passe, ni récupérer des
jetons d'autres applications.

- [Authentification Amazon Music](https://developer.amazon.com/docs/music/API_web_LWA.html)
- [Web API V2](https://developer.amazon.com/docs/music/API_web_overview_v2.html)
- [Renouvellement OAuth Login with Amazon](https://developer.amazon.com/docs/login-with-amazon/refresh-token.html)

Après autorisation, implémenter Authorization Code Grant et renouvellement
sécurisé, scopes minimum (consultation d'abord), révocation, association au
même compte et mapping documenté des 12 services. Aucune version 0.9/1.0 n'est
déclarée validée avant l'accès officiel et les essais d'endurance réels.
