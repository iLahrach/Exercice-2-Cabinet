# Cabinet · Transmission d’ordonnances sur WhatsApp

Le cabinet associe un bilan PDF à l’expéditeur WhatsApp et vérifie l’autorisation du médecin avant de répondre dans la même conversation. **Le médecin choisit le PDF à transmettre.** Le service ne génère aucune prescription.

Cette démonstration utilise exclusivement des patients et des documents fictifs.

[![CI](https://github.com/iLahrach/Exercice-2-Cabinet/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/iLahrach/Exercice-2-Cabinet/actions/workflows/ci.yml) · [Guide technique](docs/technique.md) · [Infrastructure](infra/main.tf)

## Vérifier le projet en local

Depuis la racine du dépôt avec **Python 3.13**, lancer les commandes suivantes. Les tests utilisent des données temporaires et fonctionnent sans compte Meta ni projet GCP.

```powershell
python -m venv .venv
.venv/Scripts/Activate.ps1
python -m pip install -r cabinet_app/requirements.txt
python -m unittest discover -s cabinet_app -t . -v
```

Sur Linux ou macOS, remplacer la ligne d’activation par `source .venv/bin/activate`.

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

Copier `cabinet_app/.env.example` vers `cabinet_app/.env` et renseigner les identifiants Meta. Enregistrer les patients et autoriser leurs ordonnances dans le tableau de bord. Le registre réel démarre vide. La ligne enregistrée dans `cabinet_app/dispatch.db` prime sur la configuration initiale.

Dans un second terminal avec le même environnement activé, lancer `python -m cabinet_app`. Relayer uniquement http://127.0.0.1:8789/webhook en HTTPS. Avant de reprendre une ligne existante, migrer les patients, les versions, les autorisations et les événements.

Utiliser des valeurs distinctes pour `VERIFY_TOKEN` et `META_APP_SECRET`. Les variables du processus priment sur le fichier `.env`. Garder un seul consommateur actif par ligne WhatsApp.

## Architecture cible sur Google Cloud

![Architecture de cabinet](docs/architecture.svg)

La [CI](.github/workflows/ci.yml) exécute les tests Python et PostgreSQL et vérifie Terraform avec un fournisseur simulé. Si ces contrôles réussissent, elle construit et teste les deux images Docker. Un push ne déploie rien.

La [mise en production](.github/workflows/release.yml) se lance manuellement depuis `main` avec le SHA complet du commit. Consulter le [guide technique](docs/technique.md) pour les prérequis et les commandes de validation.

Image du webhook depuis la racine avec `docker build -f cabinet_app/Dockerfile -t cabinet .`. Le port interne est 8080. En local, privilégier les deux processus Python afin de conserver le registre partagé entre les démarrages.
