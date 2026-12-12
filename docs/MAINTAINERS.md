# Guide du mainteneur

Ce document explique les réglages à faire une seule fois sur GitHub, puis le cycle de vie normal d'une modification et d'une release. Il s'adresse au propriétaire du dépôt.

## 1. Réglages GitHub à faire une fois

### Général (Settings → General)

- **Features** : coche *Issues*. *Discussions* est optionnel, utile pour les questions de la communauté.
- **Pull Requests** :
  - ✅ *Allow squash merging*, avec *Default commit message* = **Pull request title**
  - ❌ décoche *Allow merge commits* et *Allow rebase merging* (historique linéaire, un commit propre par PR)
  - ✅ *Always suggest updating pull request branches*
  - ✅ *Automatically delete head branches* (les branches fusionnées sont supprimées toutes seules)

### Protection de la branche main (Settings → Rules → Rulesets → New branch ruleset)

- **Ruleset name** : `main`, **Enforcement status** : *Active*
- **Bypass list** : ajoute **Repository admin** (toi), pour pouvoir fusionner la PR de release en cas de besoin
- **Target branches** : *Include default branch*
- Coche :
  - ✅ *Restrict deletions*
  - ✅ *Block force pushes*
  - ✅ *Require linear history*
  - ✅ *Require a pull request before merging*
    - *Required approvals* : `0` tant que tu es seul (passe à `1` quand d'autres mainteneurs arriveront)
    - ✅ *Dismiss stale pull request approvals when new commits are pushed*
    - ✅ *Require conversation resolution before merging*
  - ✅ *Require status checks to pass*, puis ajoute (ils apparaissent après une première exécution de la CI) :
    - `Lint (ruff)`
    - `Tests (Python 3.11)`, `Tests (Python 3.12)`, `Tests (Python 3.13)`
    - `Build Docker`
    - `Conventional Commits`

### Actions (Settings → Actions → General)

- **Workflow permissions** : *Read repository contents and packages permissions* suffit (chaque workflow déclare ses propres droits)
- ✅ **Allow GitHub Actions to create and approve pull requests** : **obligatoire** pour que release-please puisse ouvrir la PR de release
- **Fork pull request workflows** : laisse *Require approval for first-time contributors* (protège contre les PR malveillantes)

### Sécurité (Settings → Security / Code security)

- ✅ *Private vulnerability reporting* (utilisé par SECURITY.md)
- ✅ *Dependency graph*, *Dependabot alerts*, *Dependabot security updates*
- ✅ *Secret scanning* et *Push protection* (bloque un push contenant une clé d'API)

### Page d'accueil du dépôt

Sur la page principale, roue dentée à côté de **About** : ajoute une description, des *topics* (ex. `assistant`, `jarvis`, `voice-assistant`, `claude`, `python`) et coche *Releases*.

### Optionnel : token pour release-please

Les PR créées avec le `GITHUB_TOKEN` par défaut ne déclenchent pas la CI. La PR de release n'aura donc pas de checks verts, et tu devras la fusionner en utilisant ton droit de contournement (bypass). Pour l'éviter :

1. Crée un *fine-grained personal access token* (Settings du compte → Developer settings) limité à ce dépôt, avec *Contents* et *Pull requests* en lecture/écriture.
2. Ajoute-le comme secret `RELEASE_PLEASE_TOKEN` (Settings du dépôt → Secrets and variables → Actions).

Le workflow l'utilisera automatiquement.

## 2. Cycle de vie d'une modification

```
issue  →  branche feat/...  →  commits conventionnels  →  PR  →  CI verte + relecture  →  Squash and merge dans main
```

1. Crée une branche par fonctionnalité depuis `main` : `git switch -c feat/ma-fonctionnalite`
2. Un commit par modification logique, au format Conventional Commits (voir [CONTRIBUTING.md](../CONTRIBUTING.md))
3. Ouvre une PR vers `main`. Titre au format Conventional Commits (vérifié automatiquement)
4. La CI lance ruff, pytest et le build Docker
5. Une fois tout vert et validé : **Squash and merge**

## 3. Cycle de vie d'une release

Tu n'as jamais à choisir ni écrire le numéro de version à la main.

1. Après chaque merge dans `main`, le workflow **Release** ouvre ou met à jour une PR nommée `chore: release x.y.z`. Elle contient le CHANGELOG à jour et le nouveau numéro, calculé à partir des commits :
   - que des `fix:` → correctif : `0.1.0` → `0.1.1`
   - au moins un `feat:` → mineure : `0.1.0` → `0.2.0`
   - un changement incompatible (`feat!:` ou `BREAKING CHANGE:`) → majeure (en `0.x`, cela donne une mineure)
2. Laisse cette PR ouverte tant que tu veux accumuler des changements.
3. Quand tu veux publier, **fusionne la PR de release** : le tag `vX.Y.Z` et la release GitHub sont créés automatiquement.

### Passer en 1.0.0

Le projet démarre en `0.x` (développement actif). Quand R.U.B.A.I sera stable et utilisable au quotidien, force la version 1.0.0 avec un commit vide sur `main` (via une PR) :

```bash
git commit --allow-empty -m "chore: release 1.0.0" -m "Release-As: 1.0.0"
```

## 4. Labels conseillés

Les labels par défaut de GitHub suffisent (`bug`, `enhancement`, `documentation`, `good first issue`, `help wanted`). Marque des issues simples avec **good first issue** : GitHub les met en avant auprès des nouveaux contributeurs.
