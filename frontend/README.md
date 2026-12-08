# frontend : le site Léviathan

Application React (Vite), sans bibliothèque d'interface : composants et styles écrits dans le projet. En local : http://localhost:8088. Les appels `/api/…` sont redirigés vers l'API (port 8001) par `vite.config.js`.

En Docker, c'est `nginx.conf` qui redirige `/api/…` vers le conteneur `api`. Le nom est résolu à chaque appel via le DNS interne de Docker (`resolver 127.0.0.11`) : sans cela, nginx garderait l'adresse apprise au démarrage et le site renverrait 502 dès que le conteneur API est recréé.

## Les pages

| Page | Composant | Ce qu'on y fait |
|---|---|---|
| Lots | `LotsView.jsx` | Budget d'annotation, statut de chaque lot dans la pipeline, bouton **Prédire** (CSV du champion), matrice de similarité entre lots |
| Images | `ImagesView.jsx` | Galerie de toutes les images en base, filtrable (lot, annotée ou non, split, nouveauté) ; la fiche d'une image montre les **cartes d'attention** des 5 CNN |
| Modèles | `ModelsView.jsx` | Une carte par CNN ; sous-page avec le schéma des couches et les scores de chaque version ; lancement d'un entraînement |
| Performances | `CompareView.jsx` | Graphiques comparant les CNN : classement, score et temps d'entraînement, progression avec les annotations, score par attribut |
| Drift & alertes | `DriftView.jsx` | Statut de drift de chaque lot (stable, à surveiller, drift), historique, alertes à traiter |
| Journal API | `LogsView.jsx` | Tout ce qui se passe côté API : requêtes, erreurs, latences et logs applicatifs (OpenTelemetry), avec suivi en direct |
| README | `ReadmeView.jsx` | Tous les README du projet, dont celui-ci |

En bas de la sidebar, la zone **Nouveau lot** (`LotDrop.jsx`) accepte un zip.

**Notifications** : toutes les 30 s, le site vérifie s'il y a un nouveau modèle, un nouveau champion, ou si la pipeline est bloquée ou anormalement lente. Chaque événement donne un message dans la page, un son (clair pour un modèle, grave pour une alerte) et, si autorisée, une notification système. La **cloche** de l'en-tête ouvre l'historique (50 dernières, gardées dans le navigateur) et les réglages du son et des notifications système.

**Santé de la pipeline** : l'indicateur de l'en-tête (Pipeline active / lente / bloquée) détaille au survol le dernier passage du watcher et l'entraînement en cours.

## Organisation du code

```
src/
├── main.jsx              point d'entrée React
├── App.jsx               structure de la page, navigation par #lien, compteurs de la sidebar
├── styles.css            tous les styles : couleurs (variables CSS), mise en page, animations
├── services/api.js       un appel par route de l'API
├── utils/format.js       formats d'affichage (pourcentages, dates, noms des CNN, couleurs des scores)
└── components/           une page ou un élément réutilisable par fichier (voir components/README.md)
```

## Principes

- **Navigation par l'adresse** : `#lots`, `#models`, `#models/cnn4_inception`, `#readme`. Un lien peut donc être partagé, et le bouton Retour fonctionne.
- **Données toujours fraîches** : la page Lots se recharge toutes les 15 s, les compteurs de la sidebar et le champion toutes les 30 s, un entraînement en cours toutes les 5 s.
- **Couleurs** : un seul bleu océan (`--accent`) pour l'action et les données, le rouge réservé aux alertes. Les variables sont en tête de `styles.css`.
- **Animations** courtes et cohérentes ; toutes coupées si l'utilisateur a activé « réduire les animations ».

## Commandes

```
npm install
API_TARGET=http://localhost:8001 npm run dev   # développement (port 5173 ; run_local.sh le lance sur 8088)
npm run build      # version de production dans dist/ (servie par nginx en Docker)
```
