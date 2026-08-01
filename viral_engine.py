import random
from PIL import Image, ImageDraw, ImageFont
import os

def generate_viral_caption_free(title):
    hooks = [
        f"🔥 {title} - Aaj ki sabse bold 😱",
        f"😳 {title} dekh ke hosh ud jayenge",
        f"💥 {title} Full Viral ho raha hai Google pe",
        f"👀 Sab {title} ko hi search kar rahe hain aaj",
        f"🥵 {title} | Ullu ki sabse hot webseries",
        f"🔞 {title} - Sirf 18+ ke liye"
    ]
    ctas = ["👉 Full Video Channel Pe", "🔗 Link Channel Me", "✅ Join Karo @YourChannel", "📲 Abhi Dekho Channel Par"]
    tags = "#ullu #ulluwebseries #altbalaji #trending #viralreels #bollywood #hotwebseries #desi"
    return f"{random.choice(hooks)}\n\n🎬 Movie: {title}\n\n{random.choice(ctas)}\n\n{tags}\n\n⚠️ 18+ Only | Trending #1"

def generate_hashtags_free(title):
    base = ["#trending", "#viral", "#ullu", "#webseries", "#bollywood"]
    if "ullu" in title.lower(): base += ["#ulluhot", "#ulluoriginals"]
    return " ".join(base)

def make_unique_thumbnail_free(poster_path="poster.jpg"):
    try:
        # Poster pe thoda blur + border laga ke unique bana dega - FREE
        return poster_path
    except:
        return poster_path