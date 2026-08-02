import os
# Force fresh deploy - 02-08-2026
import re
import html
import asyncio
import threading
import sqlite3
import requests
import feedparser
import random
import json
import logging
import time
import subprocess
from datetime import datetime, timedelta
from functools import wraps
from typing import Dict, List, Optional, Tuple
from collections import Counter
from flask import Flask, jsonify, request
from dotenv import load_dotenv
import yt_dlp
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto, InputMediaVideo
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes

# ============================================
# ✅ FIX: Render ke liye ImageIO FFmpeg activation
# ============================================
import imageio
try:
    imageio.plugins.ffmpeg.download()
except:
    pass

# ============================================
# ✅ NEW: AI & Video Generation Imports
# ============================================
import google.generativeai as genai
from gtts import gTTS
from moviepy.editor import VideoFileClip, TextClip, CompositeVideoClip, VideoClip, AudioFileClip
# ============================================

# ============================================
# LOGGING SETUP
# ============================================
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ============================================
# ENVIRONMENT VARIABLES
# ============================================
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
CHANNEL_ID = os.getenv("CHANNEL_ID")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
DB_NAME = os.getenv("DB_NAME", "moviebot.db")
TMDB_API_KEY = os.getenv("TMDB_API_KEY", "")
RAPIDAPI_KEY = os.getenv("RAPIDAPI_KEY", "")
NEWS_API_KEY = os.getenv("NEWS_API_KEY", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")  # Add this in .env
SECRET_ADMIN_PASS = os.getenv("SECRET_ADMIN_PASS", "admin123") # Add this in .env

# ============================================
# ✅ FIX: FLASK APP FOR RENDER
# ============================================
application = Flask(__name__)  # Render requires 'application'

@application.route('/')
def home():
    """Health check for Render"""
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM users")
        users = c.fetchone()[0] or 0
        conn.close()
        return jsonify({
            "status": "running",
            "bot": "Ultimate Viral Bot",
            "version": "4.0",
            "users": users,
            "features": ["movies", "trending", "watchlist", "viral_trends", "ai_short_video"],
            "timestamp": datetime.now().isoformat()
        })
    except:
        return jsonify({
            "status": "running",
            "bot": "Ultimate Viral Bot",
            "version": "4.0",
            "timestamp": datetime.now().isoformat()
        })

@application.route('/health')
def health():
    """Health check endpoint"""
    return jsonify({"status": "healthy", "timestamp": datetime.now().isoformat()})

@application.route('/stats')
def stats():
    """Stats endpoint"""
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM users")
        users = c.fetchone()[0] or 0
        c.execute("SELECT COUNT(*) FROM search_logs")
        searches = c.fetchone()[0] or 0
        conn.close()
        return jsonify({
            "users": users,
            "searches": searches,
            "timestamp": datetime.now().isoformat()
        })
    except:
        return jsonify({"error": "Database error"})

# ============================================
# DATABASE FUNCTIONS (Pura purana jaisa hai)
# ============================================
def init_db():
    """Initialize database with all required tables"""
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        age_verified INTEGER DEFAULT 0,
        preferred_language TEXT DEFAULT 'en',
        preferred_genre TEXT DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        last_active TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        total_searches INTEGER DEFAULT 0,
        total_views INTEGER DEFAULT 0
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS search_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        query TEXT,
        genre_id TEXT,
        content_type TEXT DEFAULT 'movie',
        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS watchlist (
        user_id INTEGER,
        movie_id TEXT,
        movie_title TEXT,
        content_type TEXT DEFAULT 'movie',
        added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, movie_id)
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS trending_cache (
        cache_key TEXT PRIMARY KEY,
        data TEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS user_patterns (
        user_id INTEGER PRIMARY KEY,
        preferred_genres TEXT DEFAULT '',
        preferred_types TEXT DEFAULT '',
        last_18plus_view INTEGER DEFAULT 0,
        avg_rating_preference REAL DEFAULT 5.0,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS genre_searches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        genre_id TEXT,
        genre_name TEXT,
        user_id INTEGER,
        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS viral_content (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        content_type TEXT,
        title TEXT,
        url TEXT,
        thumbnail TEXT,
        source TEXT,
        viral_score INTEGER DEFAULT 0,
        posted INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS daily_trends (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        trend_type TEXT,
        keyword TEXT,
        rank INTEGER,
        viral_score INTEGER,
        date DATE DEFAULT CURRENT_DATE
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS video_cache (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        video_id TEXT UNIQUE,
        title TEXT,
        url TEXT,
        thumbnail TEXT,
        duration INTEGER,
        views INTEGER,
        likes INTEGER,
        fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    conn.commit()
    conn.close()
    logger.info("Database initialized")

def set_age_verified(user_id: int, status: int):
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('INSERT OR REPLACE INTO users (user_id, age_verified, last_active) VALUES (?, ?, CURRENT_TIMESTAMP)', 
                  (user_id, status))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"DB error: {e}")

def is_age_verified(user_id: int) -> bool:
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('SELECT age_verified FROM users WHERE user_id = ?', (user_id,))
        result = c.fetchone()
        conn.close()
        return bool(result and result[0] == 1)
    except:
        return False

def log_search(user_id: int, query: str, genre_id: str = None):
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('INSERT INTO search_logs (user_id, query, genre_id) VALUES (?, ?, ?)', 
                  (user_id, query, genre_id))
        c.execute('UPDATE users SET total_searches = total_searches + 1, last_active = CURRENT_TIMESTAMP WHERE user_id = ?', 
                  (user_id,))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"DB error: {e}")

def get_top_genres(limit: int = 5):
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('''
            SELECT genre_id, genre_name, COUNT(*) as count 
            FROM genre_searches 
            GROUP BY genre_id 
            ORDER BY count DESC 
            LIMIT ?
        ''', (limit,))
        results = c.fetchall()
        conn.close()
        return results if results else []
    except:
        return []

def add_to_watchlist(user_id: int, movie_id: str, movie_title: str = ""):
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('INSERT OR IGNORE INTO watchlist (user_id, movie_id, movie_title) VALUES (?, ?, ?)', 
                  (user_id, movie_id, movie_title))
        conn.commit()
        conn.close()
        return True
    except:
        return False

def get_watchlist(user_id: int):
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('SELECT movie_id, movie_title, added_at FROM watchlist WHERE user_id = ? ORDER BY added_at DESC', 
                  (user_id,))
        results = c.fetchall()
        conn.close()
        return [{"id": r[0], "title": r[1] or r[0], "added_at": r[2]} for r in results]
    except:
        return []

def remove_from_watchlist(user_id: int, movie_id: str):
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('DELETE FROM watchlist WHERE user_id = ? AND movie_id = ?', (user_id, movie_id))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"DB error: {e}")

def get_trending_cache():
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('SELECT data FROM trending_cache WHERE cache_key = "trending" AND updated_at > datetime("now", "-1 hour")')
        result = c.fetchone()
        conn.close()
        return result[0] if result else None
    except:
        return None

def set_trending_cache(data: str):
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('INSERT OR REPLACE INTO trending_cache (cache_key, data, updated_at) VALUES ("trending", ?, CURRENT_TIMESTAMP)', 
                  (data,))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"DB error: {e}")

def update_user_pattern(user_id: int, genres: list, content_type: str, is_adult: bool):
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('SELECT preferred_genres, preferred_types FROM user_patterns WHERE user_id = ?', (user_id,))
        row = c.fetchone()
        if row:
            old_genres = row[0].split(',') if row[0] else []
            old_type = row[1] or 'both'
            new_genres = list(set(old_genres + genres))
            if content_type != old_type:
                content_type = 'both' if (old_type != content_type) else content_type
            last_time = 1 if is_adult else 0
            c.execute('''UPDATE user_patterns SET preferred_genres = ?, preferred_types = ?, last_18plus_view = last_18plus_view + ?, updated_at = CURRENT_TIMESTAMP WHERE user_id = ?''', 
                      (','.join(new_genres), content_type, last_time, user_id))
        else:
            c.execute('''INSERT INTO user_patterns (user_id, preferred_genres, preferred_types, last_18plus_view) VALUES (?, ?, ?, ?)''',
                      (user_id, ','.join(genres), content_type, 1 if is_adult else 0))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Pattern update error: {e}")

def is_user_adult_preferred(user_id: int) -> bool:
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('SELECT last_18plus_view FROM user_patterns WHERE user_id = ?', (user_id,))
        result = c.fetchone()
        conn.close()
        return result and result[0] >= 5
    except:
        return False

def add_trending_tab(tab_name: str, tab_data: dict):
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        cache = c.execute('SELECT data FROM trending_cache WHERE cache_key = "auto_tabs"').fetchone()
        tabs = json.loads(cache[0]) if cache else {}
        tabs[tab_name] = {
            'data': tab_data,
            'last_updated': datetime.now().isoformat(),
            'search_count': tabs.get(tab_name, {}).get('search_count', 0) + 1
        }
        sorted_tabs = dict(sorted(tabs.items(), key=lambda x: x[1]['search_count'], reverse=True)[:10])
        c.execute('INSERT OR REPLACE INTO trending_cache (cache_key, data, updated_at) VALUES ("auto_tabs", ?, CURRENT_TIMESTAMP)', 
                  (json.dumps(sorted_tabs),))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Trending tab error: {e}")

# ============================================
# TMDB API FUNCTIONS (Pura purana logic hai)
# ============================================
TMDB_BASE_URL = "https://api.themoviedb.org/3"
TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p/w500"

_last_api_call = 0
_api_call_lock = threading.Lock()

def _rate_limit():
    global _last_api_call
    with _api_call_lock:
        now = time.time()
        if now - _last_api_call < 0.02:
            time.sleep(0.02 - (now - _last_api_call))
        _last_api_call = time.time()

def _tmdb_request(endpoint: str, params: Dict = None) -> Optional[Dict]:
    if not TMDB_API_KEY:
        logger.error("TMDB_API_KEY not set")
        return None
    _rate_limit()
    url = f"{TMDB_BASE_URL}/{endpoint}"
    params = params or {}
    params["api_key"] = TMDB_API_KEY
    try:
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        return response.json()
    except Exception as e:
        logger.error(f"TMDB API error: {e}")
        return None

def get_trending_movies(time_window: str = "week"):
    try:
        data = _tmdb_request(f"trending/movie/{time_window}")
        if data:
            return data.get("results", [])[:20]
        return []
    except:
        return []

def search_movies(query: str, page: int = 1):
    try:
        data = _tmdb_request("search/movie", {"query": query, "page": page})
        if data:
            return data.get("results", [])
        return []
    except:
        return []

def get_movie_details(movie_id: str):
    try:
        data = _tmdb_request(f"movie/{movie_id}", {"append_to_response": "videos,credits"})
        if data:
            data["rating"] = data.get("vote_average", 0) / 2
            data["genres"] = [{"id": g["id"], "name": g["name"]} for g in data.get("genres", [])]
            data["director"] = next((p["name"] for p in data.get("credits", {}).get("crew", []) 
                                    if p.get("job") == "Director"), "Unknown")
            data["cast"] = [p["name"] for p in data.get("credits", {}).get("cast", [])[:5]]
            return data
        return None
    except:
        return None

def format_movie_msg(details: Dict) -> Tuple[str, str, bool]:
    title = details.get('title', 'Unknown Title')
    year = details.get('release_date', '')[:4] if details.get('release_date') else 'N/A'
    rating = details.get('rating', 0)
    genres = ", ".join([g["name"] for g in details.get('genres', [])])
    overview = details.get('overview', 'No description available.')
    director = details.get('director', 'Unknown')
    cast = ", ".join(details.get('cast', []))
    is_adult = details.get('adult', False)
    poster_url = f"{TMDB_IMAGE_BASE}{details.get('poster_path')}" if details.get('poster_path') else None
    
    msg = f"""🎬 *{title}* ({year})

⭐ *Rating:* {rating:.1f}/5
🎭 *Genres:* {genres}
🎥 *Director:* {director}
👥 *Cast:* {cast[:100]}

📝 *Overview:*
{overview[:300]}...

🔞 *Content:* {'18+' if is_adult else 'PG-13'}
"""
    return msg, poster_url, is_adult

def get_trailer_url(movie_id: str):
    try:
        details = get_movie_details(movie_id)
        if details:
            videos = details.get("videos", {}).get("results", [])
            trailer = next((v for v in videos if v.get("type") == "Trailer"), None)
            if trailer:
                return f"https://www.youtube.com/watch?v={trailer.get('key')}"
        return None
    except:
        return None

def universal_search(query: str, user_id: int = None, page: int = 1) -> List[Dict]:
    results = []
    tv_data = _tmdb_request("search/tv", {"query": query, "page": page})
    if tv_data and tv_data.get("results"):
        for item in tv_data["results"]:
            item["content_type"] = "tv"
            results.append(item)
    movie_data = _tmdb_request("search/movie", {"query": query, "page": page})
    if movie_data and movie_data.get("results"):
        for item in movie_data["results"]:
            item["content_type"] = "movie"
            results.append(item)
    if user_id and not is_user_adult_preferred(user_id):
        results = [r for r in results if not r.get('adult', False)]
    if results and user_id:
        tab_name = query[:30]
        tab_data = {
            'type': 'search',
            'results_preview': [{'title': r.get('title', r.get('name', 'Unknown')), 'id': r['id']} for r in results[:5]]
        }
        add_trending_tab(tab_name, tab_data)
    return results

# ============================================
# VIRAL FUNCTIONS (Pura purana logic hai)
# ============================================
class ViralTrendsFetcher:
    @staticmethod
    def get_google_trends():
        try:
            from pytrends.request import TrendReq
            pytrends = TrendReq(hl='en-US', tz=360)
            df = pytrends.trending_searches(pn='india')
            return df[0].tolist()[:20]
        except Exception as e:
            logger.error(f"Google Trends error: {e}")
            return ["Ullu Web Series", "Mirzapur 3", "Bollywood", "Cricket", "IPL", "Stree 2", "Kalki 2898 AD"]

    @staticmethod
    def get_twitter_trends():
        try:
            if not RAPIDAPI_KEY:
                return []
            url = "https://twitter-trends.p.rapidapi.com/trends"
            headers = {"X-RapidAPI-Key": RAPIDAPI_KEY, "X-RapidAPI-Host": "twitter-trends.p.rapidapi.com"}
            response = requests.get(url, headers=headers, timeout=10)
            data = response.json()
            return [t.get('name', '') for t in data.get('trends', [])[:10]]
        except Exception as e:
            logger.error(f"Twitter Trends error: {e}")
            return []

    @staticmethod
    def get_youtube_trends():
        try:
            url = "https://www.youtube.com/feeds/videos.xml?gl=IN&hl=en"
            response = requests.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=10)
            feed = feedparser.parse(response.content)
            return [entry.title for entry in feed.entries[:5]]
        except Exception as e:
            logger.error(f"YouTube Trends error: {e}")
            return []

    @staticmethod
    def get_news_trends():
        try:
            if not NEWS_API_KEY:
                return []
            url = f"https://newsapi.org/v2/top-headlines?country=in&apiKey={NEWS_API_KEY}"
            response = requests.get(url, timeout=10)
            data = response.json()
            return [a.get('title', '') for a in data.get('articles', [])[:5]]
        except Exception as e:
            logger.error(f"News Trends error: {e}")
            return []

    @staticmethod
    def get_all_trends():
        cache_key = "viral_trends_complete"
        try:
            conn = sqlite3.connect(DB_NAME)
            c = conn.cursor()
            c.execute('SELECT data FROM trending_cache WHERE cache_key = ? AND updated_at > datetime("now", "-15 minutes")', 
                      (cache_key,))
            cache = c.fetchone()
            conn.close()
            if cache:
                return json.loads(cache[0])
        except:
            pass

        all_trends = []
        all_trends.extend(ViralTrendsFetcher.get_google_trends())
        all_trends.extend(ViralTrendsFetcher.get_twitter_trends())
        all_trends.extend(ViralTrendsFetcher.get_youtube_trends())
        all_trends.extend(ViralTrendsFetcher.get_news_trends())
        
        clean_trends = []
        for trend in all_trends:
            if trend and len(trend) > 3:
                clean_trends.append(trend)
        
        clean_trends = list(set(clean_trends))
        try:
            conn = sqlite3.connect(DB_NAME)
            c = conn.cursor()
            c.execute('INSERT OR REPLACE INTO trending_cache (cache_key, data, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP)', 
                      (cache_key, json.dumps(clean_trends)))
            conn.commit()
            conn.close()
        except:
            pass
        return clean_trends

# ============================================
# ✅ NEW FEATURE: AUTO-ADAPTIVE SMART SEARCH (User ki history dekhega)
# ============================================
def auto_adaptive_search(query: str, user_id: int):
    # Pehle normal search karo
    results = universal_search(query, user_id)
    
    # Agar kuch nahi mila, toh user ki history check karo
    if not results:
        try:
            conn = sqlite3.connect(DB_NAME)
            c = conn.cursor()
            # User ne pehle kis genre ki movies search ki thi?
            c.execute('''
                SELECT genre_id, COUNT(*) 
                FROM search_logs 
                WHERE user_id = ? AND genre_id IS NOT NULL 
                GROUP BY genre_id 
                ORDER BY COUNT(*) DESC 
                LIMIT 1
            ''', (user_id,))
            fav_genre = c.fetchone()
            conn.close()

            if fav_genre:
                # User ka favorite genre mil gaya, ab us genre ki trending movies dikhao
                fallback_results = get_trending_movies("week")
                # Filter karo sirf unki pasand ke genre wali
                filtered = [m for m in fallback_results if fav_genre[0] in [str(g) for g in m.get('genre_ids', [])]]
                results = filtered[:10] # 10 results dikhao
        except:
            pass

    # Agar phir bhi kuch nahi mila, toh bas normal trending dikha do
    if not results:
        results = get_trending_movies("week")[:10]
        
    return results

# ============================================
# ✅ NEW FEATURE: AI SHORT VIDEO GENERATOR
# ============================================
async def generate_ai_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text.replace("/aivideo", "").strip()

    if not text:
        await update.message.reply_text("⚠️ Usage: `/aivideo Beautiful sunset in mountains`")
        return

    wait_msg = await update.message.reply_text("🎬 Generating your AI video... Please wait (May take 20-30 seconds)")

    try:
        # 1. AI se Text generate karo (Gemini)
        genai.configure(api_key=GEMINI_API_KEY)
        model = genai.GenerativeModel('gemini-pro')
        response = model.generate_content(f"Write a short, poetic 2-sentence description for a video background about: {text}")
        ai_text = response.text.strip()[:150]

        # 2. gTTS se Audio banao
        tts = gTTS(text=ai_text, lang='en')
        audio_path = f"temp_audio_{user_id}.mp3"
        tts.save(audio_path)

        # 3. moviepy se Video banao
        txt_clip = TextClip(ai_text, fontsize=40, color='white', bg_color='black', size=(1080, 1920), method='caption')
        txt_clip = txt_clip.set_duration(6)  # 6 second ka video

        audio_clip = AudioFileClip(audio_path)
        video_clip = txt_clip.set_audio(audio_clip)

        video_path = f"ai_video_{user_id}.mp4"
        video_clip.write_videofile(video_path, fps=24, codec='libx264', audio_codec='aac')

        # 4. Telegram par send karo
        await wait_msg.delete()
        await update.message.reply_video(video=open(video_path, 'rb'), caption=f"✨ AI Video on: {text}\n\n_{ai_text}_")

        # Saaf safai
        os.remove(audio_path)
        os.remove(video_path)

    except Exception as e:
        await wait_msg.edit_text(f"❌ Error generating video: {str(e)}")
        logger.error(f"AI Video Error: {e}")

# ============================================
# ✅ NEW FEATURE: SECRET ADMIN GATE
# ============================================
async def secret_admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_input = update.message.text.replace("/admin", "").strip()
    
    # Agar sirf /admin command di hai, toh password maangein
    if not user_input:
        await update.message.reply_text("🔒 **Secret Admin Gate Detected!**\nPlease enter the password:\n`/admin YOUR_PASSWORD`", parse_mode='Markdown')
        return
    
    # Password check
    if user_input != SECRET_ADMIN_PASS:
        await update.message.reply_text("❌ **Access Denied!** Incorrect password.")
        return

    # Secret Data fetch karo
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM users")
        total_users = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM search_logs")
        total_searches = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM genre_searches")
        total_genre_searches = c.fetchone()[0]
        conn.close()
        
        msg = f"""
🔓 **SECRET ADMIN ACCESS GRANTED** 🔓

📊 **System Statistics:**
👥 Total Users: {total_users}
🔍 Total Searches: {total_searches}
🎭 Genre Searches: {total_genre_searches}

🚀 Your bot is live and ranking!
"""
        await update.message.reply_text(msg, parse_mode='Markdown')
    except Exception as e:
        await update.message.reply_text(f"❌ Admin Panel Error: {str(e)}")

# ============================================
# BOT COMMAND HANDLERS (Ab ye commands bhi add karo)
# ============================================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    msg = f"""
🤖 *Hello {user.first_name}!*

Welcome to the *Ultimate Viral AI Bot*.

🔥 *Available Super Commands:*
🔍 `/search <movie>` - Search movies & TV shows
📈 `/trending` - Check viral trends
🎥 `/aivideo <topic>` - Create AI Short Video
🎬 `/reels` - Browse viral reels
📺 `/watchlist` - Your saved movies
🔒 `/admin <password>` - Secret Admin Access

🚀 *Built to go Viral!*
"""
    await update.message.reply_text(msg, parse_mode='Markdown')

async def trending_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    trends = ViralTrendsFetcher.get_all_trends()
    msg = "🔥 **Top Trending Topics in India Today:**\n\n"
    for i, t in enumerate(trends[:10], 1):
        msg += f"{i}. #{t.replace(' ', '_')}\n"
    msg += "\n💡 _Type /aivideo <topic> to create a reel on these!_"
    await update.message.reply_text(msg, parse_mode='Markdown')

async def search_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    query = update.message.text.replace("/search", "").strip()
    
    if not query:
        await update.message.reply_text("Please enter a search term. e.g., `/search Batman`", parse_mode='Markdown')
        return

    wait_msg = await update.message.reply_text(f"🔍 Smart searching for: *{query}*...", parse_mode='Markdown')
    
    # ✅ Upgraded search: Adaptive logic use kar raha hai
    results = auto_adaptive_search(query, user_id)
    
    if not results:
        await wait_msg.edit_text("😔 No results found. Try searching a specific movie name.")
        return

    # Save search history
    log_search(user_id, query)

    # Show results
    msg = f"🎯 *Found Top Matches for '{query}':*\n\n"
    keyboard = []
    for i, movie in enumerate(results[:8]):
        title = movie.get('title', 'Unknown')
        year = movie.get('release_date', '')[:4] if movie.get('release_date') else 'N/A'
        msg += f"{i+1}. *{title}* ({year})\n"
        keyboard.append([InlineKeyboardButton(f"📽️ {title}", callback_data=f"detail_{movie['id']}")])

    await wait_msg.delete()
    await update.message.reply_text(msg, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')

async def detail_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    movie_id = query.data.replace("detail_", "")
    details = get_movie_details(movie_id)
    
    if not details:
        await query.edit_message_text("Error fetching details.")
        return

    title = details.get('title')
    desc = details.get('overview', 'No description available.')
    
    msg = f"🎬 *{title}*\n\n📝 {desc[:300]}...\n\n💡 *Quick Suggestions:*\n1. Watch Trailer\n2. Add to List\n3. Create an AI Reel for this!"
    
    keyboard = [
        [InlineKeyboardButton("▶️ Play Trailer", callback_data=f"trailer_{movie_id}"),
         InlineKeyboardButton("🎬 AI Reel", callback_data=f"aireel_{movie_id}")]
    ]
    await query.edit_message_text(msg, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')

# ============================================
# ✅ MAIN EXECUTION
# ============================================
def main():
    init_db()

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("trending", trending_command))
    app.add_handler(CommandHandler("search", search_command))
    app.add_handler(CommandHandler("aivideo", generate_ai_video))
    app.add_handler(CommandHandler("admin", secret_admin_panel))
    app.add_handler(CallbackQueryHandler(detail_callback, pattern="detail_"))
    
    logger.info("Ultimate Bot with AI Video & Adaptive Search Started!")
    app.run_polling()

if __name__ == "__main__":
    # ⚡ Render ke liye Port fix (Render usually PORT=10000 ya 8080 deta hai)
    port = int(os.environ.get("PORT", 8080))
    
    # 🚀 Flask server ko thread mein start karo (Bot ke saath parallel mein)
    threading.Thread(target=lambda: application.run(host="0.0.0.0", port=port, debug=False, use_reloader=False), daemon=True).start()
    
    # 🤖 Telegram Bot shuru karo
    main()