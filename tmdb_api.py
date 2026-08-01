import requests
import os
import json
from dotenv import load_dotenv
import urllib3
from urllib3.exceptions import InsecureRequestWarning

urllib3.disable_warnings(InsecureRequestWarning)
load_dotenv()

OMDB_API_KEY = os.getenv("OMDB_API_KEY")
TRAKT_CLIENT_ID = os.getenv("TRAKT_CLIENT_ID")

print(f"OMDb Key: {OMDB_API_KEY[:5]}...{OMDB_API_KEY[-5:] if OMDB_API_KEY else 'None'}")
print(f"Trakt Key: {TRAKT_CLIENT_ID[:5]}...{TRAKT_CLIENT_ID[-5:] if TRAKT_CLIENT_ID else 'None'}")

OMDB_URL = "http://www.omdbapi.com/"

trakt_headers = {
    'Content-Type': 'application/json',
    'trakt-api-version': '2',
    'trakt-api-key': TRAKT_CLIENT_ID
}

def safe_request(url, params, headers=None):
    try:
        session = requests.Session()
        session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept': 'application/json'
        })
        if headers:
            session.headers.update(headers)
        res = session.get(url, params=params, timeout=30)
        print(f"Status: {res.status_code}")
        res.raise_for_status()
        return res.json()
    except Exception as e:
        print(f"API Error: {e}")
        return None

def get_trending_movies():
    try:
        url = "https://api.trakt.tv/movies/trending"
        data = safe_request(url, {}, headers=trakt_headers)
        
        if data:
            results = []
            for item in data[:20]:
                movie = item.get('movie', {})
                results.append({
                    'id': movie.get('ids', {}).get('imdb'),
                    'title': movie.get('title'),
                    'overview': movie.get('overview', 'No description'),
                    'vote_average': round(movie.get('rating', 0), 1),
                    'release_date': str(movie.get('year', '')),
                    'source': 'Trakt',
                    'original_language': movie.get('language', 'en')
                })
            print('✅ Trakt trending मिला')
            return results
    except Exception as e:
        print(f'Trakt trending fail: {e}')
    
    return []

def search_movies(query):
    # 1. OMDb - Primary
    try:
        omdb_params = {"apikey": OMDB_API_KEY, "s": query, "type": "movie"}
        omdb_data = safe_request(OMDB_URL, omdb_params)
        if omdb_data and omdb_data.get('Response') == 'True':
            print('✅ OMDb से search मिला')
            results = []
            for item in omdb_data.get('Search', [])[:10]:
                detail_params = {"apikey": OMDB_API_KEY, "i": item['imdbID']}
                detail = safe_request(OMDB_URL, detail_params)
                if detail and detail.get('Response') == 'True':
                    poster = detail.get('Poster')
                    results.append({
                        'id': detail.get('imdbID'),
                        'title': detail.get('Title'),
                        'overview': detail.get('Plot') if detail.get('Plot')!= 'N/A' else 'No description',
                        'poster_path': poster if poster!= 'N/A' else None,
                        'vote_average': float(detail.get('imdbRating', 0)) if detail.get('imdbRating')!= 'N/A' else 0,
                        'release_date': detail.get('Year'),
                        'adult': False,
                        'source': 'OMDb'
                    })
            if results:
                return results
    except Exception as e:
        print(f'❌ OMDb search fail: {e}')

    # 2. Trakt - Fallback
    try:
        trakt_url = "https://api.trakt.tv/search/movie"
        trakt_params = {"query": query, "limit": 10}
        trakt_data = safe_request(trakt_url, trakt_params, headers=trakt_headers)
        if trakt_data:
            print('✅ Trakt से search मिला')
            results = []
            for item in trakt_data:
                movie = item.get('movie', {})
                imdb_id = movie.get('ids', {}).get('imdb')
                
                # Trakt से poster नहीं मिलता, OMDb से लो
                poster = None
                if imdb_id:
                    try:
                        omdb_poster = safe_request(OMDB_URL, {"apikey": OMDB_API_KEY, "i": imdb_id})
                        if omdb_poster and omdb_poster.get('Poster')!= 'N/A':
                            poster = omdb_poster.get('Poster')
                    except: 
                        pass
                
                results.append({
                    'id': imdb_id,
                    'title': movie.get('title'),
                    'overview': movie.get('overview', 'No description'),
                    'poster_path': poster,
                    'vote_average': round(movie.get('rating', 0), 1),
                    'release_date': str(movie.get('year')),
                    'adult': False,
                    'source': 'Trakt',
                    'original_language': movie.get('language', 'en')
                })
            return results
    except Exception as e:
        print(f'❌ Trakt search fail: {e}')

    return []

def get_movie_details(movie_id):
    if not movie_id or movie_id == '0':
        return None
        
    # imdbID से OMDb से details लो
    if isinstance(movie_id, str) and movie_id.startswith('tt'):
        try:
            omdb_data = safe_request(OMDB_URL, {"apikey": OMDB_API_KEY, "i": movie_id})
            if omdb_data and omdb_data.get('Response') == 'True':
                genre_str = omdb_data.get('Genre', '')
                genres = [{'id': i, 'name': g.strip()} for i, g in enumerate(genre_str.split(','))] if genre_str!= 'N/A' else []
                
                return {
                    'title': omdb_data.get('Title'),
                    'vote_average': float(omdb_data.get('imdbRating', 0)) if omdb_data.get('imdbRating')!= 'N/A' else 0,
                    'overview': omdb_data.get('Plot') if omdb_data.get('Plot')!= 'N/A' else 'No description',
                    'poster_path': omdb_data.get('Poster') if omdb_data.get('Poster')!= 'N/A' else None,
                    'adult': False,
                    'release_date': omdb_data.get('Year'),
                    'genres': genres,
                    'watch/providers': {'results': {'IN': {'flatrate': []}}}
                }
        except Exception as e:
            print(f'OMDb details error: {e}')
    
    return None

def format_movie_msg(movie_data):
    try:
        title = movie_data.get("title", "N/A")
        rating = movie_data.get("vote_average", 0)
        overview = movie_data.get("overview", "No description available.")
        if len(overview) > 300:
            overview = overview[:300] + "..."
        poster_path = movie_data.get("poster_path")
        poster_url = poster_path if poster_path else None
        release_date = movie_data.get("release_date", "")
        source = movie_data.get("source", "Unknown")

        msg = f"**{title}** ({release_date})\n"
        msg += f"⭐ Rating: {rating}/10 | Source: {source}\n\n"
        msg += f"{overview}\n\n"
        msg += f"**Note:** OTT info not available"

        return msg, poster_url, False
    except Exception as e:
        print(f"Format Error: {e}")
        return "Error loading movie data.", None, False

def get_trailer_url(movie_id):
    # Trailer TMDB के बिना नहीं मिलेगा
    return None