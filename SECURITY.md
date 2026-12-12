# Politique de sécurité

R.U.B.A.I est un assistant personnel qui peut accéder à des données sensibles (mails, notes, micro, webcam, clés d'API). La sécurité est donc prise au sérieux.

## Versions supportées

Seule la dernière version publiée (voir les [Releases](https://github.com/RubanTome/R.U.B.A.I/releases)) reçoit des correctifs de sécurité.

| Version            | Supportée |
|--------------------|-----------|
| Dernière release   | ✅        |
| Versions antérieures | ❌      |

## Signaler une vulnérabilité

**N'ouvre pas d'issue publique pour une faille de sécurité.**

Utilise le signalement privé de GitHub :

1. Va dans l'onglet **Security** du dépôt.
2. Clique sur **Report a vulnerability**.
3. Décris le problème : composant touché, étapes pour reproduire, impact possible et, si tu en as une, une piste de correction.

Lien direct : https://github.com/RubanTome/R.U.B.A.I/security/advisories/new

Tu recevras un accusé de réception sous 7 jours. Une fois la faille confirmée, un correctif sera préparé puis publié dans une nouvelle version, et tu seras crédité dans l'avis de sécurité si tu le souhaites.

## Bonnes pratiques pour les contributeurs

- Ne committe jamais de secrets (clés d'API, tokens OAuth, fichiers `.env`). Si cela arrive, **révoque immédiatement la clé** : la supprimer dans un commit suivant ne suffit pas, elle reste dans l'historique.
- Les enregistrements audio, captures webcam et données personnelles ne doivent jamais être ajoutés au dépôt.
- Toute nouvelle dépendance doit venir d'une source fiable et être maintenue.
