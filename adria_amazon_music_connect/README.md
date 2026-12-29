# ADRIA Amazon Music Connect — préflight sécurité

**Candidat diagnostic, PAS un connecteur Amazon fonctionnel.** Aucun compte,
cookie ou trafic Amazon. Ne pas installer sur HA tant que la CI protégée échoue.

Cette étape valide le prérequis indispensable : Chromium non-root, sandbox
Chromium explicitement activé et vérifié via chrome://sandbox, session de
test fictive conservée après redémarrage, sans privilège Docker, sans accès
à HA, Guardian, Frigate ou à leurs volumes. Le test CI utilise le réseau Docker
désactivé, 768 Mio, 0,5 cœur et 128 PID. L'interface diagnostic passe par
Ingress exclusivement, réservée au réseau de l'Ingress, sans port publié.
L'app est en démarrage manuel et ne démarre le navigateur que pendant le test
si le serveur dispose d'au moins 2 Gio de mémoire disponible, 4 Gio de disque
et une charge moyenne inférieure ou égale à 65 % du nombre de cœurs. Ces
seuils sont des garde-fous, pas une limite cgroup garantie par Supervisor.

**Si la CI échoue : ne pas désactiver le sandbox, AppArmor, le mode protégé
ou Guardian ; ne pas ajouter SYS_ADMIN.**

La CI épingle la version de Playwright et utilise ses binaires Chromium et
Firefox sur Ubuntu 24.04. Elle vérifie la session en naviguant depuis la page
du navigateur après chacun des deux démarrages du profil fictif. Le mode
`--diagnostics` consigne uniquement l’étape, des codes d’erreur prédéfinis et
les compteurs de ressources disponibles. Docker indique aussi si le noyau a
tué le conteneur faute de mémoire. Les journaux n’incluent aucune commande de
lancement, aucun chemin de profil et aucune donnée de session.
Firefox voit un seul cœur en CI pour limiter le nombre de threads qu’il crée.
Son quota reste de 0,5 cœur et son plafond reste de 128 tâches.
Les processus de contenu démarrent à la demande. Le test exige toujours le
niveau de sandbox par défaut et seccomp-BPF.

Étape suivante seulement après réussite : interface de connexion interactive
admin et authentification additionnelle, navigateur à la demande dans
un profil privé, transport HTTPS appairé avec six opérations de lecture,
arrêt automatique et contrôle de ressources. Tester l'API sur données
fictives, puis sur le vrai compte par une connexion humaine, et mesurer
Frigate avant/après. Aucune migration de l'intégration existante à ce stade.

## Piste Firefox

Le premier test Chromium a confirmé un blocage du sandbox au niveau du moteur
de conteneur après correction des dépendances. Une variante de test Firefox
est ajoutée à la CI, toujours sans privilège ni réseau externe. Elle exige le
sandbox de contenu par défaut (niveau effectif au moins égal au niveau
configuré, lui-même au moins 5) et seccomp-BPF. Aucun réglage de sécurité Firefox
n'est désactivé. Un résultat positif serait seulement une piste, nécessitant
une validation spécifique des protections du navigateur, de l'interface et
du compte sur le HA réel avant production.
