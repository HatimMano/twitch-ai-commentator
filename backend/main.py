from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import Optional, Dict, List, Any
from datetime import datetime
import sqlite3
import json
import asyncio
import aiohttp
from contextlib import asynccontextmanager
import random
import logging

# Configuration du logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Modèles Pydantic pour validation des données
class StreamContext(BaseModel):
    streamerName: str
    gameName: str
    streamTitle: str
    viewerCount: int
    timestamp: Optional[str] = None

class GameEvent(BaseModel):
    type: str
    data: Dict[str, Any]

class CommentResponse(BaseModel):
    success: bool
    comment: str
    timestamp: str
    context: Optional[Dict] = None
    simulated: Optional[bool] = False

# État global du stream
class StreamState:
    def __init__(self):
        self.game = "unknown"
        self.streamer = "unknown"
        self.events = []  # Liste des derniers événements
        self.last_kill = None
        self.kill_streak = 0
        self.deaths = 0
        self.assists = 0
        self.objectives = []
        self.game_time = 0
    
    def reset(self):
        self.kill_streak = 0
        self.deaths = 0
        self.assists = 0
        self.objectives = []
        self.game_time = 0
    
    def add_event(self, event_type: str, data: dict):
        self.events.append({
            "type": event_type,
            "data": data,
            "timestamp": datetime.now().isoformat()
        })
        # Garder seulement les 10 derniers événements
        self.events = self.events[-10:]

# Instance globale de l'état
stream_state = StreamState()

# Gestionnaire de connexions WebSocket
class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []
    
    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
        logger.info(f"Client connected. Total connections: {len(self.active_connections)}")
    
    def disconnect(self, websocket: WebSocket):
        self.active_connections.remove(websocket)
        logger.info(f"Client disconnected. Total connections: {len(self.active_connections)}")
    
    async def broadcast(self, message: dict):
        """Envoie un message à tous les clients connectés"""
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except:
                # Si erreur, on ignore ce client
                pass

manager = ConnectionManager()

# Configuration de la base de données
def init_db():
    """Initialise la base de données SQLite"""
    conn = sqlite3.connect('stream_history.db')
    cursor = conn.cursor()
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            streamer_name TEXT,
            game TEXT,
            comment TEXT,
            event_type TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS game_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            streamer_name TEXT,
            event_type TEXT,
            event_data TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    conn.commit()
    conn.close()

# Gestionnaire de cycle de vie de l'app
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("🚀 Starting FastAPI server...")
    init_db()
    yield
    # Shutdown
    logger.info("🛑 Shutting down...")

# Création de l'app FastAPI
app = FastAPI(
    title="AI Esports Commentator API",
    version="2.0",
    lifespan=lifespan
)

# Configuration CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # En production, spécifier les origines exactes
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Fonctions utilitaires
async def call_ollama(prompt: str, temperature: float = 0.7) -> str:
    """Appelle Ollama pour générer un commentaire"""
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                'http://127.0.0.1:11434/api/generate',
                json={
                    "model": "llama3.2:3b",  # ou le modèle de ton choix
                    "prompt": prompt,
                    "stream": False,
                    "options": {
                        "temperature": temperature,
                        "max_tokens": 100
                    }
                }
            ) as response:
                data = await response.json()
                return data.get("response", "").strip()
    except Exception as e:
        logger.error(f"Erreur Ollama: {e}")
        return get_fallback_comment(stream_state.game)

def get_fallback_comment(game_name: str) -> str:
    """Commentaires de fallback si Ollama ne répond pas"""
    fallbacks = {
        "League of Legends": [
            "Belle mécanique! Ça me rappelle les plays des Worlds.",
            "Le macro play est vraiment clean, digne d'une équipe LCK.",
            "Cette vision control est impressionnante!"
        ],
        "Valorant": [
            "Positioning parfait, digne d'un match VCT!",
            "Ce crosshair placement est exactement comme TenZ l'enseigne.",
            "L'économie est parfaitement gérée, très professionnel."
        ],
        "default": [
            "Gameplay impressionnant, du niveau professionnel!",
            "Excellente exécution, très propre!",
            "La stratégie est vraiment bien pensée."
        ]
    }
    comments = fallbacks.get(game_name, fallbacks["default"])
    return random.choice(comments)

def save_to_db(table: str, data: dict):
    """Sauvegarde des données dans SQLite"""
    conn = sqlite3.connect('stream_history.db')
    cursor = conn.cursor()
    
    if table == "comments":
        cursor.execute(
            'INSERT INTO comments (streamer_name, game, comment, event_type) VALUES (?, ?, ?, ?)',
            (data.get("streamer_name"), data.get("game"), data.get("comment"), data.get("event_type"))
        )
    elif table == "game_events":
        cursor.execute(
            'INSERT INTO game_events (streamer_name, event_type, event_data) VALUES (?, ?, ?)',
            (data.get("streamer_name"), data.get("event_type"), json.dumps(data.get("event_data")))
        )
    
    conn.commit()
    conn.close()

async def generate_contextual_comment(event_type: str, event_data: dict) -> str:
    """Génère un commentaire contextuel pour un événement spécifique"""
    prompts = {
        "killstreak": f"""Tu es un commentateur esport excité. Le joueur vient de faire {event_data.get('streak', 3)} kills d'affilée avec {event_data.get('champion', 'son champion')}! 
        Génère un commentaire enthousiaste et technique (max 2 phrases) qui compare ce play à un moment iconique de l'esport.""",
        
        "objective": f"""Tu es un analyste esport. L'équipe vient de prendre {event_data.get('type', 'un objectif important')}. 
        Commente l'importance stratégique de cet objectif dans le contexte de la partie (max 2 phrases).""",
        
        "bigplay": """Tu es un commentateur hype. Un énorme play vient de se produire! 
        Réagis avec enthousiasme comme un caster professionnel (max 2 phrases)."""
    }
    
    prompt = prompts.get(event_type, prompts["bigplay"])
    comment = await call_ollama(prompt, temperature=0.8)
    
    # Broadcast immédiatement via WebSocket
    await manager.broadcast({
        "type": "urgent_comment",
        "comment": {
            "text": comment,
            "type": event_type,
            "priority": "high",
            "timestamp": datetime.now().isoformat()
        }
    })
    
    return comment

# Endpoints API

@app.get("/")
async def root():
    """Endpoint de base pour vérifier que l'API fonctionne"""
    return {
        "message": "AI Esports Commentator API",
        "version": "2.0",
        "status": "online",
        "endpoints": [
            "/api/health",
            "/api/analyze-stream",
            "/api/game-event",
            "/api/simulate-game",
            "/api/stream-state",
            "/api/comments/{streamer_name}"
        ]
    }

@app.get("/api/health")
async def health_check():
    """Vérifie l'état du serveur"""
    return {
        "status": "ok",
        "llm": "ollama",
        "websocket_clients": len(manager.active_connections),
        "timestamp": datetime.now().isoformat()
    }

@app.post("/api/analyze-stream", response_model=CommentResponse)
async def analyze_stream(context: StreamContext):
    """Analyse le contexte du stream et génère un commentaire"""
    
    # Mettre à jour l'état global
    stream_state.streamer = context.streamerName
    stream_state.game = context.gameName
    
    # Créer le contexte enrichi
    recent_events = "\n".join([
        f"- {e['type']}: {json.dumps(e['data'])}" 
        for e in stream_state.events[-5:]
    ]) if stream_state.events else ""
    
    prompt = f"""Tu es un commentateur esport expert analysant le stream de {context.streamerName} sur {context.gameName}.
    
    Contexte actuel:
    - {context.viewerCount} viewers
    - Titre: {context.streamTitle}
    - KDA actuel: {stream_state.kill_streak}/{stream_state.deaths}/{stream_state.assists}
    {f"Événements récents:\\n{recent_events}" if recent_events else ""}
    
    Génère un commentaire pertinent et contextuel (max 2 phrases). 
    Si des événements récents sont fournis, commente-les. 
    Sinon, fais une observation technique ou une comparaison avec l'esport pro.
    
    Commentaire:"""
    
    comment = await call_ollama(prompt)
    
    # Sauvegarder en base
    save_to_db("comments", {
        "streamer_name": context.streamerName,
        "game": context.gameName,
        "comment": comment,
        "event_type": "periodic"
    })
    
    return CommentResponse(
        success=True,
        comment=comment,
        timestamp=datetime.now().isoformat(),
        context={
            "killStreak": stream_state.kill_streak,
            "recentEvents": len(stream_state.events)
        }
    )

@app.post("/api/game-event")
async def game_event(event: GameEvent):
    """Reçoit et traite un événement de jeu"""
    
    # Ajouter à l'historique
    stream_state.add_event(event.type, event.data)
    
    # Traiter selon le type d'événement
    if event.type == "kill":
        stream_state.kill_streak += 1
        stream_state.last_kill = event.data
        
        # Si killstreak impressionnant, générer un commentaire urgent
        if stream_state.kill_streak >= 3:
            await generate_contextual_comment("killstreak", {
                "streak": stream_state.kill_streak,
                "champion": event.data.get("champion", "Unknown")
            })
    
    elif event.type == "death":
        stream_state.kill_streak = 0
        stream_state.deaths += 1
    
    elif event.type == "assist":
        stream_state.assists += 1
    
    elif event.type == "objective":
        stream_state.objectives.append(event.data)
        await generate_contextual_comment("objective", event.data)
    
    elif event.type == "bigplay":
        await generate_contextual_comment("bigplay", event.data)
    
    elif event.type == "gameStart":
        stream_state.reset()
    
    # Sauvegarder l'événement
    save_to_db("game_events", {
        "streamer_name": stream_state.streamer,
        "event_type": event.type,
        "event_data": event.data
    })
    
    return {"success": True, "message": f"Event {event.type} processed"}

@app.post("/api/simulate-game")
async def simulate_game():
    """Simule un événement de jeu aléatoire"""
    events = [
        {"type": "kill", "data": {"champion": "Zed", "victim": "Ahri"}},
        {"type": "kill", "data": {"champion": "Zed", "victim": "Jinx"}},
        {"type": "kill", "data": {"champion": "Zed", "victim": "Thresh"}},
        {"type": "objective", "data": {"type": "Baron Nashor", "team": "blue"}},
        {"type": "death", "data": {"killer": "LeeSin"}},
        {"type": "assist", "data": {"assisted": "Vayne"}},
        {"type": "bigplay", "data": {"type": "Pentakill"}}
    ]
    
    random_event = random.choice(events)
    
    # Traiter l'événement
    await game_event(GameEvent(**random_event))
    
    return {
        "success": True,
        "event": random_event,
        "message": "Event simulated!"
    }

@app.post("/api/simulate-comment")
async def simulate_comment(context: Dict[str, str]):
    """Mode simulation sans LLM"""
    game_name = context.get("gameName", "default")
    comment = get_fallback_comment(game_name)
    
    return CommentResponse(
        success=True,
        comment=comment,
        timestamp=datetime.now().isoformat(),
        simulated=True
    )

@app.get("/api/stream-state")
async def get_stream_state():
    """Retourne l'état actuel du stream"""
    return {
        "game": stream_state.game,
        "streamer": stream_state.streamer,
        "killStreak": stream_state.kill_streak,
        "deaths": stream_state.deaths,
        "assists": stream_state.assists,
        "kda": f"{stream_state.kill_streak}/{stream_state.deaths}/{stream_state.assists}",
        "objectives": stream_state.objectives,
        "recentEvents": stream_state.events[-5:],
        "totalEvents": len(stream_state.events)
    }

@app.get("/api/comments/{streamer_name}")
async def get_comments(streamer_name: str, limit: int = 10):
    """Récupère l'historique des commentaires d'un streamer"""
    conn = sqlite3.connect('stream_history.db')
    cursor = conn.cursor()
    
    cursor.execute(
        'SELECT * FROM comments WHERE streamer_name = ? ORDER BY timestamp DESC LIMIT ?',
        (streamer_name, limit)
    )
    
    columns = [description[0] for description in cursor.description]
    comments = []
    for row in cursor.fetchall():
        comments.append(dict(zip(columns, row)))
    
    conn.close()
    
    return {"comments": comments}

# WebSocket endpoint
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """Endpoint WebSocket pour communication temps réel"""
    await manager.connect(websocket)
    
    # Envoyer un message de bienvenue
    await websocket.send_json({
        "type": "connected",
        "message": "Welcome to AI Commentator WebSocket",
        "timestamp": datetime.now().isoformat()
    })
    
    try:
        while True:
            # Recevoir et echo les messages (si nécessaire)
            data = await websocket.receive_text()
            logger.info(f"Received: {data}")
            
            # Tu peux traiter les messages ici si besoin
            await websocket.send_json({
                "type": "echo",
                "data": data
            })
    except WebSocketDisconnect:
        manager.disconnect(websocket)
        logger.info("Client disconnected")

# Point d'entrée pour lancer avec uvicorn
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=3000,
        reload=True,
        log_level="info"
    )