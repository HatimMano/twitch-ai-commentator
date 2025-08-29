const express = require("express");
const cors = require("cors");
const sqlite3 = require("sqlite3").verbose();
const axios = require("axios");
const WebSocket = require("ws");

const app = express();
const PORT = 3000;

// Middleware
app.use(cors());
app.use(express.json());

// SQLite database
const db = new sqlite3.Database("./stream_history.db");

// WebSocket server pour real-time
const wss = new WebSocket.Server({ port: 8080 });

// État du stream en mémoire
let streamState = {
  game: "unknown",
  streamer: "unknown",
  events: [], // Derniers événements
  lastKill: null,
  killStreak: 0,
  deaths: 0,
  objectives: [],
  gameTime: 0,
};

// Broadcasts to all connected clients
function broadcast(data) {
  wss.clients.forEach((client) => {
    if (client.readyState === WebSocket.OPEN) {
      client.send(JSON.stringify(data));
    }
  });
}

// Create tables
db.run(`
  CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    streamer_name TEXT,
    game TEXT,
    comment TEXT,
    event_type TEXT,
    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
  )
`);

db.run(`
  CREATE TABLE IF NOT EXISTS game_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    streamer_name TEXT,
    event_type TEXT,
    event_data TEXT,
    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
  )
`);

// NOUVEAU : Endpoint pour recevoir des événements de jeu
app.post("/api/game-event", async (req, res) => {
  const { type, data } = req.body;

  // Mettre à jour l'état
  streamState.events.push({ type, data, timestamp: Date.now() });
  streamState.events = streamState.events.slice(-10); // Garder les 10 derniers

  // Logique spécifique par type d'événement
  switch (type) {
    case "kill":
      streamState.killStreak++;
      streamState.lastKill = data;

      // Générer un commentaire si killstreak impressionnant
      if (streamState.killStreak >= 3) {
        generateContextualComment("killstreak", {
          streak: streamState.killStreak,
          champion: data.champion,
        });
      }
      break;

    case "death":
      streamState.killStreak = 0;
      streamState.deaths++;
      break;

    case "objective":
      streamState.objectives.push(data);
      generateContextualComment("objective", data);
      break;

    case "gameStart":
      streamState = {
        ...streamState,
        killStreak: 0,
        deaths: 0,
        objectives: [],
        gameTime: 0,
      };
      break;
  }

  // Sauvegarder l'événement
  db.run(
    "INSERT INTO game_events (streamer_name, event_type, event_data) VALUES (?, ?, ?)",
    [streamState.streamer, type, JSON.stringify(data)]
  );

  res.json({ success: true });
});

// Générer un commentaire contextuel basé sur un événement
async function generateContextualComment(eventType, eventData) {
  const prompts = {
    killstreak: `Tu es un commentateur esport excité. Le joueur vient de faire ${
      eventData.streak
    } kills d'affilée avec ${eventData.champion || "son champion"}! 
    Génère un commentaire enthousiaste et technique (max 2 phrases) qui compare ce play à un moment iconique de l'esport.`,

    objective: `Tu es un analyste esport. L'équipe vient de prendre ${eventData.type}. 
    Commente l'importance stratégique de cet objectif dans le contexte de la partie (max 2 phrases).`,

    bigPlay: `Tu es un commentateur hype. Un énorme play vient de se produire! 
    Réagis avec enthousiasme comme un caster professionnel (max 2 phrases).`,
  };

  try {
    const llmResponse = await axios.post(
      "http://127.0.0.1:11434/api/generate",
      {
        model: "llama3.2:3b",
        prompt: prompts[eventType] || prompts.bigPlay,
        stream: false,
        options: {
          temperature: 0.8, // Plus créatif pour les moments hype
          max_tokens: 100,
        },
      }
    );

    const comment = {
      text: llmResponse.data.response.trim(),
      type: eventType,
      priority: "high",
      timestamp: new Date().toISOString(),
    };

    // Broadcast immédiatement aux clients
    broadcast({
      type: "urgent_comment",
      comment: comment,
    });

    // Sauvegarder
    db.run(
      "INSERT INTO comments (streamer_name, game, comment, event_type) VALUES (?, ?, ?, ?)",
      [streamState.streamer, streamState.game, comment.text, eventType]
    );
  } catch (error) {
    console.error("Error generating contextual comment:", error);
  }
}

// Endpoint amélioré pour l'analyse
app.post("/api/analyze-stream", async (req, res) => {
  try {
    const { streamerName, gameName, streamTitle, viewerCount, timestamp } =
      req.body;

    // Mettre à jour l'état
    streamState.streamer = streamerName;
    streamState.game = gameName;

    // Créer un contexte enrichi avec les événements récents
    const recentEvents = streamState.events
      .map((e) => `- ${e.type}: ${JSON.stringify(e.data)}`)
      .join("\n");

    const prompt = `Tu es un commentateur esport expert analysant le stream de ${streamerName} sur ${gameName}.
    
    Contexte actuel:
    - ${viewerCount} viewers
    - Titre: ${streamTitle}
    - KDA actuel: ${streamState.killStreak}/${streamState.deaths}
    ${recentEvents ? `\nÉvénements récents:\n${recentEvents}` : ""}
    
    Génère un commentaire pertinent et contextuel (max 2 phrases). 
    Si des événements récents sont fournis, commente-les. 
    Sinon, fais une observation technique ou une comparaison avec l'esport pro.
    
    Commentaire:`;

    const llmResponse = await axios.post(
      "http://127.0.0.1:11434/api/generate",
      {
        model: "llama3.2:3b",
        prompt: prompt,
        stream: false,
        options: {
          temperature: 0.7,
          max_tokens: 100,
        },
      }
    );

    const comment = llmResponse.data.response.trim();

    db.run(
      "INSERT INTO comments (streamer_name, game, comment, event_type) VALUES (?, ?, ?, ?)",
      [streamerName, gameName, comment, "periodic"]
    );

    res.json({
      success: true,
      comment: comment,
      timestamp: new Date().toISOString(),
      context: {
        killStreak: streamState.killStreak,
        recentEvents: streamState.events.length,
      },
    });
  } catch (error) {
    console.error("Error:", error);
    res.status(500).json({
      success: false,
      error: "Failed to generate comment",
      comment: getFallbackComment(req.body.gameName),
    });
  }
});

// Endpoint pour récupérer l'état actuel
app.get("/api/stream-state", (req, res) => {
  res.json(streamState);
});

// Endpoint pour simuler des événements (pour tester)
app.post("/api/simulate-game", (req, res) => {
  const events = [
    { type: "kill", data: { champion: "Zed", victim: "Ahri" } },
    { type: "kill", data: { champion: "Zed", victim: "Jinx" } },
    { type: "kill", data: { champion: "Zed", victim: "Thresh" } },
    { type: "objective", data: { type: "Baron Nashor", team: "blue" } },
    { type: "death", data: { killer: "LeeSin" } },
  ];

  // Envoyer un événement aléatoire
  const randomEvent = events[Math.floor(Math.random() * events.length)];

  axios
    .post("http://localhost:3000/api/game-event", randomEvent)
    .then(() => {
      res.json({
        success: true,
        event: randomEvent,
        message: "Event simulated!",
      });
    })
    .catch((err) => {
      res.status(500).json({ error: err.message });
    });
});

// Tous les autres endpoints restent identiques...
app.get("/api/comments/:streamerName", (req, res) => {
  const { streamerName } = req.params;

  db.all(
    "SELECT * FROM comments WHERE streamer_name = ? ORDER BY timestamp DESC LIMIT 10",
    [streamerName],
    (err, rows) => {
      if (err) {
        res.status(500).json({ error: err.message });
        return;
      }
      res.json({ comments: rows });
    }
  );
});

app.get("/api/health", (req, res) => {
  res.json({
    status: "ok",
    llm: "ollama",
    websocket: wss.clients.size + " clients connected",
    timestamp: new Date().toISOString(),
  });
});

function getFallbackComment(gameName) {
  const fallbacks = {
    "League of Legends":
      "Belle mécanique! Ça me rappelle les plays des Worlds.",
    Valorant: "Positioning parfait, digne d'un match VCT!",
    default: "Gameplay impressionnant, du niveau professionnel!",
  };
  return fallbacks[gameName] || fallbacks["default"];
}

// WebSocket connection handler
wss.on("connection", (ws) => {
  console.log("New WebSocket client connected");

  ws.on("message", (message) => {
    console.log("Received:", message.toString());
  });

  ws.send(
    JSON.stringify({
      type: "connected",
      message: "Welcome to AI Commentator WebSocket",
    })
  );
});

// Start server
app.listen(PORT, () => {
  console.log(`🚀 Enhanced Server running on http://localhost:${PORT}`);
  console.log(`🔌 WebSocket running on ws://localhost:8080`);
  console.log("📝 New Endpoints:");
  console.log("  POST /api/game-event - Recevoir un événement de jeu");
  console.log("  POST /api/simulate-game - Simuler des événements");
  console.log("  GET  /api/stream-state - État actuel du stream");
});

process.on("SIGINT", () => {
  db.close(() => {
    console.log("Database connection closed.");
    process.exit(0);
  });
});
