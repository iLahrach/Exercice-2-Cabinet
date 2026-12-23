# Exercice 2 · Cabinet

[Guide technique](docs/technique.md) · [Terraform](infra/main.tf) · [CI](.github/workflows/ci.yml) · [Promotion manuelle](.github/workflows/release.yml)

![Architecture de Cabinet](docs/architecture.svg)

## Démarrage local

Application de démonstration pour des PDF fictifs. Le webhook et le tableau de bord ont des processus distincts. Ils partagent uniquement la base du cabinet cabinet_app/dispatch.db. Le simulateur utilise cabinet_app/.private/simulation.db. Aucun modèle de langage ni service de commande requis.

Depuis le dossier contenant whatsapp.py, installer les dépendances puis tester hors ligne.

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r cabinet_app/requirements.txt
.venv/Scripts/python -m unittest discover -s cabinet_app -t . -v
.venv/Scripts/python -m cabinet_app.dashboard
```

Ouvrir http://127.0.0.1:8791/ en mode Simulation. Utiliser les PDF de cabinet_app/fixtures. Le code local de ce cabinet est généré dans cabinet_app/.private/acces.txt. Ne jamais publier cette interface.

Pour préparer la réception réelle, copier cabinet_app/.env.example vers cabinet_app/.env, renseigner les identifiants et démarrer le webhook dans un autre terminal avec `.venv/Scripts/python -m cabinet_app`. Seul http://127.0.0.1:8789/webhook doit être relayé par HTTPS. Les variables du processus sont prioritaires. Le registre démarre vide. Les données de config.example.json servent uniquement au simulateur. Enregistrer les patients et autoriser les ordonnances via le cabinet. La ligne enregistrée dans la base a priorité sur la configuration initiale.

Pour une ligne déjà en service, prévoir la reprise des patients, des versions, des autorisations et des événements avant toute bascule. Ne jamais laisser deux consommateurs actifs sur une même ligne. Utiliser exclusivement des documents fictifs.

Image du webhook depuis la racine avec `docker build -f cabinet_app/Dockerfile -t cabinet .`. Le port interne est 8080. En local, privilégier les deux processus Python afin de conserver le registre partagé entre les démarrages.


## Validation de la variante Google Cloud

Les sources de cette application sont autonomes. Le [guide de recette](docs/technique.md) détaille les tests PostgreSQL, les deux images Docker, la validation Terraform avec fournisseur simulé et les prérequis de mise en service. Le mode local fonctionne sans projet GCP. Les workflows de vérification ne déploient aucun service. La promotion distante nécessite un lancement manuel séparé.
