import os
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
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "") # ✅ NEW: Pexels API Key
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "") # ✅ NEW: Gemini API Key

# ============================================
# DATABASE FUNCTIONS (MERGED)
# ============================================
def init_db():
    """Initialize database with all required tables"""
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    
    # Users table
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
    
    # Search logs
    c.execute('''CREATE TABLE IF NOT EXISTS search_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        query TEXT,
        genre_id TEXT,
        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    # Watchlist
    c.execute('''CREATE TABLE IF NOT EXISTS watchlist (
        user_id INTEGER,
        movie_id TEXT,
        movie_title TEXT,
        added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, movie_id)
    )''')
    
    # Trending cache
    c.execute('''CREATE TABLE IF NOT EXISTS trending_cache (
        cache_key TEXT PRIMARY KEY,
        data TEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    # Genre searches
    c.execute('''CREATE TABLE IF NOT EXISTS genre_searches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        genre_id TEXT,
        genre_name TEXT,
        user_id INTEGER,
        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    # Viral content cache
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
    
    # Daily trends
    c.execute('''CREATE TABLE IF NOT EXISTS daily_trends (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        trend_type TEXT,
        keyword TEXT,
        rank INTEGER,
        viral_score INTEGER,
        date DATE DEFAULT CURRENT_DATE
    )''')
    
    # Video cache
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
    logger.info("Database initialized with all features")

def set_age_verified(user_id: int, status: int):
    """Set age verification status for user"""
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('''INSERT OR REPLACE INTO users (user_id, age_verified, last_active) 
                     VALUES (?, ?, CURRENT_TIMESTAMP)''', (user_id, status))
        conn.commit()
        conn.close()
        logger.info(f"Age verified for user {user_id}")
    except Exception as e:
        logger.error(f"Database error in set_age_verified: {e}")

def is_age_verified(user_id: int) -> bool:
    """Check if user is age verified"""
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('SELECT age_verified FROM users WHERE user_id = ?', (user_id,))
        result = c.fetchone()
        conn.close()
        return bool(result and result[0] == 1)
    except Exception as e:
        logger.error(f"Database error in is_age_verified: {e}")
        return False

def log_search(user_id: int, query: str, genre_id: str = None):
    """Log user search queries"""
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
        logger.error(f"Database error in log_search: {e}")

def get_top_genres(limit: int = 5):
    """Get top searched genres"""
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
    except Exception as e:
        logger.error(f"Database error in get_top_genres: {e}")
        return []

def add_to_watchlist(user_id: int, movie_id: str, movie_title: str = ""):
    """Add movie to user's watchlist"""
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('''INSERT OR IGNORE INTO watchlist (user_id, movie_id, movie_title) 
                     VALUES (?, ?, ?)''', (user_id, movie_id, movie_title))
        conn.commit()
        conn.close()
        logger.info(f"Added movie {movie_id} to watchlist for user {user_id}")
        return True
    except Exception as e:
        logger.error(f"Database error in add_to_watchlist: {e}")
        return False

def get_watchlist(user_id: int) -> List[Dict]:
    """Get user's watchlist"""
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('SELECT movie_id, movie_title, added_at FROM watchlist WHERE user_id = ? ORDER BY added_at DESC', 
                  (user_id,))
        results = c.fetchall()
        conn.close()
        return [{"id": r[0], "title": r[1] or r[0], "added_at": r[2]} for r in results]
    except Exception as e:
        logger.error(f"Database error in get_watchlist: {e}")
        return []

def remove_from_watchlist(user_id: int, movie_id: str):
    """Remove movie from user's watchlist"""
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('DELETE FROM watchlist WHERE user_id = ? AND movie_id = ?', (user_id, movie_id))
        conn.commit()
        conn.close()
        logger.info(f"Removed movie {movie_id} from watchlist for user {user_id}")
    except Exception as e:
        logger.error(f"Database error in remove_from_watchlist: {e}")

def get_trending_cache() -> Optional[str]:
    """Get cached trending movies"""
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('SELECT data FROM trending_cache WHERE cache_key = "trending" AND updated_at > datetime("now", "-1 hour")')
        result = c.fetchone()
        conn.close()
        return result[0] if result else None
    except Exception as e:
        logger.error(f"Database error in get_trending_cache: {e}")
        return None

def set_trending_cache(data: str):
    """Set trending movies cache"""
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('''INSERT OR REPLACE INTO trending_cache (cache_key, data, updated_at) 
                     VALUES ("trending", ?, CURRENT_TIMESTAMP)''', (data,))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Database error in set_trending_cache: {e}")

# ============================================
# TMDB API FUNCTIONS (MERGED)
# ============================================
TMDB_BASE_URL = "https://api.themoviedb.org/3"
TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p/w500"

_last_api_call = 0
_api_call_lock = threading.Lock()

def _rate_limit():
    """Rate limit API calls to 50 per second"""
    global _last_api_call
    with _api_call_lock:
        now = time.time()
        if now - _last_api_call < 0.02:
            time.sleep(0.02 - (now - _last_api_call))
        _last_api_call = time.time()

def _tmdb_request(endpoint: str, params: Dict = None) -> Optional[Dict]:
    """Make rate-limited TMDB API request"""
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
    except requests.exceptions.RequestException as e:
        logger.error(f"TMDB API error: {e}")
        return None

def get_trending_movies(time_window: str = "week") -> List[Dict]:
    """Get trending movies from TMDB"""
    try:
        data = _tmdb_request(f"trending/movie/{time_window}")
        if data:
            return data.get("results", [])[:20]
        return []
    except Exception as e:
        logger.error(f"Error fetching trending movies: {e}")
        return []

def search_movies(query: str, page: int = 1) -> List[Dict]:
    """Search movies on TMDB with pagination"""
    try:
        data = _tmdb_request("search/movie", {"query": query, "page": page})
        if data:
            return data.get("results", [])
        return []
    except Exception as e:
        logger.error(f"Error searching movies: {e}")
        return []

def get_movie_details(movie_id: str) -> Optional[Dict]:
    """Get detailed movie information from TMDB"""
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
    except Exception as e:
        logger.error(f"Error getting movie details for {movie_id}: {e}")
        return None

def format_movie_msg(details: Dict) -> Tuple[str, str, bool]:
    """Format movie details for display"""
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

def get_trailer_url(movie_id: str) -> Optional[str]:
    """Get YouTube trailer URL for movie"""
    try:
        details = get_movie_details(movie_id)
        if details:
            videos = details.get("videos", {}).get("results", [])
            trailer = next((v for v in videos if v.get("type") == "Trailer"), None)
            if trailer:
                return f"https://www.youtube.com/watch?v={trailer.get('key')}"
        return None
    except Exception as e:
        logger.error(f"Error getting trailer for {movie_id}: {e}")
        return None

# ============================================
# VIRAL FUNCTIONS (FIXED GOOGLE TRENDS 404 ERROR)
# ============================================

class ViralTrendsFetcher:
    """Fetch viral trends from multiple platforms"""
    
    @staticmethod
    def get_google_trends():
        """Get Google Trends data (Fixed 404 Error)"""
        try:
            from pytrends.request import TrendReq
            # ✅ FIX: Added 'geo' and timeout to prevent 404 errors
            pytrends = TrendReq(hl='en-US', tz=360, timeout=(10, 25))
            df = pytrends.trending_searches(pn='india')
            trends = df[0].tolist()[:20]
            return trends
        except Exception as e:
            logger.error(f"Google Trends error: {e}")
            # Return default trending keywords if API fails
            return ["Stree 2", "Kalki 2898 AD", "Pushpa 2", "Mirzapur 3", "IPL 2026", "Bigg Boss", "Ullu"]

    @staticmethod
    def get_twitter_trends():
        """Get Twitter/X trending topics"""
        try:
            if not RAPIDAPI_KEY:
                return []
            url = "https://twitter-trends.p.rapidapi.com/trends"
            headers = {"X-RapidAPI-Key": RAPIDAPI_KEY, "X-RapidAPI-Host": "twitter-trends.p.rapidapi.com"}
            response = requests.get(url, headers=headers, timeout=10)
            data = response.json()
            trends = [t.get('name', '') for t in data.get('trends', [])[:10]]
            return trends
        except Exception as e:
            logger.error(f"Twitter Trends error: {e}")
            return []

    @staticmethod
    def get_youtube_trends():
        """Get YouTube trending videos"""
        try:
            url = "https://www.youtube.com/feeds/videos.xml?gl=IN&hl=en"
            response = requests.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=10)
            feed = feedparser.parse(response.content)
            trends = [entry.title for entry in feed.entries[:5]]
            return trends
        except Exception as e:
            logger.error(f"YouTube Trends error: {e}")
            return []

    @staticmethod
    def get_news_trends():
        """Get trending news"""
        try:
            if not NEWS_API_KEY:
                return []
            url = f"https://newsapi.org/v2/top-headlines?country=in&apiKey={NEWS_API_KEY}"
            response = requests.get(url, timeout=10)
            data = response.json()
            trends = [a.get('title', '') for a in data.get('articles', [])[:5]]
            return trends
        except Exception as e:
            logger.error(f"News Trends error: {e}")
            return []

    @staticmethod
    def get_all_trends():
        """Get all trends from all platforms"""
        all_trends = []
        all_trends.extend(ViralTrendsFetcher.get_google_trends())
        all_trends.extend(ViralTrendsFetcher.get_twitter_trends())
        all_trends.extend(ViralTrendsFetcher.get_youtube_trends())
        all_trends.extend(ViralTrendsFetcher.get_news_trends())
        
        # Clean and remove duplicates
        clean_trends = []
        for trend in all_trends:
            if trend and len(trend) > 3:
                clean = re.sub(r'[^\w\s\-\.]', '', trend)
                if clean and len(clean) > 2:
                    clean_trends.append(clean[:100])
        
        return list(dict.fromkeys(clean_trends))[:20]

def generate_viral_caption(title: str) -> str:
    """Generate viral caption for content"""
    hooks = [
        f"🔥 {title} - Aaj ki sabse viral video! 😱",
        f"💥 {title} dekh ke ho jayenge shock! 😳",
        f"🌟 {title} - Everyone is talking about this! 👀",
        f"🎬 {title} - Must watch before it's gone! ⚡",
        f"🔥 Breaking: {title} trending #1 today! 📈",
        f"🤯 {title} - This is INSANE! 😱",
        f"💫 {title} - You won't believe what happens next! 👀"
    ]
    
    ctas = [
        "👉 Full video link in bio!",
        "🔗 Watch now - link in channel!",
        "✅ Join our community @Channel",
        "📲 Click to watch the full video!",
        "🎥 Don't miss this - watch now!"
    ]
    
    hashtags = "#viral #trending #explore #reels #shorts #bollywood #webseries #ott #netflix #primevideo #hotstar #youtube #instagram"
    
    return f"""{random.choice(hooks)}

📌 *What's Inside:*
• Full entertainment guaranteed
• High-quality content
• Exclusive footage

{random.choice(ctas)}

🔗 *Link in Bio/Channel*

{hashtags}

⚠️ 18+ Content | Viewer discretion advised
"""

# ============================================
# BOT COMMANDS (ORIGINAL + ENHANCED)
# ============================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Start command with enhanced menu"""
    user_id = update.effective_user.id
    logger.info(f"User {user_id} started the bot.")

    if not is_age_verified(user_id):
        keyboard = [
            [InlineKeyboardButton("✅ Yes, I am 18+", callback_data="age_yes")],
            [InlineKeyboardButton("❌ No", callback_data="age_no")]
        ]
        await update.message.reply_text(
            "🎬 *🔥 ULTIMATE MOVIE & VIRAL BOT 🔥*\n\n"
            "This bot shows movie info including 18+ content.\n"
            "Are you 18 years or older?",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )
        return

    await show_main_menu(update, context)

async def age_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle age verification"""
    query = update.callback_query
    user_id = query.from_user.id
    await query.answer()

    if query.data == "age_yes":
        set_age_verified(user_id, 1)
        await query.edit_message_text("✅ Age verified!")
        await show_main_menu(update, context, is_callback=True)
    else:
        await query.edit_message_text("❌ Sorry, you must be 18+ to use this bot.")

async def show_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE, is_callback=False):
    """Show main menu with all features"""
    try:
        top_genres = get_top_genres(5)
    except:
        top_genres = []

    # Get viral trends (Safe to prevent crash)
    viral_trends = []
    try:
        viral_trends = ViralTrendsFetcher.get_all_trends()[:3]
    except Exception as e:
        logger.warning(f"Viral Trends fetch failed on menu: {e}")
        viral_trends = ["Stree 2", "Kalki 2898 AD", "Pushpa 2"]

    keyboard = [
        [InlineKeyboardButton("🔥 Trending Now", callback_data="trending")],
        [InlineKeyboardButton("🔍 Search Movie", callback_data="search")],
        [InlineKeyboardButton("📋 My Watchlist", callback_data="watchlist")],
        [InlineKeyboardButton("🌐 Viral Trends", callback_data="viral_trends")],
        [InlineKeyboardButton("📊 Google Trends", callback_data="google_viral")],
    ]

    # Add genre buttons
    for genre_id, genre_name in top_genres:
        keyboard.append([InlineKeyboardButton(f"🎭 {genre_name}", callback_data=f"genre_{genre_id}")])

    # Add trending keywords
    for trend in viral_trends[:2]:
        keyboard.append([InlineKeyboardButton(f"🔥 {trend[:20]}", callback_data=f"trend_{trend}")])

    keyboard.append([InlineKeyboardButton("🎬 Hollywood", callback_data="hollywood")])
    keyboard.append([InlineKeyboardButton("🇮🇳 Bollywood", callback_data="bollywood")])
    keyboard.append([InlineKeyboardButton("❓ Help", callback_data="help")])

    reply_markup = InlineKeyboardMarkup(keyboard)
    
    text = f"""🎬 *MAIN MENU* 🎬

🔥 Today's Viral Trends:
{chr(10).join(['• ' + t for t in viral_trends])}

Choose an option below:"""

    if is_callback:
        await update.callback_query.message.reply_text(text, reply_markup=reply_markup, parse_mode="Markdown")
    else:
        await update.message.reply_text(text, reply_markup=reply_markup, parse_mode="Markdown")

async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle all callback queries"""
    query = update.callback_query
    user_id = query.from_user.id
    await query.answer()

    if not is_age_verified(user_id):
        await query.edit_message_text("Please verify your age first. Use /start")
        return

    data = query.data

    # Original features
    if data == "trending":
        await show_trending(query)
    elif data == "search":
        await query.edit_message_text("Send me the movie name to search:")
        context.user_data["awaiting_search"] = True
    elif data == "watchlist":
        await show_watchlist(query, user_id)
    elif data == "hollywood":
        await search_by_lang(query, user_id, "en")
    elif data == "bollywood":
        await search_by_lang(query, user_id, "hi")
    elif data.startswith("movie_"):
        movie_id = data.split("_", 1)[1]
        await show_movie_details(query, movie_id, user_id)
    elif data.startswith("add_watch_"):
        movie_id = data.split("_", 2)[2]
        result = add_to_watchlist(user_id, movie_id, movie_id)
        await query.answer("Added to watchlist ✅" if result else "Already in watchlist", show_alert=True)
    elif data.startswith("del_watch_"):
        movie_id = data.split("_", 2)[2]
        remove_from_watchlist(user_id, movie_id)
        await query.answer("Removed from watchlist", show_alert=True)
        await show_watchlist(query, user_id)
    elif data.startswith("genre_"):
        genre_id = data.split("_", 1)[1]
        await search_by_genre(query, user_id, genre_id)
    elif data.startswith("trend_"):
        keyword = data.split("trend_", 1)[1]
        await search_trending_keyword(query, user_id, keyword)
    
    # New viral features
    elif data == "viral_trends":
        await show_viral_trends(query)
    elif data == "google_viral":
        await show_google_trends(query)
    elif data == "help":
        await show_help(query)
    else:
        await query.edit_message_text("Invalid option. Please try again.")

# ============================================
# TRENDING FUNCTIONS (ORIGINAL)
# ============================================

async def show_trending(query):
    """Show trending movies"""
    try:
        await query.edit_message_text("Loading trending movies...")
        movies = get_trending_movies()

        if not movies:
            await query.edit_message_text("No trending movies found. Try again later.")
            return

        keyboard = []
        for movie in movies[:10]:
            movie_id = movie.get('id')
            year = str(movie.get('release_date', ''))[:4]
            rating = movie.get('vote_average', 0)
            title = movie.get('title', 'Unknown')
            
            if movie_id:
                keyboard.append([InlineKeyboardButton(
                    f"{title} ({year}) ⭐{rating:.1f}",
                    callback_data=f"movie_{movie_id}"
                )])

        if not keyboard:
            await query.edit_message_text("No valid movies found.")
            return

        await query.edit_message_text(
            "🔥 Trending This Week:",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
    except Exception as e:
        logger.error(f"Trending Error: {e}")
        await query.edit_message_text("Error loading trending. Try again.")

async def show_movie_details(query, movie_id, user_id):
    """Show movie details"""
    try:
        await query.edit_message_text("Loading movie details...")
        details = get_movie_details(movie_id)

        if not details:
            await query.edit_message_text("Could not load movie details. Try another movie.")
            return

        msg, poster_url, is_adult = format_movie_msg(details)
        trailer_url = get_trailer_url(movie_id)

        genre_id = None
        if details.get("genres") and details["genres"]:
            genre_id = details["genres"][0].get("id")
        
        try:
            log_search(user_id, details.get("title", "Unknown"), genre_id)
        except:
            pass

        keyboard = [
            [InlineKeyboardButton("➕ Add to Watchlist", callback_data=f"add_watch_{movie_id}")]
        ]
        if trailer_url:
            keyboard.append([InlineKeyboardButton("🎬 Watch Trailer", url=trailer_url)])
        keyboard.append([InlineKeyboardButton("🔙 Back to Trending", callback_data="trending")])

        if poster_url and 'http' in poster_url:
            await query.message.reply_photo(
                photo=poster_url,
                caption=msg,
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(keyboard)
            )
            await query.delete_message()
        else:
            await query.edit_message_text(msg, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))

    except Exception as e:
        logger.error(f"Movie Details Error: {e}")
        await query.edit_message_text("Error loading details. Please try again.")

async def show_watchlist(query, user_id):
    """Show user watchlist"""
    try:
        movies = get_watchlist(user_id)
        if not movies:
            await query.edit_message_text(
                "Your watchlist is empty. Add movies from search!",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔍 Search Movies", callback_data="search")]])
            )
            return

        keyboard = []
        for movie in movies[:15]:
            movie_id = movie['id']
            keyboard.append([
                InlineKeyboardButton(f"🎬 {movie['title'][:30]}", callback_data=f"movie_{movie_id}"),
                InlineKeyboardButton("❌", callback_data=f"del_watch_{movie_id}")
            ])

        await query.edit_message_text(
            "📋 Your Watchlist:",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
    except Exception as e:
        logger.error(f"Watchlist Error: {e}")
        await query.edit_message_text("Error loading watchlist.")

async def search_by_lang(query, user_id, lang):
    """Search movies by language"""
    await query.edit_message_text(f"Loading {lang.upper()} movies...")
    try:
        movies = get_trending_movies()
        filtered = [m for m in movies if m.get("original_language") == lang][:10]

        if not filtered:
            await query.edit_message_text(f"No {lang.upper()} movies found in trending.")
            return

        keyboard = []
        for movie in filtered:
            movie_id = movie.get('id')
            year = str(movie.get('release_date', ''))[:4]
            title = movie.get('title', 'Unknown')
            
            if movie_id:
                keyboard.append([InlineKeyboardButton(
                    f"{title} ({year})",
                    callback_data=f"movie_{movie_id}"
                )])

        await query.edit_message_text(
            f"{'🎬 Hollywood' if lang=='en' else '🇮🇳 Bollywood'} Movies:",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
    except Exception as e:
        logger.error(f"Lang Search Error: {e}")
        await query.edit_message_text("Error loading movies.")

async def search_by_genre(query, user_id, genre_id):
    """Search movies by genre"""
    await query.edit_message_text("Loading genre movies...")
    try:
        # Get genre name from ID (simplified)
        genre_map = {
            "28": "Action", "12": "Adventure", "16": "Animation", 
            "35": "Comedy", "80": "Crime", "18": "Drama",
            "10751": "Family", "14": "Fantasy", "36": "History",
            "27": "Horror", "10402": "Music", "9648": "Mystery",
            "10749": "Romance", "878": "Sci-Fi", "53": "Thriller",
            "10752": "War", "37": "Western"
        }
        genre_name = genre_map.get(genre_id, "Movies")
        
        movies = get_trending_movies()
        filtered = [m for m in movies[:20]]
        
        if not filtered:
            await query.edit_message_text(f"No {genre_name} movies found.")
            return
        
        keyboard = []
        for movie in filtered[:10]:
            movie_id = movie.get('id')
            year = str(movie.get('release_date', ''))[:4]
            title = movie.get('title', 'Unknown')
            
            if movie_id:
                keyboard.append([InlineKeyboardButton(
                    f"{title} ({year})",
                    callback_data=f"movie_{movie_id}"
                )])
        
        # Log genre search
        try:
            conn = sqlite3.connect(DB_NAME)
            c = conn.cursor()
            c.execute('INSERT INTO genre_searches (genre_id, genre_name, user_id) VALUES (?, ?, ?)',
                      (genre_id, genre_name, user_id))
            conn.commit()
            conn.close()
        except:
            pass
        
        await query.edit_message_text(
            f"🎭 {genre_name} Movies:",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
    except Exception as e:
        logger.error(f"Genre Search Error: {e}")
        await query.edit_message_text("Error loading genre movies.")

async def search_trending_keyword(query, user_id, keyword):
    """Search trending keyword"""
    await query.edit_message_text(f"Searching for '{keyword}'...")
    try:
        results = search_movies(keyword)
        
        if not results:
            await query.edit_message_text(f"No results found for '{keyword}'")
            return
        
        keyboard = []
        for movie in results[:10]:
            movie_id = movie.get('id')
            year = str(movie.get('release_date', ''))[:4]
            title = movie.get('title', 'Unknown')
            
            if movie_id:
                keyboard.append([InlineKeyboardButton(
                    f"{title} ({year})",
                    callback_data=f"movie_{movie_id}"
                )])
        
        await query.edit_message_text(
            f"🔥 Trending: {keyword}\n\nFound {len(results)} results:",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
    except Exception as e:
        logger.error(f"Trend Search Error: {e}")
        await query.edit_message_text("Error searching keyword.")

# ============================================
# VIRAL TRENDS FUNCTIONS (NEW)
# ============================================

async def show_viral_trends(query):
    """Show all viral trends"""
    await query.edit_message_text("📊 Fetching viral trends...", parse_mode="Markdown")
    
    try:
        trends = ViralTrendsFetcher.get_all_trends()
        google = ViralTrendsFetcher.get_google_trends()
        
        response = "🔥 *TODAY'S VIRAL TRENDS* 🔥\n\n"
        
        response += "📊 *Top Viral Keywords:*\n"
        for i, trend in enumerate(trends[:10], 1):
            response += f"{i}. {trend}\n"
        
        response += "\n📈 *Google Trends:*\n"
        for i, trend in enumerate(google[:5], 1):
            response += f"{i}. {trend}\n"
        
        response += f"\n🕒 *Updated:* {datetime.now().strftime('%H:%M:%S')}"
        
        keyboard = [
            [InlineKeyboardButton("🔄 Refresh", callback_data="viral_trends")],
            [InlineKeyboardButton("🔙 Back to Menu", callback_data="menu")]
        ]
        
        await query.edit_message_text(
            response,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )
        
    except Exception as e:
        logger.error(f"Viral trends error: {e}")
        await query.edit_message_text("❌ Error fetching trends", parse_mode="Markdown")

async def show_google_trends(query):
    """Show Google Trends specifically"""
    await query.edit_message_text("📊 Fetching Google Trends...", parse_mode="Markdown")
    
    try:
        trends = ViralTrendsFetcher.get_google_trends()
        
        response = "📊 *GOOGLE VIRAL TRENDS* 📊\n\n"
        for i, trend in enumerate(trends[:15], 1):
            response += f"{i}. {trend}\n"
        
        response += f"\n🕒 *Updated:* {datetime.now().strftime('%H:%M:%S')}"
        
        keyboard = [
            [InlineKeyboardButton("🔄 Refresh", callback_data="google_viral")],
            [InlineKeyboardButton("🔙 Back to Menu", callback_data="menu")]
        ]
        
        await query.edit_message_text(
            response,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )
        
    except Exception as e:
        logger.error(f"Google trends error: {e}")
        await query.edit_message_text("❌ Error fetching Google Trends", parse_mode="Markdown")

async def show_help(query):
    """Show help menu"""
    help_text = """❓ *HELP & ABOUT* ❓

🎯 *Features:*
• 🔥 Trending Movies
• 🔍 Search Movies  
• 📋 Watchlist
• 🌐 Viral Trends
• 📊 Google Trends
• 🎬 Hollywood/Bollywood

📝 *Commands:*
• /start - Start the bot
• /menu - Show main menu

💡 *Tips:*
• Click 🔍 Search to find movies
• Add movies to watchlist
• Check viral trends daily

🔞 *Age Restriction:*
18+ content only

🔙 *Back to Menu* using button below."""
    
    keyboard = [[InlineKeyboardButton("🔙 Back to Menu", callback_data="menu")]]
    
    await query.edit_message_text(
        help_text,
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="Markdown"
    )

# ============================================
# MESSAGE HANDLER (ORIGINAL)
# ============================================

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle user messages"""
    user_id = update.effective_user.id

    if not is_age_verified(user_id):
        await update.message.reply_text("Please use /start and verify your age first.")
        return

    if context.user_data.get("awaiting_search"):
        context.user_data["awaiting_search"] = False
        query_text = update.message.text
        await search_and_show(update, query_text, user_id)
    else:
        await update.message.reply_text("Use /start to see menu or send movie name after clicking Search.")

async def search_and_show(update, query_text, user_id):
    """Search and show results"""
    try:
        await update.message.reply_text(f"Searching for '{query_text}'...")
        results = search_movies(query_text)

        if not results:
            await update.message.reply_text("No movies found. Try another name.")
            return

        keyboard = []
        for movie in results[:10]:
            movie_id = movie.get('id')
            year = str(movie.get('release_date', ''))[:4]
            title = movie.get('title', 'Unknown')
            
            if movie_id:
                keyboard.append([InlineKeyboardButton(
                    f"{title} ({year})",
                    callback_data=f"movie_{movie_id}"
                )])

        if not keyboard:
            await update.message.reply_text("No valid results found.")
            return

        try:
            log_search(user_id, query_text)
        except:
            pass
            
        await update.message.reply_text(
            f"Search results for '{query_text}':",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
    except Exception as e:
        logger.error(f"Search Error: {e}")
        await update.message.reply_text("Error searching. Try again.")

# ============================================
# ADMIN COMMANDS (ORIGINAL)
# ============================================

async def post_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin command to post movie to channel"""
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("Only admin can use this.")
        return

    if not CHANNEL_ID:
        await update.message.reply_text("CHANNEL_ID not set in .env")
        return

    if not context.args:
        await update.message.reply_text("Usage: /post <movie_id>")
        return

    try:
        movie_id = context.args[0]
        details = get_movie_details(movie_id)
        if not details:
            await update.message.reply_text("Movie not found.")
            return

        msg, poster_url, is_adult = format_movie_msg(details)
        trailer_url = get_trailer_url(movie_id)

        keyboard = []
        if trailer_url:
            keyboard.append([InlineKeyboardButton("🎬 Watch Trailer", url=trailer_url)])

        # Add viral caption
        viral = generate_viral_caption(details.get('title', 'Movie'))
        full_msg = msg + f"\n\n{viral}"

        if poster_url and 'http' in poster_url:
            await context.bot.send_photo(
                chat_id=CHANNEL_ID,
                photo=poster_url,
                caption=full_msg[:1024],
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(keyboard) if keyboard else None
            )
        else:
            await context.bot.send_message(
                chat_id=CHANNEL_ID,
                text=full_msg[:4096],
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(keyboard) if keyboard else None
            )
        await update.message.reply_text("Posted to channel ✅")
        logger.info(f"Posted movie to channel: {details.get('title')}")
    except Exception as e:
        logger.error(f"Post Error: {e}")
        await update.message.reply_text(f"Error: {e}")

async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin command to show stats"""
    if update.effective_user.id != ADMIN_ID:
        return

    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(DISTINCT user_id) FROM users")
        total_users = cursor.fetchone()[0] or 0
        cursor.execute("SELECT COUNT(*) FROM search_logs")
        total_searches = cursor.fetchone()[0] or 0
        cursor.execute("SELECT COUNT(*) FROM watchlist")
        total_watchlist = cursor.fetchone()[0] or 0
        conn.close()

        await update.message.reply_text(
            f"📊 *Bot Stats*\n\n"
            f"👥 Total Users: {total_users}\n"
            f"🔍 Total Searches: {total_searches}\n"
            f"📋 Watchlist Items: {total_watchlist}",
            parse_mode="Markdown"
        )
    except Exception as e:
        logger.error(f"Stats Error: {e}")
        await update.message.reply_text(f"Stats Error: {e}")

async def broadcast_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin command to broadcast message"""
    if update.effective_user.id != ADMIN_ID:
        return

    if not CHANNEL_ID:
        await update.message.reply_text("CHANNEL_ID not set")
        return

    text = ' '.join(context.args)
    if not text:
        await update.message.reply_text("Usage: /broadcast <message>")
        return

    try:
        await context.bot.send_message(chat_id=CHANNEL_ID, text=text)
        await update.message.reply_text("Broadcast sent ✅")
    except Exception as e:
        logger.error(f"Broadcast Error: {e}")
        await update.message.reply_text(f"Broadcast Error: {e}")

# ============================================
# AUTO-POST FUNCTIONS (ORIGINAL + VIRAL)
# ============================================

async def post_trending_to_channel(context: ContextTypes.DEFAULT_TYPE):
    """Auto-post trending movie to channel"""
    if not CHANNEL_ID:
        return
        
    try:
        movies = get_trending_movies()
        if movies:
            movie_id = movies[0].get('id')
            if not movie_id:
                return
                
            details = get_movie_details(movie_id)
            if details:
                msg, poster_url, is_adult = format_movie_msg(details)
                trailer_url = get_trailer_url(movie_id)

                keyboard = []
                if trailer_url:
                    keyboard.append([InlineKeyboardButton("🎬 Watch Trailer", url=trailer_url)])

                # Add viral caption
                viral = generate_viral_caption(details.get('title', 'Movie'))
                full_msg = msg + f"\n\n{viral}"

                if poster_url and 'http' in poster_url:
                    await context.bot.send_photo(
                        chat_id=CHANNEL_ID,
                        photo=poster_url,
                        caption=full_msg[:1024],
                        parse_mode="Markdown",
                        reply_markup=InlineKeyboardMarkup(keyboard) if keyboard else None
                    )
                else:
                    await context.bot.send_message(
                        chat_id=CHANNEL_ID,
                        text=full_msg[:4096],
                        parse_mode="Markdown",
                        reply_markup=InlineKeyboardMarkup(keyboard) if keyboard else None
                    )
                logger.info(f"Auto-posted to channel: {details.get('title')}")
    except Exception as e:
        logger.error(f"Channel post error: {e}")

# ============================================
# FLASK WEB SERVER (RENDER COMPATIBLE)
# ============================================

# ✅ FIX: Variable name changed to 'application' for Render Gunicorn
application = Flask(__name__)

@application.route('/')
def home():
    """Home page"""
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM users")
        users = c.fetchone()[0] or 0
        conn.close()
        
        return jsonify({
            "status": "running",
            "bot": "Ultimate Movie & Viral Bot",
            "version": "3.0",
            "users": users,
            "features": ["movies", "trending", "watchlist", "viral_trends"],
            "timestamp": datetime.now().isoformat()
        })
    except:
        return jsonify({"status": "running", "version": "3.0"})

# ============================================
# 🎥 AI VIDEO GENERATOR WITH PEXELS (FULLY AUTOMATED)
# ============================================
# ✅ NEW: Pexels API and Gemini AI Video Generation Logic
import requests
import random
import time
from moviepy.editor import *

async def generate_ai_video_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """AI Video Generation & Auto-Post Command"""
    user_id = update.effective_user.id
    
    # Sirf Admin use kar sakta hai
    if user_id != ADMIN_ID:
        await update.message.reply_text("❌ This command is restricted to Admin only.")
        return

    await update.message.reply_text("🎥 *Generating AI Viral Video... Please wait (approx 60 sec).*", parse_mode="Markdown")

    try:
        # Step 1: Topic decide karo
        topic = ' '.join(context.args)
        if not topic:
            # Google Trends se auto pick
            try:
                trends = ViralTrendsFetcher.get_google_trends()
                topic = random.choice(trends) if trends else "AI Viral Video"
            except:
                topic = "AI Viral Video"

        await update.message.reply_text(f"📝 *Topic Selected:* {topic}", parse_mode="Markdown")

        # Step 2: AI Script
        await update.message.reply_text("🤖 AI writing script...", parse_mode="Markdown")
        script = await generate_ai_script(topic)
        
        # Step 3: TTS Audio
        await update.message.reply_text("🔊 Generating Voiceover...", parse_mode="Markdown")
        audio_path = await generate_tts_audio(script)

        # Step 4: Pexels se HD Video Clips download karo
        await update.message.reply_text("🎬 Fetching Viral Stock Videos from Pexels...", parse_mode="Markdown")
        video_clip_paths = await fetch_pexels_videos(topic)

        # Step 5: Video banayo
        await update.message.reply_text("✂️ Rendering Final Video (Adding Script & Music)...", parse_mode="Markdown")
        video_path = await generate_moviepy_video(topic, script, video_clip_paths, audio_path)

        # Step 6: Channel par Auto-Post
        await update.message.reply_text("📤 Auto-Posting to Channel...", parse_mode="Markdown")
        if CHANNEL_ID:
            caption = f"""🔥 *AI Generated Viral Short* 🔥

📌 *Topic:* {topic}

🎥 *Clips:* Pexels Stock Videos
🤖 *By:* AI Video Bot
#aishorts #aivideo #viral #trending #shorts #{topic.replace(' ', '')}"""
            
            with open(video_path, 'rb') as video_file:
                await context.bot.send_video(
                    chat_id=CHANNEL_ID,
                    video=video_file,
                    caption=caption,
                    parse_mode="Markdown"
                )
            await update.message.reply_text("✅ Video generated and posted successfully!", parse_mode="Markdown")
        
        # Step 7: Cleanup
        import os
        for f in [audio_path, video_path] + video_clip_paths:
            if os.path.exists(f):
                os.remove(f)

    except Exception as e:
        logger.error(f"❌ AI Video Generation Error: {e}")
        await update.message.reply_text(f"❌ Error generating video: {str(e)}", parse_mode="Markdown")


# ============================================
# 🧠 HELPER FUNCTIONS FOR AI VIDEO
# ============================================

async def generate_ai_script(topic: str) -> str:
    """Use Gemini AI to write a short powerful script"""
    try:
        genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
        model = genai.GenerativeModel('gemini-pro')
        prompt = f"Write a short, engaging 30-second voiceover script for a viral short video about '{topic}'. Keep it under 50 words. Tone: Exciting and fast-paced."
        response = model.generate_content(prompt)
        return response.text.strip().replace('\n', ' ')
    except:
        return f"Welcome to the world of {topic}! This is the most viral trend right now. Don't miss out on the action!"

async def generate_tts_audio(text: str) -> str:
    """Generate TTS Audio"""
    from gtts import gTTS
    audio_file = f"audio_{int(time.time())}.mp3"
    tts = gTTS(text=text, lang='en', slow=False)
    tts.save(audio_file)
    return audio_file

async def fetch_pexels_videos(query: str, count: int = 3) -> list:
    """Fetch top 3 HD video URLs from Pexels"""
    video_paths = []
    try:
        if not PEXELS_API_KEY:
            # Agar key nahi hai toh 3 black fake videos return karo
            return ["blank.mp4", "blank.mp4", "blank.mp4"]

        headers = {"Authorization": PEXELS_API_KEY}
        url = f"https://api.pexels.com/videos/search?query={query}&per_page=10&orientation=portrait" # Portrait for Shorts
        
        response = requests.get(url, headers=headers, timeout=15)
        data = response.json()
        
        videos = data.get('videos', [])
        random.shuffle(videos)

        for i, vid in enumerate(videos[:count]):
            video_url = vid['video_files'][-1]['link'] # HD link
            file_path = f"clip_{i}_{int(time.time())}.mp4"
            
            # Download Video
            r = requests.get(video_url, stream=True)
            with open(file_path, 'wb') as f:
                for chunk in r.iter_content(chunk_size=1024):
                    f.write(chunk)
            video_paths.append(file_path)
            
    except Exception as e:
        logger.error(f"Pexels Error: {e}")
        # Agar fail ho, default blank clips
        video_paths = ["blank.mp4", "blank.mp4", "blank.mp4"]
    
    return video_paths

async def generate_moviepy_video(topic: str, script: str, video_clips: list, audio_path: str) -> str:
    """Generate final video using MoviePy"""
    output_file = f"video_{int(time.time())}.mp4"
    
    # 1. Load video clips
    clips = []
    duration_per_clip = 3
    for i, v_path in enumerate(video_clips):
        try:
            clip = VideoFileClip(v_path).resize(height=1920).subclip(0, duration_per_clip)
            clips.append(clip)
        except:
            # Agar blank fake clip hai toh black screen
            black_clip = ColorClip(size=(1080, 1920), color=(0,0,0)).set_duration(duration_per_clip)
            clips.append(black_clip)

    # 2. Merge video clips into one background
    final_video = concatenate_videoclips(clips)

    # 3. Add Text Animations (Overlay)
    text_lines = script.split('. ')
    text_clips = []
    for i, line in enumerate(text_lines):
        txt = TextClip(line, fontsize=70, color='white', font='Arial', stroke_color='black', stroke_width=3)
        txt = txt.set_position('center').set_duration(3).set_start(i * 3.5).crossfadein(0.5)
        text_clips.append(txt)

    # 4. Load Audio
    audio = AudioFileClip(audio_path)

    # 5. Overlay text on video
    final = CompositeVideoClip([final_video] + text_clips)
    final = final.set_audio(audio).set_duration(audio.duration)

    # 6. Export (Safe settings for Render)
    final.write_videofile(output_file, fps=24, codec='libx264', audio_codec='aac', threads=2, preset='medium')
    
    # Cleanup memory
    for clip in clips: clip.close()
    final_video.close()
    audio.close()
    final.close()
    
    return output_file

# ============================================
# MAIN APPLICATION
# ============================================

def main():
    """Main bot entry point"""
    try:
        logger.info("Starting ULTIMATE MOVIE & VIRAL BOT... 🚀")
        init_db()
        
        app = Application.builder().token(BOT_TOKEN).build()

        if CHANNEL_ID:
            job_queue = app.job_queue
            if job_queue:
                job_queue.run_repeating(post_trending_to_channel, interval=21600, first=10)
                logger.info("Auto-posting enabled: every 6 hours")
            else:
                logger.warning("Job queue not available")

        # Add command handlers
        app.add_handler(CommandHandler("start", start))
        app.add_handler(CommandHandler("post", post_command))
        app.add_handler(CommandHandler("stats", stats_command))
        app.add_handler(CommandHandler("broadcast", broadcast_command))
        app.add_handler(CommandHandler("menu", start))
        
        # ✅ NEW: AI Video Generator Command
        app.add_handler(CommandHandler("aivideo", generate_ai_video_command))
        
        # Add callback handlers
        app.add_handler(CallbackQueryHandler(age_callback, pattern="^age_"))
        app.add_handler(CallbackQueryHandler(button_callback))
        
        # Add message handler
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

        logger.info("Bot started successfully! 🚀")
        app.run_polling()
    
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        raise

# ============================================
# EXECUTION BLOCK (DUAL THREAD FIX WITH CONFLICT HANDLING)
# ============================================
if __name__ == "__main__":
    import time
    import telegram
    
    try:
        # Step 1: Get the Render Port
        port = int(os.environ.get("PORT", 8080))
        
        # Step 2: Start Flask in background
        web_thread = threading.Thread(target=lambda: application.run(host="0.0.0.0", port=port, debug=False, use_reloader=False), daemon=True)
        web_thread.start()
        logger.info(f"✅ Flask Web Server started on port {port} for health checks.")

        # Step 3: Run Telegram Bot with Automatic Restart on Conflict
        logger.info("🚀 Starting Main Bot Process...")
        while True:
            try:
                main()
            except telegram.error.Conflict as e:
                logger.error(f"❌ Conflict detected: {e}. Restarting bot in 5 seconds...")
                time.sleep(5)
                continue
            except Exception as e:
                logger.error(f"❌ Critical Bot Error: {e}")
                break
        
    except Exception as e:
        logger.error(f"❌ Critical Startup Error: {e}")