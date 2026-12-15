# WhatsApp AI : mise en service

## 1. Sans rien configurer (démonstration)

Le canal est en mode « démonstration » : le simulateur de l'écran **WhatsApp AI** envoie des
messages comme un client. Sans `ANTHROPIC_API_KEY`, l'assistant utilise un moteur à règles
(recherche d'articles, prix, horaires, réservations) qui ne fait aucun appel externe.

## 2. Activer l'assistant Claude

Dans `apps/api/.env` :

```
ANTHROPIC_API_KEY=sk-ant-...        # clé créée dans la Console Claude (platform.claude.com)
AI_MODEL=claude-opus-5-5            # modèle par défaut
AI_EFFORT=low                       # suffisant pour des échanges courts
```

Puis `docker compose up -d --build api`. L'en-tête de l'écran affiche « Assistant : Claude ».
Chaque conversation traitée par Claude est facturée par Anthropic au nombre de jetons.
En cas de refus, d'erreur ou d'indisponibilité de l'API, la conversation passe à l'équipe.

## 3. Brancher un numéro WhatsApp Business (Meta Cloud API)

1. Meta Business → application « WhatsApp » → numéro vérifié. Notez le **phone_number_id**.
2. Créez un utilisateur système et un **jeton d'accès permanent** (permissions `whatsapp_business_messaging`).
3. Dans `apps/api/.env` :
   ```
   WHATSAPP_VERIFY_TOKEN=une-chaine-de-votre-choix
   WHATSAPP_APP_SECRET=secret-de-l-application-meta
   WHATSAPP_ACCESS_TOKEN=jeton-permanent
   ```
4. Meta → Webhooks → URL de rappel : `https://<votre-domaine>/api/v1/whatsapp/webhook/meta`,
   jeton de vérification = `WHATSAPP_VERIFY_TOKEN`, abonnement au champ `messages`.
   L'API doit être joignable en HTTPS depuis Internet (pas `localhost`).
5. Écran WhatsApp AI → Réglages → fournisseur « Meta », phone_number_id, numéro affiché.

Règle WhatsApp : une réponse libre n'est possible que dans les 24 h qui suivent le dernier
message du client. Au-delà, l'envoi est refusé et signalé dans la conversation.

## Règles de l'assistant

- Il renseigne disponibilité, prix TTC (HTG) et horaires, et enregistre des demandes
  (réservation, renouvellement, rappel) **en attente** : l'équipe les confirme ou les refuse.
- Il ne donne aucun conseil médical, ne propose aucune substitution, ne modifie ni ne valide
  aucune ordonnance. Ces sujets, une urgence ou une demande de parler à quelqu'un passent la
  conversation à l'équipe (statut « Équipe ») ; l'assistant ne répond plus jusqu'à ce qu'on la lui rende.
- Un médicament sur ordonnance ou réglementé n'est remis qu'à la pharmacie, après vérification
  de l'ordonnance par un pharmacien.
