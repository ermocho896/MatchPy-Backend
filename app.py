from flask import Flask, request, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import os

# --- Configurazione ---
app = Flask('MatchPy_Backend')
DATABASE = 'matchpy.db'

# --- 1. Funzioni di Database ---

def get_db():
    """Connette e restituisce la connessione al database."""
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row  # Permette di accedere alle colonne per nome
    return conn

def init_db():
    """Inizializza lo schema del database se non esiste."""
    if not os.path.exists(DATABASE) or os.path.getsize(DATABASE) == 0:
        with get_db() as conn:
            # Tabella Utenti per login/password
            conn.execute("""
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL
                )
            """)
            # Tabella Profili per i dettagli dell'app di incontri
            conn.execute("""
                CREATE TABLE profiles (
                    user_id INTEGER PRIMARY KEY,
                    description TEXT NOT NULL,
                    photo_url TEXT,
                    FOREIGN KEY (user_id) REFERENCES users (id)
                )
            """)
            # Tabella Likes per il sistema di swipe/match
            conn.execute("""
                CREATE TABLE likes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_source_id INTEGER NOT NULL,
                    user_target_id INTEGER NOT NULL,
                    action TEXT NOT NULL, -- 'like' o 'dislike'
                    UNIQUE(user_source_id, user_target_id),
                    FOREIGN KEY (user_source_id) REFERENCES users (id),
                    FOREIGN KEY (user_target_id) REFERENCES users (id)
                )
            """)
            conn.commit()
            print("Database inizializzato.")

# Inizializza il DB all'avvio
init_db()

# ----------------------------------------------------
# --- 2. Endpoint per la Registrazione e il Login ---
# ----------------------------------------------------

@app.route('/register', methods=['POST'])
def register():
    """Endpoint per la registrazione di un nuovo utente."""
    data = request.get_json()
    username = data.get('username')
    password = data.get('password')

    if not username or not password:
        return jsonify({"message": "Username e password sono obbligatori"}), 400

    # Hashing sicuro della password prima di salvarla
    password_hash = generate_password_hash(password)

    try:
        with get_db() as conn:
            # Inserimento nella tabella users
            cursor = conn.execute(
                "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                (username, password_hash)
            )
            user_id = cursor.lastrowid
            
            # Creazione del profilo di base (Placeholder)
            conn.execute(
                "INSERT INTO profiles (user_id, description, photo_url) VALUES (?, ?, ?)",
                (user_id, f"Ciao! Sono {username}. Aggiorna il tuo profilo!", "placeholder.jpg")
            )
            conn.commit()

        return jsonify({"message": "Registrazione completata!", "user_id": user_id}), 201
    
    except sqlite3.IntegrityError:
        return jsonify({"message": "Username già in uso."}), 409
    except Exception as e:
        return jsonify({"message": f"Errore server: {e}"}), 500


@app.route('/login', methods=['POST'])
def login():
    """Endpoint per il login."""
    data = request.get_json()
    username = data.get('username')
    password = data.get('password')

    if not username or not password:
        return jsonify({"message": "Username e password sono obbligatori"}), 400
    
    with get_db() as conn:
        user = conn.execute(
            "SELECT id, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()

    if user and check_password_hash(user['password_hash'], password):
        return jsonify({"message": "Login riuscito!", "user_id": user['id']}), 200
    else:
        return jsonify({"message": "Credenziali non valide."}), 401


# ----------------------------------------------------
# --- 3. Endpoint per la Gestione del Profilo ---
# ----------------------------------------------------

@app.route('/profile/<int:user_id>', methods=['PUT'])
def update_profile(user_id):
    """Aggiorna la descrizione e la foto del profilo."""
    data = request.get_json()
    description = data.get('description')
    photo_url = data.get('photo_url')

    if not description:
        return jsonify({"message": "La descrizione è obbligatoria"}), 400

    try:
        with get_db() as conn:
            cursor = conn.execute(
                "UPDATE profiles SET description = ?, photo_url = ? WHERE user_id = ?",
                (description, photo_url, user_id)
            )
            if cursor.rowcount == 0:
                 return jsonify({"message": "Utente non trovato o non autorizzato"}), 404

            conn.commit()
            return jsonify({"message": "Profilo aggiornato con successo."}), 200
    except Exception as e:
        return jsonify({"message": f"Errore server: {e}"}), 500
        
@app.route('/profile/<int:user_id>', methods=['GET'])
def get_profile(user_id):
    """Ottiene i dati del profilo di un utente."""
    with get_db() as conn:
        profile = conn.execute(
            """
            SELECT u.username, p.description, p.photo_url
            FROM users u JOIN profiles p ON u.id = p.user_id
            WHERE u.id = ?
            """, (user_id,)
        ).fetchone()
        
    if profile:
        return jsonify(dict(profile)), 200
    else:
        return jsonify({"message": "Profilo non trovato."}), 404


# ----------------------------------------------------
# --- 4. Sistema di Swipe e Match ---
# ----------------------------------------------------

def check_for_match(user_source_id, user_target_id):
    """Controlla se c'è un match (like reciproco)."""
    with get_db() as conn:
        # 1. Controlla se il TARGET ha messo 'like' alla SOURCE
        target_liked_source = conn.execute(
            """
            SELECT 1 FROM likes 
            WHERE user_source_id = ? AND user_target_id = ? AND action = 'like'
            """, (user_target_id, user_source_id)
        ).fetchone()
        
        return bool(target_liked_source)

@app.route('/swipe', methods=['POST'])
def swipe():
    """Gestisce l'azione di 'swipe' (like/dislike) e verifica il match."""
    data = request.get_json()
    user_source_id = data.get('source_id') 
    user_target_id = data.get('target_id') 
    action = data.get('action')           

    if not all([user_source_id, user_target_id, action]):
        return jsonify({"message": "Dati mancanti per lo swipe"}), 400
    
    if action not in ['like', 'dislike']:
        return jsonify({"message": "Azione non valida. Usa 'like' o 'dislike'"}), 400
    
    # Previene lo swipe su sé stessi
    if user_source_id == user_target_id:
        return jsonify({"message": "Non puoi swipare su te stesso!"}), 400
        
    try:
        with get_db() as conn:
            # Inserisce o aggiorna l'azione di like/dislike
            # Rimpiazza l'azione precedente se già esiste (es. se prima era 'dislike' e ora è 'like')
            conn.execute(
                """
                INSERT OR REPLACE INTO likes (user_source_id, user_target_id, action) 
                VALUES (?, ?, ?)
                """, (user_source_id, user_target_id, action)
            )
            conn.commit()

        if action == 'like':
            if check_for_match(user_source_id, user_target_id):
                # Match trovato!
                return jsonify({"message": "È un MATCH!", "match_status": "MATCH", "user_matched": user_target_id}), 200
            else:
                return jsonify({"message": "Like inviato. In attesa di Match.", "match_status": "PENDING"}), 200
        else:
            return jsonify({"message": "Dislike registrato."}), 200
            
    except Exception as e:
        return jsonify({"message": f"Errore nell'azione di swipe: {e}"}), 500


# ----------------------------------------------------
# --- Esecuzione dell'App ---
# ----------------------------------------------------

if __name__ == '__main__':
    print("\n\n#################################################")
    print("## MATCHPY BACKEND API AVVIATO ##")
    print("#################################################")
    print("Per testare usa un client API (Postman) o un frontend.")
    print("Endpoint principale: http://127.0.0.1:5000")
    print("#################################################\n")
    
    # L'app viene eseguita in modalità debug, utile per lo sviluppo
    app.run(debug=True)