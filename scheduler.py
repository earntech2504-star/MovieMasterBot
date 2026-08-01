from apscheduler.schedulers.background import BackgroundScheduler
from tmdb_api import get_trending_movies
import time

def update_trending_job():
    print("Updating trending cache...")
    get_trending_movies()
    print("Trending cache updated.")

def start_scheduler():
    scheduler = BackgroundScheduler()
    scheduler.add_job(update_trending_job, 'interval', hours=6)
    scheduler.start()
    print("Scheduler started. Auto-updating every 6 hours.")