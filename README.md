# Twitch AI Esports Commentator Extension

Extension Twitch qui génère des commentaires esports contextuels en temps réel grâce à un LLM local.

## 🚀 Quick Start

### Prérequis
- Node.js (v16+)
- Ollama installé sur macOS
- Compte Twitch Developer

### Installation

1. **Cloner le projet**
```bash
git clone <your-repo>
cd twitch-ai-commentator
```

2. **Setup du LLM local**
```bash
# Installer Ollama
brew install ollama

# Lancer le service Ollama
ollama serve

# Dans un nouveau terminal, télécharger le modèle
ollama pull llama3.2:3b
```

3. **Installer et lancer le backend**
```bash
cd backend
npm install
npm start
# Le serveur démarre sur http://localhost:3000
```

4. **Tester l'extension localement**
```bash
cd extension
# Ouvrir video_overlay.html dans Chrome/Firefox
# Ou utiliser Twitch Developer Rig
```

## 📁 Structure du projet

```
twitch-ai-commentator/
├── backend/
│   ├── server.js           # API Express
│   ├── package.json        # Dépendances
│   └── stream_history.db   # Base SQLite
├── extension/
│   ├── video_overlay.html  # UI de l'extension
│   └── manifest.json       # Config Twitch
└── README.md
```

## 🔧 Configuration Twitch

1. Aller sur [Twitch Developers Console](https://dev.twitch.tv/console)
2. Créer une nouvelle extension
3. Configurer :
   - Extension Type: `Video Overlay`
   - Testing Base URI: `https://localhost:8080/`
   - Version: `0.0.1`

## 📡 API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/analyze-stream` | Génère un commentaire basé sur le contexte |
| POST | `/api/simulate-comment` | Mode simulation sans LLM |
| GET | `/api/comments/:streamerName` | Historique des commentaires |
| GET | `/api/health` | Statut du serveur |

## 🎮 Utilisation

1. **Activer l'extension** : Cliquer sur "AI Commentator"
2. **Commentaires automatiques** : Un nouveau commentaire toutes les 30 secondes
3. **Désactiver** : Re-cliquer sur le bouton

## 🛠 Développement

### Mode développement avec hot-reload
```bash
cd backend
npm run dev
```

### Tester avec différents modèles LLM
```bash
# Modèles alternatifs
ollama pull mistral:7b-instruct
ollama pull phi3:mini

# Modifier dans server.js ligne 46
model: 'mistral:7b-instruct'
```

## 📊 Personnalisation

### Modifier la fréquence des commentaires
Dans `video_overlay.html`:
```javascript
const COMMENT_INTERVAL = 30000; // Changer cette valeur (en ms)
```

### Ajuster le style des commentaires
Modifier le prompt dans `server.js`:
```javascript
const prompt = `Tu es un commentateur esport expert...`
```

## 🐛 Troubleshooting

### Ollama ne répond pas
- Vérifier que le service est lancé : `ollama serve`
- Tester directement : `curl http://localhost:11434/api/generate -d '{"model":"llama3.2:3b","prompt":"test"}'`

### CORS errors
- S'assurer que le backend est lancé avant l'extension
- Vérifier l'URL du backend dans `video_overlay.html`

### Extension ne s'affiche pas
- Utiliser HTTPS pour le testing local
- Vérifier les permissions dans manifest.json

## 📈 Roadmap

- [ ] WebSocket pour communication temps réel
- [ ] Capture des événements de jeu (kills, objectifs)
- [ ] Support multi-langue
- [ ] Dashboard analytics pour streamers
- [ ] Intégration avec l'API Twitch EventSub
- [ ] Mode "hype" pour les moments intenses

## 📝 License

MIT