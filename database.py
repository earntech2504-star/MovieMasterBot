import sqlite3
from datetime import datetime, timedelta
import os
from dotenv import load_dotenv

load_dotenv()
DB_NAME = os.getenv("DB_NAME", "moviebot.db")

def init_db():
    try:
        con = sqlite3.connect(DB_NAME)
        cur = con.cursor()

        cur.execute('''CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            age_verified INTEGER DEFAULT 0,
            lang TEXT DEFAULT 'hi',
            created_at TEXT)''')

        cur.execute('''CREATE TABLE IF NOT EXISTS search_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            query TEXT,
            genre_id INTEGER,
            timestamp TEXT)''')

        cur.execute('''CREATE TABLE IF NOT EXISTS trending_cache (
            id INTEGER PRIMARY KEY,
            data TEXT,
            updated_at TEXT)''')

        cur.execute('''CREATE TABLE IF NOT EXISTS genre_trends (
            genre_id INTEGER PRIMARY KEY,
            genre_name TEXT,
            search_count INTEGER DEFAULT 0,
            updated_at TEXT)''')

        # Watchlist टेबल नई एड की है
        cur.execute('''CREATE TABLE IF NOT EXISTS watchlist (
            user_id INTEGER,
            movie_id INTEGER,
            added_at TEXT,
            PRIMARY KEY (user_id, movie_id))''')

        con.commit()
        con.close()
    except Exception as e:
        print(f"DB Init Error: {e}")

def set_age_verified(user_id, status=1):
    try:
        con = sqlite3.connect(DB_NAME)
        cur = con.cursor()
        cur.execute("INSERT OR REPLACE INTO users (user_id, age_verified, created_at) VALUES (?,?,?)",
                    (user_id, status, datetime.now().isoformat()))
        con.commit()
        con.close()
        return True
    except:
        return False

def is_age_verified(user_id):
    try:
        con = sqlite3.connect(DB_NAME)
        cur = con.cursor()
        cur.execute("SELECT age_verified FROM users WHERE user_id=?", (user_id,))
        result = cur.fetchone()
        con.close()
        return result and result[0] == 1
    except:
        return False

def log_search(user_id, query, genre_id=None):
    try:
        con = sqlite3.connect(DB_NAME)
        cur = con.cursor()
        cur.execute("INSERT INTO search_logs (user_id, query, genre_id, timestamp) VALUES (?,?,?,?)",
                    (user_id, query, genre_id, datetime.now().isoformat()))
        if genre_id:
            cur.execute("INSERT INTO genre_trends (genre_id, search_count, updated_at) VALUES (?, 1,?) ON CONFLICT(genre_id) DO UPDATE SET search_count=search_count+1, updated_at=?",
                        (genre_id, datetime.now().isoformat(), datetime.now().isoformat()))
        con.commit()
        con.close()
    except Exception as e:
        print(f"Log Error: {e}")

def get_trending_cache():
    try:
        con = sqlite3.connect(DB_NAME)
        cur = con.cursor()
        cur.execute("SELECT data, updated_at FROM trending_cache WHERE id=1")
        result = cur.fetchone()
        con.close()
        if result:
            updated = datetime.fromisoformat(result[1])
            if datetime.now() - updated < timedelta(hours=6):
                return result[0]
        return None
    except:
        return None

def set_trending_cache(data):
    try:
        con = sqlite3.connect(DB_NAME)
        cur = con.cursor()
        cur.execute("INSERT OR REPLACE INTO trending_cache (id, data, updated_at) VALUES (1,?,?)",
                    (data, datetime.now().isoformat()))
        con.commit()
        con.close()
    except Exception as e:
        print(f"Cache Error: {e}")

def get_top_genres(limit=5):
    try:
        con = sqlite3.connect(DB_NAME)
        cur = con.cursor()
        cur.execute("SELECT genre_id, genre_name FROM genre_trends ORDER BY search_count DESC LIMIT?", (limit,))
        result = cur.fetchall()
        con.close()
        return result
    except:
        return []

# ========== WATCHLIST के नए फंक्शन ==========

def add_to_watchlist(user_id, movie_id):
    try:
        con = sqlite3.connect(DB_NAME)
        cur = con.cursor()
        cur.execute("INSERT OR IGNORE INTO watchlist (user_id, movie_id, added_at) VALUES (?,?,?)",
                    (user_id, movie_id, datetime.now().isoformat()))
        con.commit()
        con.close()
        return True
    except Exception as e:
        print(f"Watchlist Add Error: {e}")
        return False

def get_watchlist(user_id):
    try:
        con = sqlite3.connect(DB_NAME)
        cur = con.cursor()
        cur.execute("SELECT movie_id FROM watchlist WHERE user_id =? ORDER BY added_at DESC", (user_id,))
        movie_ids = [row[0] for row in cur.fetchall()]
        con.close()
        return movie_ids
    except Exception as e:
        print(f"Watchlist Get Error: {e}")
        return []

def remove_from_watchlist(user_id, movie_id):
    try:
        con = sqlite3.connect(DB_NAME)
        cur = con.cursor()
        cur.execute("DELETE FROM watchlist WHERE user_id =? AND movie_id =?", (user_id, movie_id))
        con.commit()
        con.close()
        return True
    except Exception as e:
        print(f"Watchlist Remove Error: {e}")
        return False

def is_in_watchlist(user_id, movie_id):
    try:
        con = sqlite3.connect(DB_NAME)
        cur = con.cursor()
        cur.execute("SELECT 1 FROM watchlist WHERE user_id =? AND movie_id =?", (user_id, movie_id))
        result = cur.fetchone()
        con.close()
        return result is not None
    except:
        return False