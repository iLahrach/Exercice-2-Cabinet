# Cabinet · architecture et exploitation

[Retour au README](../README.md) · [Schéma vectoriel](architecture.svg) · [Infrastructure](../infra/main.tf) · [Tests Terraform](../infra/tests/architecture.tftest.hcl)

![Architecture Cabinet](architecture.svg)

## Deux modes indépendants

Le webhook local sur 8789 et le cabinet sur 8791 utilisent cabinet_app/dispatch.db. La simulation écrit uniquement dans cabinet_app/.private/simulation.db. La démonstration locale traite les événements de façon synchrone. Son Dockerfile sert à vérifier le webhook. Sans volume, les données du conteneur sont éphémères.

La variante Google Cloud possède sa propre image, sa base PostgreSQL 16, sa file et ses identités. Elle utilise une seule ligne WhatsApp. Les flèches décrivent le fonctionnement prévu après provisionnement. Aucun des tests de recette n’a transféré de données locales vers GCP.

### Cycle de remise

1. Le worker vérifie la ligne, l’expéditeur enregistré et le type PDF avant téléchargement. Un identifiant patient incompatible bloque la remise. Un document ambigu passe en revue manuelle.
2. Le registre vérifie la version active et son autorisation. Un changement de numéro ou une nouvelle ordonnance révoque l’autorisation. Le worker contrôle la destination et les droits à nouveau lors d’une reprise.
3. Le cabinet dépose l’ordonnance par empreinte dans un bucket privé versionné. Le worker vérifie l’empreinte des octets lus avant transmission. La base garde aussi une copie du PDF. Un échec SQL après dépôt peut laisser un objet orphelin à réconcilier.
4. Les statuts Meta sont associés au message, à la ligne et au destinataire. Une remise incertaine exige une vérification auprès du destinataire et une confirmation explicite avant un éventuel renvoi.

**Recette.** Depuis P01, déposer le bilan de P02 puis celui de P01. Vérifier le refus du premier, la remise du bon PDF et le blocage du doublon. En mode cloud, vérifier aussi la révocation après mise en file et avant exécution. Le simulateur, le code local et le changement de ligne depuis l’interface sont réservés au mode local.

**Limites.** Un seul cabinet fictif. Les tests ne démontrent ni l’identité médicale ni la conformité réglementaire. Avant toute donnée réelle, valider le canal, l’authentification forte, l’isolation du lecteur PDF, la traçabilité des acteurs, le chiffrement, la rétention et la purge des copies et sauvegardes.

## Contrôle des notifications WhatsApp

Après vérification de la signature, [le filtre entrant](../cabinet_app/inbound.py) contrôle le compte si `WHATSAPP_BUSINESS_ACCOUNT_ID` est défini. Le service vérifie ensuite la ligne active. Un HTTP 200 indique que le serveur a traité la notification, y compris lorsqu’il l’a écartée. Seul l’historique des envois permet de vérifier la remise.

Le registre associe les patients à leur téléphone. Une notification contenant uniquement `from_user_id` et `contacts.user_id` ne prouve pas le numéro. Le service ignore alors le document avant téléchargement. Il ne déduit jamais le destinataire du nom du PDF, de son contenu ou du seul patient inscrit. En local, [la vérification du téléphone](../cabinet_app/pairing.py) utilise un code aléatoire à usage unique envoyé au numéro inscrit. Le code expire après dix minutes. Seules les empreintes du code et de l’identifiant sont enregistrées pour cette association. Les champs `from_user_id` et `contacts.user_id` doivent concorder. Le lien dure une heure et dépend du compte, de la ligne, du téléphone et de l’autorisation en cours. Un changement de numéro ou la révocation de l’autorisation invalide le lien. Le destinataire reste le numéro inscrit. La variante cloud refuse toujours les documents sans numéro expéditeur.

## Chaîne de traitement cloud

| Composant | Fonction et périmètre |
|---|---|
| [Webhook](../cloud/api.py) | Le relais HTTPS externe doit conserver le corps signé et les en-têtes Meta. Le GET vérifie le challenge. Le POST vérifie la signature HMAC et la ligne, puis acquitte après l’enregistrement durable. |
| [PostgreSQL](../cloud/dispatch.sql) | Une contrainte unique protège chaque événement. La table outbox conserve la référence de conversation et le travail en attente. Les rôles SQL sont séparés dans [grants.sql](../cloud/grants.sql). |
| [Publication](../cloud/pipeline.py) | Chaque minute, Cloud Scheduler appelle le service privé par OIDC. Le service sélectionne jusqu’à douze tâches, en tête de conversation, avec verrouillage des lignes. Le délai peut dépasser une minute. |
| [Cloud Tasks](../cloud/transport.py) | La tâche contient uniquement un UUID. Le nom inclut la tentative de publication. Une réponse 409 à une publication répétée est tolérée. Le compte appelant est limité à l’invocation du worker. |
| Worker dispatch | Le verrou de session protège le traitement des événements concurrents. Le corps est effacé à la fin. Un envoi déjà engagé n’est jamais répété automatiquement après une perte de réponse. |

Le portail cloud ajoute un service privé. Son rôle IAM de création d’objets lui permet de déposer les ordonnances. Le worker a le rôle de lecture. Le webhook et le service de publication ne reçoivent aucun rôle sur les objets.

## Recette reproductible sans déploiement

Exécuter depuis la racine de cette application. Utiliser un environnement virtuel Python 3.13, Terraform 1.13.5 et les exécutables PostgreSQL 16. Le test PostgreSQL initialise un cluster temporaire sur la boucle locale avec un mot de passe aléatoire. Lancer le script avec un compte non privilégié.

```bash
python -m pip install -r cabinet_app/requirements.txt -r cloud/requirements.txt
python -m unittest discover -s cabinet_app -t . -v
python scripts/check_postgres.py "$(pg_config --bindir)"
terraform -chdir=infra fmt -check -recursive
terraform -chdir=infra init -backend=false -lockfile=readonly -input=false
terraform -chdir=infra validate
terraform -chdir=infra test
docker build -f cabinet_app/Dockerfile -t cabinet-local:check .
docker run --rm -i --network none cabinet-local:check python - local < scripts/smoke.py
docker build -f cloud/Dockerfile -t cabinet-cloud:check .
docker run --rm -i --network none cabinet-cloud:check python - cloud < scripts/smoke.py
```

Sur Windows, fournir le chemin du dossier bin de PostgreSQL au script si pg_config est absent. Remplacer la redirection Bash par `Get-Content -Raw scripts/smoke.py | docker run --rm -i --network none cabinet-local:check python - local` et adapter le nom et le dernier argument pour cloud. Les installations et constructions peuvent télécharger des dépendances. L’initialisation Terraform peut utiliser un miroir local avec `-plugin-dir`.

**Validation automatisée.** Les 16 scénarios locaux et les 7 scénarios cloud couvrent notamment les notifications incomplètes, les erreurs de ligne, la révocation et la vérification après renouvellement. Les cinq scénarios Terraform simulent le fournisseur Google. Les tests Docker vérifient les images locale et cloud sans réseau à l’exécution. Consulter le [guide des contrôles qualité](engineering-platform.md#local-validation) et [les résultats par révision](https://github.com/iLahrach/Exercice-2-Cabinet/actions/workflows/ci.yml).

### Conseil IA pour les bilans à examiner

`AI_ENABLED=1` affiche une action de conseil dans la liste **Bilans à examiner** sur les tableaux de bord autonome et cloud. Le conseil est demandé pour un seul bilan et reste affiché dans la session tant que son état reste identique. Le fournisseur ne reçoit qu’un motif de revue prédéfini. Le texte du PDF, les identifiants et les coordonnées restent dans Cabinet.

La réception du bilan, l’autorisation et la transmission suivent les règles déterministes existantes. La demande d’un conseil n’écrit aucune décision dans le dossier et ne met aucun message en file. Le traitement de réception n’appelle aucun fournisseur. Si le conseil est indisponible, la revue manuelle reste accessible. L’ancien réglage `AI_AUTONOMOUS` est encore accepté dans les configurations existantes et n’active plus de décision automatique.

### Recette WhatsApp réelle sur la version autonome

Le test a utilisé des documents fictifs. Meta a transmis un identifiant utilisateur sans numéro de téléphone. Le patient a répondu au code reçu sur le numéro inscrit. Le cabinet a ensuite traité quatre documents dans la même conversation.

| Document reçu | Décision constatée | Ordonnances envoyées |
| --- | --- | --- |
| Premier bilan de P01 | Autorisation active et dossier concordant | 1 |
| Bilan de P02 envoyé par P01 | Bilan non conforme | 0 |
| Deux nouvelles copies du bilan de P01 | Deux doublons bloqués | 0 |

Meta a indiqué `delivered`. Le destinataire a confirmé avoir reçu une seule copie du bon PDF. Cette recette a précédé le durcissement du contrôle après téléchargement et le test de renouvellement du lien. Pour la reproduire, suivre la [configuration WhatsApp](../README.md#connecter-whatsapp) avec une autorisation neuve. La CI simule les appels externes.

**Limites de la validation.** Le workflow de déploiement n’a pas été lancé. Les autorisations IAM effectives, les quotas et les échanges entre services sur GCP restent à vérifier.

## Préparation distante proposée

1. Isoler le projet et l’état GCS. Activer les API nécessaires pour IAM, Secret Manager, Cloud Run, Cloud SQL, Cloud Tasks, Scheduler, Artifact Registry, Logging, Monitoring et Storage. Fournir le relais HTTPS authentifié et les canaux Monitoring. Aucun accès anonyme n’est accordé par les fichiers du dépôt.
2. Examiner [les variables](../infra/variables.tf) et [les valeurs factices](../infra/terraform.tfvars.example). Même sans runtime, une application réelle du plan créerait notamment une instance Cloud SQL facturable, un dépôt, une file et les conteneurs de secrets. La préparation initiale et les migrations restent des étapes d’exploitation séparées.
3. Sur la base vide dispatch, fournir temporairement DISPATCH_DSN au propriétaire de schéma et exécuter `python -m cloud.db dispatch` via le connecteur SQL. Créer les rôles de connexion inbox_dispatch, publish_dispatch, work_dispatch et admin_dispatch, puis appliquer [les autorisations SQL](../cloud/grants.sql) dans cette seule base. Le script initialise les tables. Il ne migre aucune base SQLite existante.
4. Charger les valeurs des secrets hors Terraform. Les secrets INBOX_DSN, PUBLISH_DSN, WORK_DSN et ADMIN_DSN contiennent les paramètres de connexion propres à chaque rôle. Cloud Run impose le socket de connexion et le nom de la base. LINE est l’identifiant du numéro Meta. Renseigner VERIFY_TOKEN, META_APP_SECRET et WHATSAPP_TOKEN séparément. Le [modèle runtime](../infra/runtime.example.json) contient seulement les versions de secrets et les identifiants d’accès.
5. Vérifier le relais, les droits hérités et les identités Cloud Run. Éviter toute journalisation du challenge, des jetons ou des messages. Une ligne de démonstration ne doit avoir qu’un consommateur actif. Réconcilier les données avant tout changement de routage.

Le cabinet est limité aux utilisateurs IAM de doctors. Depuis le poste privé d’un médecin autorisé, utiliser `gcloud run services proxy cabinet-portal --port=8081 --region=REGION` puis ouvrir http://127.0.0.1:8081. Le service contrôle aussi cette origine pour les modifications. Le proxy doit rester local et être arrêté en fin de session.

## CI/CD et reprise

- [CI](../.github/workflows/ci.yml) sur push, pull request, lancement manuel ou appel réutilisable. Les tests Python et PostgreSQL s’exécutent en parallèle de Terraform. Les deux constructions Docker attendent leur réussite. Une erreur bloque la chaîne.
- [Promotion](../.github/workflows/release.yml) uniquement sur demande via workflow_dispatch depuis main avec le SHA complet courant. Une nouvelle CI produit une archive pour la promotion. Configurer des approbateurs obligatoires dans l’environnement GitHub `cabinet-production` et limiter la fédération d’identité au dépôt, à la branche et à cet environnement. Le YAML ne configure pas les approbateurs.
- Configurer les variables GitHub suivantes dans l’environnement de livraison. GCP_PROJECT, GCP_REGION, GRAPH_VERSION, TF_STATE_BUCKET, RUNTIME_JSON, WIF_PROVIDER et DEPLOYER. RUNTIME_JSON suit le fichier exemple. Ne pas y mettre les valeurs des secrets. L’état utilise le préfixe `cabinet`. La promotion publie l’image testée dans le dépôt cabinet, récupère son empreinte, refuse les plans comprenant une suppression et applique le plan enregistré. Cette procédure n’a pas été lancée pendant la recette.
- Après déploiement, vérifier les statuts du webhook et les journaux du worker. Les alertes surveillent les réponses 5xx, les erreurs de traitement ou de remise et les tâches de plus de dix minutes. Surveiller séparément l’absence d’exécution du planificateur. La file tente chaque tâche au maximum cinq fois. Après quinze minutes sans résultat, le service peut republier la référence, dans la limite de trois cycles. Examiner manuellement les tâches restantes.
- Pour revenir en arrière, suspendre les publications, rapprocher les opérations incertaines et vérifier la compatibilité du schéma avant de promouvoir une révision corrective sur main. Ne pas rejouer les envois déjà engagés.
