def get_google_trending_movies():
    try:
        from pytrends.request import TrendReq
        pytrends = TrendReq(hl='en-US', tz=360)
        df = pytrends.trending_searches(pn='india')
        keywords = df[0].tolist()[:15]
        movie_keys = [k for k in keywords if any(w in k.lower() for w in ['movie','ullu','web','series','bollywood','mirzapur','stree'])]
        return movie_keys[:5] if movie_keys else ["Ullu Web Series", "Mirzapur", "Stree 2"]
    except Exception as e:
        print(f"Trends Fail, using fallback: {e}")
        return ["Ullu Web Series", "Bollywood New Movie", "Hollywood Trending", "Alt Balaji", "Primeplay"]