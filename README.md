# Cabinet · Transmission d’ordonnances sur WhatsApp

Le cabinet associe un bilan PDF à l’expéditeur WhatsApp et vérifie l’autorisation du médecin avant de répondre dans la même conversation. **Le médecin choisit le PDF à transmettre.** Le service ne génère aucune prescription.

Cette démonstration utilise exclusivement des patients et des documents fictifs.

[![CI](https://github.com/iLahrach/Exercice-2-Cabinet/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/iLahrach/Exercice-2-Cabinet/actions/workflows/ci.yml) · [Guide technique](docs/technique.md) · [Infrastructure](infra/main.tf)

## Démarrage avec Docker

[Guide Docker dédié](docker/README.md) · [Fichier Compose](compose.yaml)

Image publique `ghcr.io/ilahrach/exercice-2-cabinet:latest`. Le guide couvre le téléchargement sans authentification, le démarrage hors ligne, les volumes persistants et la configuration WhatsApp.

Depuis la racine du dépôt, avec Docker Compose v2.24 ou plus récent, aucune connexion à GitHub n’est nécessaire.

```sh
docker compose pull
docker compose up -d --wait
```

Ouvrir [le simulateur local](http://127.0.0.1:18791/) et choisir **Simulation**. Aucun jeton Meta requis.

## Livrables

| Livrable | Où le consulter |
| --- | --- |
| Réception et contrôle des PDF | [Messages WhatsApp](cabinet_app/service.py) · [Identité, autorisation et doublons](cabinet_app/medical.py) |
| Cabinet et simulateur | [Tableau de bord](cabinet_app/dashboard.py) · [PDF fictifs](cabinet_app/fixtures) |
| Vérification du patient | [Filtre des notifications](cabinet_app/inbound.py) · [Code à usage unique](cabinet_app/pairing.py) |
| Tests métier | [Registre et simulation](cabinet_app/test_registry.py) · [Webhook](cabinet_app/test_webhook.py) |
| Configuration WhatsApp | [Modèle de configuration](cabinet_app/.env.example) · [Procédure de connexion](#connecter-whatsapp) |
| Architecture GCP | [Schéma](docs/architecture.svg) · [Guide technique](docs/technique.md) · [Services Python](cloud/) |
| Terraform | [Cloud Run et identités](infra/main.tf) · [Projet, région et image](infra/variables.tf) |
| GitHub Actions | [Intégration continue](.github/workflows/ci.yml) · [Déploiement manuel](.github/workflows/release.yml) |

## Validation

**Scénario de référence.** Avec P01 comme expéditeur, le bilan de P02 est refusé. Le bilan de P01 déclenche une seule remise de l’ordonnance autorisée, même si le bilan est présenté deux fois.

| Contrôle | Résultat | Périmètre |
| --- | --- | --- |
| Application | 16 tests réussis | En local, avec échanges WhatsApp simulés |
| [Intégration PostgreSQL](cloud/integration.py) | 7 tests réussis | Base temporaire, sans instance Cloud SQL |
| [Terraform](infra/tests/architecture.tftest.hcl) | 5 scénarios réussis | Format et configuration vérifiés, plans avec fournisseur Google simulé |
| [Docker](scripts/smoke.py) | 2 images construites et testées | Images locale et cloud, tests sans accès réseau |
| WhatsApp réel | Livraison confirmée par Meta et le destinataire | P01 a reçu uniquement son ordonnance. Le bilan de P02 et deux doublons ont été bloqués. |
| Déploiement GCP | Procédure proposée, non exécutée | Aucune ressource créée par la CI |

[Historique de la CI](https://github.com/iLahrach/Exercice-2-Cabinet/actions/workflows/ci.yml) · [Commandes de validation](docs/technique.md#recette-reproductible-sans-déploiement)

La CI démarre sur `push`, `pull_request`, lancement manuel ou appel depuis un autre workflow. Les tâches `application` et `terraform` s’exécutent en parallèle. La tâche `images` exige la réussite des deux.

## Vérifier le projet en local

Depuis la racine du dépôt avec **Python 3.13**, lancer les commandes suivantes. Les tests utilisent des données temporaires et fonctionnent sans compte Meta ni projet GCP.

```powershell
python -m venv .venv
.venv/Scripts/Activate.ps1
python -m pip install -r cabinet_app/requirements.txt
python -m unittest discover -s cabinet_app -t . -v
```

Sur Linux ou macOS, remplacer la ligne d’activation par `source .venv/bin/activate`.

Pour les contrôles d’ingénierie et l’index de contexte Python, consulter le [guide de la plateforme](docs/engineering-platform.md) et la [carte du dépôt](.agents/context/repository-map.md).

## Essayer le simulateur

Lancer `python -m cabinet_app.dashboard` puis ouvrir http://127.0.0.1:8791/ en mode **Simulation**. Le code local se trouve dans `cabinet_app/.private/acces.txt`. Garder cette interface sur la machine locale.

Sélectionner **P01** et utiliser les [PDF fictifs](cabinet_app/fixtures) dans cet ordre sur une simulation neuve. Cliquer sur **Tester la transmission** à chaque étape.

| Bilan déposé | Résultat attendu |
| --- | --- |
| `bilan-P02.pdf` | Le patient ne correspond pas. Aucun envoi. |
| `bilan-P01.pdf` | Le simulateur enregistre une transmission de `ordonnance-P01.pdf`. |
| Le même fichier une seconde fois | Le simulateur bloque le doublon. Le compteur reste à un. |

La simulation écrit dans `cabinet_app/.private/simulation.db` et ne contacte pas WhatsApp. Un renvoi volontaire nécessite une autorisation distincte.

## Connecter WhatsApp

**Les tests hors ligne et la simulation ne demandent aucun jeton.** Suivre cette section uniquement pour échanger des messages avec un téléphone via [WhatsApp Cloud API](https://developers.facebook.com/documentation/business-messaging/whatsapp/overview/).

### 1. Créer le fichier local

Depuis la racine du dépôt, copier [le modèle](cabinet_app/.env.example) une seule fois. Si le fichier existe, le modifier directement. Conserver son emplacement dans `cabinet_app/`.

```powershell
if (-not (Test-Path cabinet_app/.env)) { Copy-Item cabinet_app/.env.example cabinet_app/.env }
notepad cabinet_app/.env
```

Sous Linux ou macOS, utiliser `cp -n cabinet_app/.env.example cabinet_app/.env` puis ouvrir le fichier dans un éditeur. Garder une variable par ligne au format `NOM=valeur`, sans virgule ni barre oblique finale. Ne jamais publier le fichier, les jetons ou les captures contenant leurs valeurs.

### 2. Préparer le numéro de test Meta

1. Ouvrir [Meta for Developers → Mes applications](https://developers.facebook.com/apps/). Sélectionner une application ou en créer une avec le cas d’utilisation WhatsApp et l’associer au portefeuille professionnel de test.
2. Ouvrir **WhatsApp → API Setup** ou la page de test du cas d’utilisation WhatsApp. Dans **From**, sélectionner le numéro de test fourni par Meta.
3. Dans **To**, ajouter son propre numéro WhatsApp avec indicatif international et saisir le code reçu. Envoyer le message de test proposé par Meta. Sa réception confirme que le téléphone est joignable. Le webhook sera vérifié à l’étape 4.

### 3. Remplir `cabinet_app/.env`

| Variable du modèle | Où trouver la valeur |
| --- | --- |
| `WHATSAPP_TOKEN` | Dans **API Setup**, cliquer sur **Generate access token**, autoriser le compte de test et copier le jeton temporaire seul, sans le préfixe `Bearer`. À expiration, le renouveler ou suivre la procédure ci-dessous. |
| `WHATSAPP_PHONE_NUMBER_ID` | Copier **Phone number ID** sous le numéro d’envoi sélectionné dans **From**. C’est un identifiant numérique distinct du numéro affiché avec un indicatif et du numéro du destinataire. |
| `META_APP_SECRET` | Dans la même application, ouvrir **App settings → Basic → App secret → Show** et confirmer son identité si demandé. Ce secret sert à vérifier la signature des messages entrants. |
| `VERIFY_TOKEN` | Générer une valeur aléatoire avec la commande ci-dessous. La reporter à l’identique dans Meta lors de la vérification du webhook. Ne jamais réutiliser le secret de l’application. |
| `GRAPH_VERSION` | Reprendre la version indiquée dans l’URL de l’exemple Meta après `graph.facebook.com/`. Conserver le préfixe `v`, par exemple `v25.0`. |
| `WHATSAPP_BUSINESS_ACCOUNT_ID` | Copier **WhatsApp Business Account ID** (WABA ID) dans la même page de configuration WhatsApp. Le tableau de bord l’utilise pour lister les lignes disponibles. Ce compte contient la ligne identifiée par `WHATSAPP_PHONE_NUMBER_ID`. |

Générer uniquement la valeur de `VERIFY_TOKEN` dans un terminal privé, puis la copier après le signe `=` et enregistrer le fichier.

```shell
python -c "import secrets; print(secrets.token_hex(32))"
```

<details>
<summary>Pour des tests répétés, obtenir un jeton d’utilisateur système</summary>

1. Dans [Meta Business Settings](https://business.facebook.com/settings/), sélectionner le portefeuille qui détient le compte WhatsApp. Avec les droits d’administration, ouvrir **Users → System users** et créer ou sélectionner un utilisateur système.
2. Dans **Assign assets**, attribuer l’application et le compte WhatsApp correspondant au WABA ID de la page de test. Vérifier les deux affectations, y compris l’accès à la ligne choisie.
3. Cliquer sur **Generate token**, sélectionner la même application et choisir une durée disponible. Accorder `whatsapp_business_messaging` pour les messages et les médias et `whatsapp_business_management` pour consulter les lignes du compte.
4. Enregistrer le nouveau jeton dans `WHATSAPP_TOKEN` et redémarrer les processus. Même un jeton sans échéance peut être révoqué. En cas de fuite, révoquer le jeton exposé et le remplacer.

</details>

### 4. Relier le webhook

Lancer `python -m cabinet_app.dashboard` puis `python -m cabinet_app` dans un deuxième terminal avec le même environnement activé. Garder le tableau de bord sur http://127.0.0.1:8791/ en local.

Dans le tableau de bord, quitter la simulation. Le registre réel démarre vide. Vérifier la ligne du cabinet, associer P01 au numéro WhatsApp vérifié de la personne qui teste et autoriser son ordonnance fictive. La ligne déjà enregistrée dans `cabinet_app/dispatch.db` prime sur la valeur initiale du fichier. Migrer patients, versions, autorisations et événements avant toute reprise de ligne.

Dans un autre terminal, créer un tunnel HTTPS vers le port du webhook. Avec [ngrok](https://dashboard.ngrok.com/get-started/setup), installer l’agent et suivre la commande d’authentification du tableau de bord une seule fois. Le jeton ngrok reste dans la configuration de l’agent.

```shell
ngrok http 8789
```

1. Dans **WhatsApp → Configuration → Webhooks**, saisir l’adresse HTTPS publique affichée par le tunnel suivie de `/webhook`, par exemple `https://votre-domaine.ngrok-free.dev/webhook`. Elle doit atteindre `http://127.0.0.1:8789/webhook`.
2. Dans **Verify token**, coller la valeur de `VERIFY_TOKEN`, cliquer sur **Verify and save** puis s’abonner au champ **messages** du compte WhatsApp.
3. Garder l’application et le tunnel ouverts. Si l’adresse publique change, mettre à jour l’URL dans Meta. Sur une ligne partagée entre les exercices, changer la destination du tunnel pour tester un seul webhook à la fois. Modifier un callback existant redirige son trafic.

### 5. Vérifier la connexion

Si Meta masque le numéro et fournit seulement un identifiant utilisateur, le cabinet local refuse les documents tant que le lien avec le téléphone inscrit reste inconnu. Après vérification du numéro et de l’autorisation, un opérateur peut envoyer un code au patient fictif avec `python -m cabinet_app.pairing P01 --send`. Cette commande envoie un **vrai message WhatsApp**. Le patient doit répondre dans le même fil avec le code seul sous dix minutes, puis envoyer le bilan. Voir [les limites de cette vérification](docs/technique.md#contrôle-des-notifications-whatsapp).


Depuis le téléphone vérifié de P01, envoyer [bilan-P01.pdf](cabinet_app/fixtures/bilan-P01.pdf) **comme document** au numéro de test Meta. Sur un dossier neuf et autorisé, vérifier la réception de l’ordonnance fictive P01 et l’historique du tableau de bord. Un second envoi du même bilan ne doit pas provoquer un second envoi automatique.

| Symptôme | Vérification |
| --- | --- |
| Meta refuse la vérification | Vérifier le port, le suffixe `/webhook` et la valeur de `VERIFY_TOKEN`. Ouvrir l’URL sans les paramètres de vérification de Meta donne normalement un HTTP 403. |
| Vérification réussie, aucun événement | Vérifier l’abonnement à `messages`, le compte associé à l’application et le numéro de test utilisé. |
| Signature refusée sur un POST | Reprendre le secret de la bonne application dans `META_APP_SECRET`. |
| Webhook reçu sans dossier créé | Vérifier le compte, la ligne et la présence du numéro expéditeur. Un identifiant Meta seul ne suffit pas à identifier un patient. Voir le [contrôle des événements](cabinet_app/inbound.py). |
| Réception sans réponse | Vérifier l’expiration du jeton, ses permissions, le Phone Number ID et le destinataire de test autorisé. |

Après chaque modification du fichier, redémarrer les processus Python concernés. Les variables déjà définies dans le terminal sont prioritaires sur le fichier `.env`.

## Architecture cible sur Google Cloud

![Architecture de cabinet](docs/architecture.svg)

La [mise en production](.github/workflows/release.yml) se lance manuellement depuis `main` avec le SHA complet du commit. Consulter le [guide technique](docs/technique.md) pour les prérequis et les commandes de validation.

Le [guide Docker](docker/README.md) décrit les ports et la persistance des données.
