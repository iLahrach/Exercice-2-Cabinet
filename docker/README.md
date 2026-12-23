# Cabinet · Démarrage avec Docker

[Retour au projet](../README.md) · [Configuration Compose](../compose.yaml) · [Image sur GitHub](https://github.com/iLahrach/Exercice-2-Cabinet/pkgs/container/exercice-2-cabinet)

Docker Desktop en mode Linux ou Docker Engine avec Compose v2.24 ou plus récent suffit. L’image cible Linux AMD64. Sur ARM, prévoir une émulation AMD64. Les commandes partent de la racine du dépôt, dans le dossier contenant `compose.yaml`. Aucun projet GCP ni environnement Python local requis.

## 1. Démarrer sans authentification

L’image est publique. Docker peut la télécharger sans compte GitHub ni jeton personnel. Pour lancer la démonstration avec Compose, cloner le dépôt ou extraire [l’archive publique](https://github.com/iLahrach/Exercice-2-Cabinet/archive/refs/heads/main.zip). Si le projet est déjà ouvert à la racine, passer directement aux commandes Compose.

```sh
git clone https://github.com/iLahrach/Exercice-2-Cabinet.git
cd Exercice-2-Cabinet
```

```sh
docker compose pull
docker compose up -d --wait
docker compose ps
```

### Télécharger uniquement l’image

Cette commande fonctionne depuis n’importe quel dossier, sans les sources. Elle télécharge l’image sans lancer les services.

```sh
docker pull ghcr.io/ilahrach/exercice-2-cabinet:latest
```

La commande suivante récupère la première version publique testée. Cette empreinte identifie la version vérifiée même si `latest` change.

```sh
docker pull ghcr.io/ilahrach/exercice-2-cabinet@sha256:b76b91d497bb54bccf42431d348d43e37a15762eba2834bae65755386dadd4fc
```

Pour sélectionner une version dans Compose, définir `DEMO_TAG` sur `sha-` suivi du SHA complet du commit publié avant de lancer les commandes. Par défaut, Compose utilise `latest`.

## 2. Vérifier le démarrage

Une seule image sert à deux processus. Le webhook écoute sur `http://127.0.0.1:18879/webhook`. Le tableau de bord est accessible sur [http://127.0.0.1:18791/](http://127.0.0.1:18791/). Les deux partagent `/data/dispatch.db`. La simulation utilise une base distincte dans `/data/.private/`.

Ouvrir **Simulation**, choisir P01 et déposer [le bilan de P02](../cabinet_app/fixtures/bilan-P02.pdf). Vérifier le refus. Déposer ensuite [le bilan de P01](../cabinet_app/fixtures/bilan-P01.pdf) deux fois. Une seule transmission simulée doit apparaître sur une base neuve. Ces tests ne contactent pas WhatsApp.

Le mode **WhatsApp** nécessite le code local. Le consulter uniquement dans un terminal privé.

```sh
docker compose exec dashboard cat /data/.private/acces.txt
```

Garder le tableau de bord sur la boucle locale. Utiliser exclusivement des documents fictifs. Le registre WhatsApp démarre vide. Ajouter P01, vérifier son téléphone et autoriser son ordonnance. Si Meta masque le numéro, la commande suivante envoie un **vrai code à usage unique** au patient enregistré. Ne la lancer qu’avec son accord.

```sh
docker compose exec dashboard python -m cabinet_app.pairing P01 --send
```

Une requête GET sur le webhook sans jeton renvoie **403**. Le contrôle de santé attend cette réponse. Pour tester la signature et l’isolation dans un conteneur jetable sans réseau, utiliser PowerShell depuis la racine du dépôt.

```powershell
Get-Content -Raw scripts/smoke.py | docker run --rm -i --network none ghcr.io/ilahrach/exercice-2-cabinet:latest python - local
```

Sous Bash, utiliser `docker run --rm -i --network none ghcr.io/ilahrach/exercice-2-cabinet:latest python - local < scripts/smoke.py`. Le résultat attendu est `Smoke OK local`.

## 3. Connecter WhatsApp si nécessaire

Suivre [la procédure Meta du README](../README.md#connecter-whatsapp) pour remplir `cabinet_app/.env` à partir du [modèle](../cabinet_app/.env.example). Le fichier est facultatif pour le démarrage hors ligne. Compose injecte ses variables à la création du conteneur. Après modification, recréer les services.

```sh
docker compose up -d --force-recreate --wait
docker compose logs --tail 50
```

Pour une démonstration indépendante, utiliser `ngrok http 18879` puis ajouter `/webhook` à l’URL HTTPS dans Meta. Ne pas modifier une démonstration en cours. Un changement d’URL redirige les messages. Le routeur local de développement et ses bases ne sont pas fournis dans l’image. Garder un seul consommateur actif par ligne.
Ne jamais ouvrir de tunnel vers le port 18791.

## 4. Arrêter ou mettre à jour

`docker compose down` conserve le volume nommé et ses données. Éviter l’option `-v` qui effacerait ce volume. Une nouvelle installation ne reprend pas les bases du mode Python. Pour mettre à jour, relancer `docker compose pull` puis `docker compose up -d --wait`.

## Construire depuis les sources sans accès GHCR

Avec le dépôt ou l’archive, construire localement avant de démarrer. Le premier build télécharge les dépendances. Adapter le terminal pour définir `DEMO_TAG=local` si nécessaire.

```powershell
$env:DEMO_TAG = "local"
docker build --platform linux/amd64 -f cabinet_app/Dockerfile -t ghcr.io/ilahrach/exercice-2-cabinet:local .
docker compose up -d --pull never --wait
```

## Vérifier l’accès public

Dans GitHub Actions, le workflow manuel [Check GHCR access](../.github/workflows/check-package.yml) vérifie la visibilité du paquet puis lance un téléchargement avec une configuration Docker vierge. Il ne publie aucune image et ne déploie rien sur GCP.

## Publier une nouvelle version

Depuis **Actions → Publish public Docker image → Run workflow**, sélectionner `main`. Le [workflow de publication](../.github/workflows/docker.yml) exige un dépôt public et un paquet GHCR existant et public. Il s’arrête si la visibilité ne peut pas être vérifiée.

Après réussite de la CI, le workflow publie l’image locale testée sous le tag `sha-<SHA complet>`. Il vérifie le téléchargement anonyme et compare l’image obtenue à celle de la CI. Si le commit est toujours en tête de `main`, il met aussi à jour `latest` et répète le contrôle. L’empreinte de l’image figure dans le résumé de l’exécution.

Un simple push ne publie aucune image. La publication Docker ne déclenche aucun déploiement GCP.
