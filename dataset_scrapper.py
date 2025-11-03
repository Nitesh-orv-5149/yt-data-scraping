import requests
import csv
import os
from dotenv import load_dotenv
import random
from datetime import datetime
from time import sleep
from datetime import datetime, timezone

load_dotenv()

# =========================
# CONFIGURATION BLOCK 🔧
# =========================
CONFIG = {
    "API_KEY": os.getenv("YT_API_KEY"),
    "CSV_FILE": "youtube_data.csv",
    "BATCH_SIZE": 10,         # max 50 (YouTube API limit)
    "TOTAL_BATCHES": 10,      # number of times to run batches
    "SLEEP_BETWEEN_BATCHES": 2,  # seconds to wait between batches
    "RANDOM_KEYWORDS": [
        "tech", "music", "gaming", "review", "education", "tutorial",
        "vlog", "science", "food", "fashion", "comedy", "travel"
    ]
}
# =========================



def parse_datetime(dt_str):
    try:
        return datetime.strptime(dt_str, "%Y-%m-%dT%H:%M:%S.%fZ")  # with microseconds
    except ValueError:
        return datetime.strptime(dt_str, "%Y-%m-%dT%H:%M:%SZ")  # fallback

def get_random_query():
    """Pick a random search keyword."""
    return random.choice(CONFIG["RANDOM_KEYWORDS"])


def fetch_random_videos(max_results=50, query=None):
    """Fetch random videos using the Search API."""
    if not query:
        query = get_random_query()
    url = f"https://www.googleapis.com/youtube/v3/search?part=snippet&type=video&maxResults={max_results}&q={query}&key={CONFIG['API_KEY']}"
    r = requests.get(url)
    data = r.json()
    return [item["id"]["videoId"] for item in data.get("items", []) if "videoId" in item["id"]]


def fetch_video_details_batch(video_ids):
    """Fetch up to 50 video details in a single batch."""
    ids = ",".join(video_ids)
    url = f"https://www.googleapis.com/youtube/v3/videos?part=snippet,statistics,contentDetails&id={ids}&key={CONFIG['API_KEY']}"
    r = requests.get(url)
    return r.json().get("items", [])


def fetch_channel_details_batch(channel_ids):
    """Fetch up to 50 channel details in a single batch."""
    ids = ",".join(channel_ids)
    url = f"https://www.googleapis.com/youtube/v3/channels?part=snippet,statistics&id={ids}&key={CONFIG['API_KEY']}"
    r = requests.get(url)
    return r.json().get("items", [])


def iso8601_duration_to_seconds(duration):
    """Convert ISO 8601 duration to total seconds."""
    import re
    match = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration)
    hours = int(match.group(1)) if match.group(1) else 0
    minutes = int(match.group(2)) if match.group(2) else 0
    seconds = int(match.group(3)) if match.group(3) else 0
    return hours * 3600 + minutes * 60 + seconds


def compute_posting_frequency(channel_data):
    """Estimate how often a channel posts (videos/week)."""
    video_count = int(channel_data["statistics"].get("videoCount", 0))
    created_at = channel_data["snippet"].get("publishedAt")
    if not created_at:
        return 0

    created_date = parse_datetime(created_at)

    # make sure it's timezone-aware
    if created_date.tzinfo is None:
        created_date = created_date.replace(tzinfo=timezone.utc)

    weeks_since_creation = (datetime.now(timezone.utc) - created_date).days / 7
    return round(video_count / weeks_since_creation, 3) if weeks_since_creation > 0 else 0

def compute_recent_posting_frequency(channel_data, channel_videos):
    """
    Estimate how often a channel posts (videos/week).
    Returns both lifetime and recent (last 3 months) posting frequency.
    """
    from datetime import timedelta

    # Lifetime frequency
    video_count = int(channel_data["statistics"].get("videoCount", 0))
    created_at = channel_data["snippet"].get("publishedAt")
    if not created_at:
        lifetime_freq = 0
    else:
        created_date = parse_datetime(created_at)
        if created_date.tzinfo is None:
            created_date = created_date.replace(tzinfo=timezone.utc)
        weeks_since_creation = (datetime.now(timezone.utc) - created_date).days / 7
        lifetime_freq = round(video_count / weeks_since_creation, 3) if weeks_since_creation > 0 else 0

    # Recent frequency — count how many videos in the last 3 months
    three_months_ago = datetime.now(timezone.utc) - timedelta(days=90)
    recent_videos = [
        v for v in channel_videos
        if parse_datetime(v["snippet"]["publishedAt"]).replace(tzinfo=timezone.utc) > three_months_ago
    ]
    weeks_in_three_months = 12.9  # ~90 days / 7
    recent_freq = round(len(recent_videos) / weeks_in_three_months, 3)

    return lifetime_freq, recent_freq


def save_to_csv(row):
    """Append a row to CSV, creating file if needed."""
    file_exists = os.path.isfile(CONFIG["CSV_FILE"])
    with open(CONFIG["CSV_FILE"], "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=row.keys())
        if not file_exists:
            writer.writeheader()
        writer.writerow(row)


def main():
    """Main scraping loop with batching."""
    channel_cache = {}
    for batch in range(CONFIG["TOTAL_BATCHES"]):
        print(f"\n🌀 Batch {batch + 1}/{CONFIG['TOTAL_BATCHES']}")

        video_ids = fetch_random_videos(CONFIG["BATCH_SIZE"])
        if not video_ids:
            print("⚠️ No videos found, skipping batch.")
            continue

        videos = fetch_video_details_batch(video_ids)
        if not videos:
            print("⚠️ No video details retrieved.")
            continue

        channel_ids = list({v["snippet"]["channelId"] for v in videos})
        new_channels = [cid for cid in channel_ids if cid not in channel_cache]

        # Fetch channel stats in chunks
        for i in range(0, len(new_channels), 50):
            sub_batch = new_channels[i:i + 50]
            channels = fetch_channel_details_batch(sub_batch)
            for c in channels:
                channel_cache[c["id"]] = c

        for v in videos:
            snippet = v["snippet"]
            stats = v.get("statistics", {})
            content = v.get("contentDetails", {})
            channel_id = snippet["channelId"]

            channel = channel_cache.get(channel_id)
            if not channel:
                continue

            lifetime_posting_freq, recent_freq = compute_recent_posting_frequency(channel, videos)
            duration = iso8601_duration_to_seconds(content.get("duration", "PT0S"))

            row = {
                "title": snippet.get("title", ""),
                "description": snippet.get("description", ""),
                "published_at": snippet.get("publishedAt", ""),
                "tags": ",".join(snippet.get("tags", [])) if "tags" in snippet else "",
                "category": snippet.get("categoryId", ""),
                "view_count": stats.get("viewCount", 0),
                "like_count": stats.get("likeCount", 0),
                "comment_count": stats.get("commentCount", 0),
                "subscriber_count": channel["statistics"].get("subscriberCount", 0),
                "channel_video_count": channel["statistics"].get("videoCount", 0),
                "lifetime_posting_frequency": lifetime_posting_freq,
                "duration": duration,
                "posting_frequency_recent": recent_freq,
            }

            save_to_csv(row)
            print(f"✅ Saved: {row['title'][:60]}")

        sleep(CONFIG["SLEEP_BETWEEN_BATCHES"])

    print("\n🎯 Done! All data saved to", CONFIG["CSV_FILE"])


if __name__ == "__main__":
    main()
