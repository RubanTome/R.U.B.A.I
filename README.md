# R.U.B.A.I

Ton assistant personnel vocal, façon J.A.R.V.I.S, propulsé par **Claude**.

Tu maintiens **Espace**, tu parles, tu relâches : R.U.B.A.I transcrit ta voix,
demande à Claude, affiche la réponse et la lit à voix haute.

> Version 0.1 : conversation vocale. Les notes Notion, les mails et la webcam
> arrivent ensuite (voir [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)).

## Ce qu'il te faut

- **Python 3.11 ou plus récent** ([python.org](https://www.python.org/downloads/))
- **Google Chrome** ou **Microsoft Edge** (pour la reconnaissance vocale)
- Une **clé API Claude** : crée-la sur [console.anthropic.com](https://console.anthropic.com/settings/keys)
  (l'API est facturée à l'usage, séparément de l'abonnement claude.ai)

## Lancer sur ton ordinateur

```bash
git clone https://github.com/RubanTome/R.U.B.A.I.git
cd R.U.B.A.I

# 1. Environnement Python isolé
python -m venv .venv
source .venv/bin/activate        # Windows : .venv\Scripts\activate

# 2. Dépendances
pip install -r requirements.txt

# 3. Ta clé API
cp .env.example .env             # Windows : copy .env.example .env
#    puis ouvre .env et colle ta clé après ANTHROPIC_API_KEY=

# 4. C'est parti
python -m rubai
```

Ouvre ensuite **http://localhost:8000** dans Chrome et autorise le micro.

## Utilisation

| Action | Effet |
|---|---|
| Maintenir **Espace** | Parler (on relâche pour envoyer) |
| **Entrée** | Démarrer / arrêter l'écoute (mains libres) |
| Clic sur le réacteur | Pareil qu'Entrée |
| **Échap** | Couper la voix de R.U.B.A.I |
| Champ en bas | Écrire au lieu de parler |

Couleurs du réacteur : bleu = en attente, rouge = j'écoute, violet = je réfléchis,
orange = je parle.

## Lancer sur ton serveur maison (Docker)

```bash
git clone https://github.com/RubanTome/R.U.B.A.I.git
cd R.U.B.A.I
cp .env.example .env    # et mets ta clé dedans
docker compose up -d --build
```

Important : par sécurité, les navigateurs n'autorisent le micro que sur
`localhost` ou en `https`. Depuis ton laptop, le plus simple est un tunnel SSH :

```bash
ssh -L 8000:localhost:8000 utilisateur@ip-du-serveur
```

puis ouvre http://localhost:8000. (Plus tard : HTTPS avec Tailscale ou Caddy.)

## Développer

```bash
pip install -r requirements-dev.txt
pytest          # les tests n'ont pas besoin de clé API
```

Organisation Git :

- `main` contient toujours une version qui marche.
- Une **branche par fonctionnalité**, un **commit par modification**
  (messages au format `feat: ...`, `fix: ...`, `docs: ...`).
- On teste sur la branche, puis on ouvre une **pull request** ; elle est fusionnée
  dans `main` une fois validée.

Pour ajouter une capacité (Notion, mails...), crée une compétence dans
`rubai/skills/` : voir [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
