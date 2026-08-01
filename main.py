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

# ============================================
# DATABASE FUNCTIONS (MERGED + ADVANCED SEO)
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
        content_type TEXT DEFAULT 'movie', # movie ya tv
        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    # Watchlist
    c.execute('''CREATE TABLE IF NOT EXISTS watchlist (
        user_id INTEGER,
        movie_id TEXT,
        movie_title TEXT,
        content_type TEXT DEFAULT 'movie',
        added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, movie_id)
    )''')
    
    # Trending cache (AUTO TABS)
    c.execute('''CREATE TABLE IF NOT EXISTS trending_cache (
        cache_key TEXT PRIMARY KEY,
        data TEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    # User Activity Pattern (For 18+ logic & Recommendations)
    c.execute('''CREATE TABLE IF NOT EXISTS user_patterns (
        user_id INTEGER PRIMARY KEY,
        preferred_genres TEXT DEFAULT '',
        preferred_types TEXT DEFAULT '', # 'movie', 'tv', 'both'
        last_18plus_view INTEGER DEFAULT 0,
        avg_rating_preference REAL DEFAULT 5.0,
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
    logger.info("Database initialized with advanced SEO features")

def update_user_pattern(user_id: int, genres: list, content_type: str, is_adult: bool):
    """Update user's viewing pattern for smart recommendations"""
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('SELECT preferred_genres, preferred_types FROM user_patterns WHERE user_id = ?', (user_id,))
        row = c.fetchone()
        
        if row:
            old_genres = row[0].split(',') if row[0] else []
            old_type = row[1] or 'both'
            
            # Merge genres (remove duplicates)
            new_genres = list(set(old_genres + genres))
            
            # Update type
            if content_type != old_type:
                content_type = 'both' if (old_type != content_type) else content_type
            
            # Update 18+ view time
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
    """Check if user frequently views 18+ content"""
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('SELECT last_18plus_view FROM user_patterns WHERE user_id = ?', (user_id,))
        result = c.fetchone()
        conn.close()
        return result and result[0] >= 5  # 5+ times 18+ view = adult preference
    except Exception as e:
        logger.error(f"Adult preference check error: {e}")
        return False

def add_trending_tab(tab_name: str, tab_data: dict):
    """Auto-add new trending tabs based on user searches"""
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        
        # Get existing tabs
        cache = c.execute('SELECT data FROM trending_cache WHERE cache_key = "auto_tabs"').fetchone()
        tabs = json.loads(cache[0]) if cache else {}
        
        # Add/Update tab
        tabs[tab_name] = {
            'data': tab_data,
            'last_updated': datetime.now().isoformat(),
            'search_count': tabs.get(tab_name, {}).get('search_count', 0) + 1
        }
        
        # Keep only top 10 trending tabs
        sorted_tabs = dict(sorted(tabs.items(), key=lambda x: x[1]['search_count'], reverse=True)[:10])
        
        c.execute('INSERT OR REPLACE INTO trending_cache (cache_key, data, updated_at) VALUES ("auto_tabs", ?, CURRENT_TIMESTAMP)', (json.dumps(sorted_tabs),))
        conn.commit()
        conn.close()
        logger.info(f"Auto-added trending tab: {tab_name}")
    except Exception as e:
        logger.error(f"Trending tab error: {e}")

# ============================================
# TMDB API FUNCTIONS (ADVANCED SEARCH)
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

# ============================================
# 🔥 ADVANCED UNIVERSAL SEARCH (Movies + TV + Viral)
# ============================================
def universal_search(query: str, user_id: int = None, page: int = 1) -> List[Dict]:
    """Search Movies, TV Shows, and Viral Content together"""
    results = []
    
    # 1. Search TV Shows (Web Series)
    tv_data = _tmdb_request("search/tv", {"query": query, "page": page})
    if tv_data and tv_data.get("results"):
        for item in tv_data["results"]:
            item["content_type"] = "tv"
            results.append(item)
    
    # 2. Search Movies
    movie_data = _tmdb_request("search/movie", {"query": query, "page": page})
    if movie_data and movie_data.get("results"):
        for item in movie_data["results"]:
            item["content_type"] = "movie"
            results.append(item)
    
    # 3. If user ID provided, check preferences (18+ filter)
    if user_id and not is_user_adult_preferred(user_id):
        results = [r for r in results if not r.get('adult', False)]
    
    # 4. Auto-add to trending tabs if it's a popular search
    if results and user_id:
        tab_name = query[:30]  # First 30 chars as tab name
        tab_data = {
            'type': 'search',
            'results_preview': [{'title': r.get('title', r.get('name', 'Unknown')), 'id': r['id']} for r in results[:5]]
        }
        add_trending_tab(tab_name, tab_data)
    
    return results

# ============================================
# VIRAL FUNCTIONS (Smart + Auto Add Tabs)
# ============================================
class ViralTrendsFetcher:
    @staticmethod
    def get_google_trends():
        try:
            from pytrends.request import TrendReq
            pytrends = TrendReq(hl='en-US', tz=360)
            df = pytrends.trending_searches(pn='india')
            trends = df[0].tolist()[:20]
            return trends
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
            trends = [t.get('name', '') for t in data.get('trends', [])[:10]]
            return trends
        except Exception as e:
            logger.error(f"Twitter Trends error: {e}")
            return []

    @staticmethod
    def get_youtube_trends():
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
        cache_key = "viral_trends_complete"
        try:
            conn = sqlite3.connect(DB_NAME)
            c = conn.cursor()
            c.execute('SELECT data FROM trending_cache WHERE cache_key = ? AND updated_at > datetime("now", "-15 minutes")', (cache_key,))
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
                clean = re.sub(r'[^\w\s\-\.]', '', trend)
                if clean and len(clean) > 2:
                    clean_trends.append(clean[:100])
        
        final_trends = list(dict.fromkeys(clean_trends))[:25]  # Increased to 25 for more tabs
        
        # Auto-add top 5 trends as trending tabs (SEO)
        for trend in final_trends[:5]:
            auto_tab_data = {'type': 'viral', 'keyword': trend}
            add_trending_tab(f"🌐 {trend[:20]}", auto_tab_data)

        try:
            conn = sqlite3.connect(DB_NAME)
            c = conn.cursor()
            c.execute('INSERT OR REPLACE INTO trending_cache (cache_key, data, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP)', (cache_key, json.dumps(final_trends)))
            conn.commit()
            conn.close()
        except:
            pass

        return final_trends

    @staticmethod
    def get_user_personalized_trends(user_id: int):
        """Get trends based on user's search history"""
        try:
            conn = sqlite3.connect(DB_NAME)
            c = conn.cursor()
            c.execute('''
                SELECT query, COUNT(*) as count FROM search_logs 
                WHERE user_id = ? AND timestamp > datetime("now", "-7 days")
                GROUP BY query ORDER BY count DESC LIMIT 5
            ''', (user_id,))
            user_searches = [row[0] for row in c.fetchall()]
            conn.close()
            
            if user_searches:
                return user_searches[:3]  # Top 3 user searches
            return []
        except:
            return []

# ============================================
# 📽️ SECRET AI SHORT VIDEO GENERATOR (ADMIN ONLY)
# ============================================
def create_free_ai_short_video(topic: str):
    try:
        from gtts import gTTS
        from moviepy.editor import *
        
        pexels_api_key = "563492ad6f91700001000001742bf402115f44fe844dc2a7dbf55b75"
        search_url = f"https://api.pexels.com/videos/search?query={topic}&per_page=1&orientation=portrait"
        headers = {"Authorization": pexels_api_key}
        response = requests.get(search_url, headers=headers)
        data = response.json()
        
        if data['videos']:
            video_url = data['videos'][0]['video_files'][0]['link']
            video_response = requests.get(video_url)
            with open("source_video.mp4", "wb") as f:
                f.write(video_response.content)
        else:
            clip = VideoClip(make_frame=lambda t: [0, 0, 0], duration=10)
            clip.write_videofile("source_video.mp4", fps=24)

        tts_text = f"Today's trending topic is {topic}. Stay tuned!"
        tts = gTTS(text=tts_text, lang='hi')
        tts.save("voiceover.mp3")

        video_clip = VideoFileClip("source_video.mp4").subclip(0, 15)
        text_clip = TextClip(f"🔥 {topic.upper()} 🔥\n🇮🇳 Lucknow Ki Baat", fontsize=70, color='white', font='Arial-Bold', stroke_color='black', stroke_width=3)
        text_clip = text_clip.set_position('center').set_duration(15)
        
        final_video = CompositeVideoClip([video_clip, text_clip])
        final_video.write_videofile("generated_short.mp4", fps=24)
        return "generated_short.mp4"
    except Exception as e:
        logger.error(f"AI Video Error: {e}")
        return None

# ============================================
# 🤖 AUTO-POST SCHEDULER (SEO + VIRAL)
# ============================================
async def post_trending_to_channel(context: ContextTypes.DEFAULT_TYPE):
    """Auto-post trending video to channel every 6 hours"""
    try:
        logger.info("🔄 Auto-post job started...")
        trends = ViralTrendsFetcher.get_all_trends()
        if not trends:
            logger.warning("No trends found for auto-post.")
            return
        
        topic = trends[0]
        video_path = create_free_ai_short_video(topic)
        
        if video_path and CHANNEL_ID:
            with open(video_path, 'rb') as video_file:
                await context.bot.send_video(
                    chat_id=CHANNEL_ID,
                    video=video_file,
                    caption=f"🔥 *Daily Trending AI Short*\n\nTopic: {topic}\n\n🇮🇳 Lucknow Ki Baat\n\n👉 Join: @YourBotUsername", # SEO Link
                    parse_mode="Markdown"
                )
            logger.info(f"✅ Auto-post successful: {topic}")
            if os.path.exists(video_path):
                os.remove(video_path)
    except Exception as e:
        logger.error(f"Auto-post error: {e}")

# ============================================
# BOT COMMANDS (ADVANCED SEO + PERSONALIZED)
# ============================================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not is_age_verified(user_id):
        keyboard = [
            [InlineKeyboardButton("✅ Yes, I am 18+", callback_data="age_yes")],
            [InlineKeyboardButton("❌ No", callback_data="age_no")]
        ]
        await update.message.reply_text(
            "🎬 *🔥 ULTIMATE MOVIE & VIRAL BOT 🔥*\n\n"
            "Search any Movie, Web Series, or Viral Content!\n"
            "Are you 18 years or older?",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )
        return
    await show_main_menu(update, context)

async def age_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data == "age_yes":
        set_age_verified(query.from_user.id, 1)
        await query.edit_message_text("✅ Age verified!")
        await show_main_menu(update, context, is_callback=True)
    else:
        await query.edit_message_text("❌ Sorry, you must be 18+ to use this bot.")

async def show_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE, is_callback=False):
    try:
        top_genres = get_top_genres(5)
    except:
        top_genres = []
    
    # Get global trends
    viral_trends = ViralTrendsFetcher.get_all_trends()[:3]
    
    # Get personalized trends for user
    user_id = update.effective_user.id
    personal_trends = ViralTrendsFetcher.get_user_personalized_trends(user_id)
    
    keyboard = [
        [InlineKeyboardButton("🔥 Trending Now", callback_data="trending")],
        [InlineKeyboardButton("🔍 Search Movie/Web Series", callback_data="search")],
        [InlineKeyboardButton("📋 My Watchlist", callback_data="watchlist")],
        [InlineKeyboardButton("🌐 Viral Trends", callback_data="viral_trends")],
        [InlineKeyboardButton("📊 Google Trends", callback_data="google_viral")],
    ]
    
    # Auto-added Trending Tabs from searches
    try:
        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()
        c.execute('SELECT data FROM trending_cache WHERE cache_key = "auto_tabs"')
        row = c.fetchone()
        conn.close()
        if row:
            tabs = json.loads(row[0])
            for tab_name in list(tabs.keys())[:3]:  # Top 3 auto tabs
                keyboard.append([InlineKeyboardButton(f"📌 {tab_name}", callback_data=f"tab_{tab_name}")])
    except:
        pass

    # Add trending keyword buttons
    for trend in viral_trends[:2]:
        keyboard.append([InlineKeyboardButton(f"🔥 {trend[:20]}", callback_data=f"trend_{trend}")])
    
    # Add personalized buttons based on user history
    for p_trend in personal_trends:
        keyboard.append([InlineKeyboardButton(f"👤 {p_trend[:20]}", callback_data=f"trend_{p_trend}")])

    keyboard.append([InlineKeyboardButton("🎬 Hollywood", callback_data="hollywood")])
    keyboard.append([InlineKeyboardButton("🇮🇳 Bollywood", callback_data="bollywood")])
    keyboard.append([InlineKeyboardButton("❓ Help", callback_data="help")])
    
    # 🔐 SECRET: AI Video Button only for Admin
    if update.effective_user.id == ADMIN_ID:
        keyboard.append([InlineKeyboardButton("🎬🤖 SECRET: AI Short Video", callback_data="admin_ai_video")])

    text = f"""🎬 *🎥 MOVIE MASTER BOT 🎥*

🔥 *Today's Global Trends:*
• {viral_trends[0] if viral_trends else "Trends Loading..."}
• {viral_trends[1] if len(viral_trends) > 1 else "Stay Tuned!"}
• {viral_trends[2] if len(viral_trends) > 2 else "Explore More!"}

👤 *Personalized for you:* Auto-adapting to your searches!

📌 *Choose an option below:*"""
    
    if is_callback:
        await update.callback_query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
    else:
        await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    user_id = query.from_user.id

    # 🔐 Admin AI Video
    if data == "admin_ai_video":
        if user_id != ADMIN_ID:
            await query.edit_message_text("❌ This feature is only for Admin!")
            return
        await query.edit_message_text("⏳ *Admin: Generating AI Trending Short Video...*", parse_mode="Markdown")
        trends = ViralTrendsFetcher.get_all_trends()
        topic = trends[0] if trends else "Indian Web Series"
        video_path = create_free_ai_short_video(topic)
        if video_path:
            await context.bot.send_video(chat_id=query.message.chat_id, video=open(video_path, 'rb'), caption=f"🔥 *Secret AI Short Video*\n\nTopic: {topic}")
        else:
            await query.edit_message_text("❌ Video generation failed. Check libraries.")
        return

    # Public Handlers
    if data == "trending":
        movies = get_trending_movies()
        if not movies:
            await query.edit_message_text("❌ No trending movies found.")
            return
        msg = "🔥 *Trending This Week:*\n\n"
        keyboard = []
        for m in movies[:10]:
            title = m.get('title', 'Unknown')
            year = m.get('release_date', '')[:4] if m.get('release_date') else 'N/A'
            rating = m.get('vote_average', 0)
            is_adult = m.get('adult', False)
            
            # 18+ Logic
            if not is_user_adult_preferred(user_id) and is_adult:
                continue  # Skip 18+ content for non-adult users
                
            msg += f"🎬 *{title}* ({year}) ⭐{rating:.1f}\n"
            keyboard.append([InlineKeyboardButton(f"📽️ {title}", callback_data=f"movie_{m['id']}")])
        keyboard.append([InlineKeyboardButton("🔙 Back to Menu", callback_data="back_menu")])
        if not keyboard:  # If no results after filtering
            await query.edit_message_text("❌ No content available based on your preferences.")
            return
        await query.edit_message_text(msg, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

    elif data.startswith("movie_"):
        movie_id = data.split("_")[1]
        details = get_movie_details(movie_id)
        if not details:
            await query.edit_message_text("❌ Movie details not found.")
            return
        
        is_adult = details.get('adult', False)
        # Smart Pattern Learning
        update_user_pattern(user_id, [g['name'] for g in details.get('genres', [])], 'movie', is_adult)
        
        msg, poster_url, is_adult_flag = format_movie_msg(details)
        
        # 18+ Warning if user is not adult preferred
        if is_adult_flag and not is_user_adult_preferred(user_id):
            msg += "\n\n⚠️ *This content is 18+. Proceed with caution.*"
            
        keyboard = [
            [InlineKeyboardButton("➕ Add to Watchlist", callback_data=f"watch_add_{movie_id}_{details['title']}")],
            [InlineKeyboardButton("🔙 Back", callback_data="trending")]
        ]
        if poster_url:
            await query.edit_message_media(media=InputMediaPhoto(media=poster_url, caption=msg, parse_mode="Markdown"), reply_markup=InlineKeyboardMarkup(keyboard))
        else:
            await query.edit_message_text(msg, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

    elif data == "search":
        await query.edit_message_text("🔍 *Please type the movie or web series name you want to search:*", parse_mode="Markdown")

    elif data.startswith("trend_"):
        trend_query = data.replace("trend_", "")
        results = universal_search(trend_query, user_id)
        if not results:
            await query.edit_message_text(f"🔥 *Trending: {trend_query}*\n\nNo specific content found.", parse_mode="Markdown")
            return
        msg = f"🔥 *Results for '{trend_query}':*\n\n"
        keyboard = []
        for r in results[:5]:
            title = r.get('title', r.get('name', 'Unknown'))
            year = r.get('release_date', '')[:4] if r.get('release_date') else r.get('first_air_date', '')[:4] if r.get('first_air_date') else 'N/A'
            rating = r.get('vote_average', 0)
            ctype = "📺" if r.get('content_type') == 'tv' else "🎬"
            msg += f"{ctype} *{title}* ({year}) ⭐{rating:.1f}\n"
            keyboard.append([InlineKeyboardButton(f"📽️ {title}", callback_data=f"movie_{r['id']}")])
        keyboard.append([InlineKeyboardButton("🔙 Back to Menu", callback_data="back_menu")])
        await query.edit_message_text(msg, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

    elif data.startswith("tab_"):
        tab_name = data.replace("tab_", "")
        try:
            conn = sqlite3.connect(DB_NAME)
            c = conn.cursor()
            c.execute('SELECT data FROM trending_cache WHERE cache_key = "auto_tabs"')
            row = c.fetchone()
            conn.close()
            if row:
                tabs = json.loads(row[0])
                tab_info = tabs.get(tab_name)
                if tab_info and tab_info.get('type') == 'viral':
                    await query.edit_message_text(f"📌 *Auto-Tab: {tab_name}*\n\nSearching viral content...", parse_mode="Markdown")
                    results = universal_search(tab_info['keyword'], user_id)
                    if results:
                        await button_handler(update, context)  # Refresh
                    return
        except:
            pass
        await query.edit_message_text("❌ Tab not found or expired.")

    elif data.startswith("watch_add_"):
        parts = data.split("_")
        movie_id = parts[2]
        title = "_".join(parts[3:])
        if add_to_watchlist(user_id, movie_id, title):
            await query.edit_message_text(f"✅ Added *{title}* to your watchlist!", parse_mode="Markdown")
        else:
            await query.edit_message_text("❌ Failed to add to watchlist.")

    elif data == "watchlist":
        items = get_watchlist(user_id)
        if not items:
            await query.edit_message_text("📋 *Your Watchlist is empty.*", parse_mode="Markdown")
            return
        msg = "📋 *Your Watchlist:*\n\n"
        keyboard = []
        for i in items[:10]:
            msg += f"🎬 {i['title']}\n"
            keyboard.append([InlineKeyboardButton(f"❌ Remove {i['title'][:20]}", callback_data=f"watch_rm_{i['id']}")])
        keyboard.append([InlineKeyboardButton("🔙 Back to Menu", callback_data="back_menu")])
        await query.edit_message_text(msg, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

    elif data.startswith("watch_rm_"):
        movie_id = data.split("_")[2]
        remove_from_watchlist(user_id, movie_id)
        await query.edit_message_text("✅ Removed from watchlist!")

    elif data in ["viral_trends", "google_viral"]:
        trends = ViralTrendsFetcher.get_all_trends()
        if not trends:
            trends = ["Ullu Web Series", "Mirzapur 3", "Bollywood", "Cricket", "New Movies"]
        msg = "🌐 *🔥 Viral & Google Trends 🔥*\n\n"
        keyboard = []
        for idx, t in enumerate(trends[:10], 1):
            msg += f"{idx}. 🔥 {t}\n"
            keyboard.append([InlineKeyboardButton(f"🔍 Search '{t}'", callback_data=f"trend_{t}")])
        keyboard.append([InlineKeyboardButton("🔙 Back to Menu", callback_data="back_menu")])
        await query.edit_message_text(msg, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

    elif data == "back_menu":
        await show_main_menu(update, context, is_callback=True)

    elif data == "help":
        await query.edit_message_text("""❓ *HELP & ABOUT* ❓

🎯 *Features:*
• 🔥 Trending Movies/Web Series
• 🔍 Universal Search (Movies + TV)
• 📋 Watchlist
• 🌐 Viral Trends
• 📊 Google Trends
• 👤 Personalized Recommendations

📝 *Commands:*
• /start - Start the bot

💡 *Tips:*
• Type any movie or web series name
• Add favorites to watchlist
• Bot learns your preference (18+ auto-filter)

🔞 *Age Restriction:* 18+ content filtered automatically""", parse_mode="Markdown")

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    user_id = update.effective_user.id
    if text.startswith("/"):
        return
    
    # Universal Search (Movies + TV + Viral)
    results = universal_search(text, user_id)
    if not results:
        await update.message.reply_text(f"❌ No results found for '{text}'. Try a different spelling!")
        return
    
    msg = f"🔍 *Search Results for '{text}':*\n\n"
    keyboard = []
    for r in results[:5]:
        title = r.get('title', r.get('name', 'Unknown'))
        year = r.get('release_date', '')[:4] if r.get('release_date') else r.get('first_air_date', '')[:4] if r.get('first_air_date') else 'N/A'
        rating = r.get('vote_average', 0)
        ctype = "📺" if r.get('content_type') == 'tv' else "🎬"
        msg += f"{ctype} *{title}* ({year}) ⭐{rating:.1f}\n"
        keyboard.append([InlineKeyboardButton(f"📽️ {title}", callback_data=f"movie_{r['id']}")])
    keyboard.append([InlineKeyboardButton("🔙 Back to Menu", callback_data="back_menu")])
    await update.message.reply_text(msg, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

# ============================================
# 🚀 MAIN ENTRY POINT (POLLING + WEBHOOK)
# ============================================
def main():
    try:
        logger.info("Starting ULTIMATE MOVIE & VIRAL BOT (SEO + Auto Tabs)...")
        init_db()
        
        app = Application.builder().token(BOT_TOKEN).build()

        # 🕒 AUTO-POST JOB QUEUE (Every 6 hours)
        if CHANNEL_ID:
            job_queue = app.job_queue
            if job_queue:
                job_queue.run_repeating(post_trending_to_channel, interval=21600, first=10)
                logger.info("Auto-posting enabled: every 6 hours")
            else:
                logger.warning("Job queue not available")

        # Add command handlers
        app.add_handler(CommandHandler("start", start))
        app.add_handler(CommandHandler("post", post_trending_to_channel))
        app.add_handler(CommandHandler("stats", lambda u,c: u.message.reply_text("Stats coming soon!")))
        app.add_handler(CommandHandler("broadcast", lambda u,c: u.message.reply_text("Broadcast coming soon!")))
        app.add_handler(CommandHandler("menu", start))
        
        # Add callback handlers
        app.add_handler(CallbackQueryHandler(age_callback, pattern="^age_"))
        app.add_handler(CallbackQueryHandler(button_handler))
        
        # Add message handler
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

        logger.info("Bot started successfully! 🚀")

        # ============================================
        # 🔥 WEBHOOK SUPPORT (For Render - 24x7)
        # ============================================
        PORT = int(os.environ.get('PORT', 8080))
        WEBHOOK_URL = os.environ.get('WEBHOOK_URL')
        
        if WEBHOOK_URL:
            logger.info(f"🚀 Starting bot on Render using WEBHOOK mode on port {PORT}...")
            app.run_webhook(
                listen="0.0.0.0",
                port=PORT,
                url_path=BOT_TOKEN,
                webhook_url=f"{WEBHOOK_URL}/{BOT_TOKEN}"
            )
        else:
            logger.info("🚀 Starting bot in POLLING mode (Local testing)...")
            app.run_polling()

    except Exception as e:
        logger.error(f"Fatal error: {e}")
        raise

if __name__ == "__main__":
    main()