import requests
import csv
import os
from dotenv import load_dotenv
import random
import re
from datetime import datetime, timezone, timedelta
from time import sleep
import sys
from collections import defaultdict

load_dotenv()

# =========================
# CONFIGURATION BLOCK 🔧
# =========================
CONFIG = {
    "API_KEY": os.getenv("YT_API_KEY"),
    "CSV_FILE": "youtube_ml_data.csv",
    "BATCH_SIZE": 50,  # max allowed by YouTube API
    "TOTAL_BATCHES": 20,  # 20 batches × 50 = 1000 videos
    "SLEEP_BETWEEN_BATCHES": 5,  # seconds (avoid rate limiting)
    "MIN_VIDEO_AGE_DAYS": 7,  # Only collect videos older than 7 days (stable metrics)
    "MAX_VIDEO_AGE_DAYS": 365,  # Only videos within last year
    "SEARCH_STRATEGIES": [
        {"type": "keyword", "query": "tech", "order": "date"},
        {"type": "keyword", "query": "gaming", "order": "date"},
        {"type": "keyword", "query": "music", "order": "viewCount"},
        {"type": "keyword", "query": "education", "order": "date"},
        {"type": "keyword", "query": "tutorial", "order": "relevance"},
        {"type": "keyword", "query": "review", "order": "date"},
        {"type": "keyword", "query": "vlog", "order": "date"},
        {"type": "keyword", "query": "comedy", "order": "viewCount"},
        {"type": "trending", "chart": "mostPopular", "regionCode": "US"},
    ]
}

# YouTube Category ID Mapping
CATEGORY_NAMES = {
    "1": "Film & Animation", "2": "Autos & Vehicles", "10": "Music",
    "15": "Pets & Animals", "17": "Sports", "19": "Travel & Events",
    "20": "Gaming", "22": "People & Blogs", "23": "Comedy",
    "24": "Entertainment", "25": "News & Politics", "26": "Howto & Style",
    "27": "Education", "28": "Science & Technology", "29": "Nonprofits & Activism"
}

# Global tracking
seen_video_ids = set()
channel_cache = {}
api_call_count = 0
errors = []

# =========================
# VALIDATION & HELPERS
# =========================

def validate_config():
    """Validate configuration and API key."""
    if not CONFIG["API_KEY"]:
        print("❌ ERROR: YT_API_KEY not found in .env file")
        print("   Create a .env file with: YT_API_KEY=your_api_key_here")
        sys.exit(1)
    print(f"✅ API Key loaded: {CONFIG['API_KEY'][:10]}...")


def parse_datetime(dt_str):
    """Parse YouTube datetime with error handling."""
    if not dt_str:
        return None
    try:
        # Try with microseconds
        return datetime.strptime(dt_str, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
    except ValueError:
        try:
            # Fallback without microseconds
            return datetime.strptime(dt_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except ValueError as e:
            errors.append(f"Date parse error: {dt_str} - {e}")
            return None


def iso8601_duration_to_seconds(duration):
    """Convert ISO 8601 duration to seconds."""
    if not duration:
        return 0
    try:
        match = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration)
        if not match:
            return 0
        hours = int(match.group(1)) if match.group(1) else 0
        minutes = int(match.group(2)) if match.group(2) else 0
        seconds = int(match.group(3)) if match.group(3) else 0
        return hours * 3600 + minutes * 60 + seconds
    except Exception as e:
        errors.append(f"Duration parse error: {duration} - {e}")
        return 0


def safe_int(value, default=0):
    """Safely convert to int."""
    try:
        return int(value) if value else default
    except (ValueError, TypeError):
        return default


def safe_float(value, default=0.0):
    """Safely convert to float."""
    try:
        return float(value) if value else default
    except (ValueError, TypeError):
        return default


# =========================
# API FUNCTIONS
# =========================

def make_api_call(url, description="API call"):
    """Make API call with error handling."""
    global api_call_count
    try:
        api_call_count += 1
        response = requests.get(url, timeout=15)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.Timeout:
        errors.append(f"{description}: Timeout")
        return None
    except requests.exceptions.HTTPError as e:
        errors.append(f"{description}: HTTP {e.response.status_code}")
        return None
    except requests.exceptions.RequestException as e:
        errors.append(f"{description}: {str(e)}")
        return None
    except ValueError:
        errors.append(f"{description}: Invalid JSON response")
        return None


def fetch_videos_by_strategy(strategy, max_results=50):
    """Fetch videos using different search strategies."""
    video_ids = []
    
    if strategy["type"] == "trending":
        url = (f"https://www.googleapis.com/youtube/v3/videos?"
               f"part=id&chart={strategy['chart']}&regionCode={strategy.get('regionCode', 'US')}"
               f"&maxResults={max_results}&key={CONFIG['API_KEY']}")
        data = make_api_call(url, f"Fetch trending videos")
        if data:
            video_ids = [item["id"] for item in data.get("items", [])]
    
    else:  # keyword search
        url = (f"https://www.googleapis.com/youtube/v3/search?"
               f"part=snippet&type=video&maxResults={max_results}"
               f"&q={strategy['query']}&order={strategy.get('order', 'relevance')}"
               f"&key={CONFIG['API_KEY']}")
        data = make_api_call(url, f"Search: {strategy['query']}")
        if data:
            video_ids = [item["id"]["videoId"] for item in data.get("items", []) 
                        if "videoId" in item.get("id", {})]
    
    return video_ids


def fetch_video_details_batch(video_ids):
    """Fetch up to 50 video details in one call."""
    if not video_ids:
        return []
    
    ids = ",".join(video_ids[:50])
    url = (f"https://www.googleapis.com/youtube/v3/videos?"
           f"part=snippet,statistics,contentDetails&id={ids}&key={CONFIG['API_KEY']}")
    
    data = make_api_call(url, f"Fetch {len(video_ids)} video details")
    return data.get("items", []) if data else []


def fetch_channel_details_batch(channel_ids):
    """Fetch up to 50 channel details in one call."""
    if not channel_ids:
        return []
    
    ids = ",".join(channel_ids[:50])
    url = (f"https://www.googleapis.com/youtube/v3/channels?"
           f"part=snippet,statistics&id={ids}&key={CONFIG['API_KEY']}")
    
    data = make_api_call(url, f"Fetch {len(channel_ids)} channel details")
    return data.get("items", []) if data else []


def fetch_channel_recent_videos(channel_id, max_results=10):
    """Fetch a channel's recent uploads for performance context."""
    # First get the uploads playlist ID
    url = (f"https://www.googleapis.com/youtube/v3/channels?"
           f"part=contentDetails&id={channel_id}&key={CONFIG['API_KEY']}")
    
    data = make_api_call(url, f"Fetch channel uploads playlist")
    if not data or not data.get("items"):
        return []
    
    uploads_playlist = data["items"][0].get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
    if not uploads_playlist:
        return []
    
    # Fetch recent videos from uploads playlist
    url = (f"https://www.googleapis.com/youtube/v3/playlistItems?"
           f"part=snippet&playlistId={uploads_playlist}&maxResults={max_results}&key={CONFIG['API_KEY']}")
    
    data = make_api_call(url, f"Fetch recent uploads")
    if not data:
        return []
    
    video_ids = [item["snippet"]["resourceId"]["videoId"] for item in data.get("items", [])]
    return fetch_video_details_batch(video_ids)


# =========================
# FEATURE ENGINEERING
# =========================

def extract_title_features(title):
    """Extract simplified ML features from video title."""
    if not title:
        return {
            "title_length": 0,
            "title_word_count": 0,
        }

    return {
        "title_length": len(title),
        "title_word_count": len(title.split()),
    }


def extract_description_features(description):
    """Extract simplified ML features from video description."""
    if not description:
        return {
            "description_length": 0,
            "description_word_count": 0,
        }

    return {
        "description_length": len(description),
        "description_word_count": len(description.split()),
    }


def extract_temporal_features(published_at):
    """Extract time-based features from publish date."""
    pub_date = parse_datetime(published_at)
    if not pub_date:
        return {
            "days_since_published": 0,
            "upload_day_of_week": 0,
            "upload_hour": 0,
            "is_weekend": False,
            "is_prime_time": False,
        }
    
    now = datetime.now(timezone.utc)
    days_old = (now - pub_date).days
    
    return {
        "days_since_published": days_old,
        "upload_day_of_week": pub_date.weekday(),  # 0=Mon, 6=Sun
        "upload_hour": pub_date.hour,
        "is_weekend": pub_date.weekday() in [5, 6],
        "is_prime_time": 17 <= pub_date.hour <= 22,  # Evening hours
    }


def extract_duration_features(duration_seconds):
    """Categorize video duration."""
    return {
        "duration_seconds": duration_seconds,
        "is_short": duration_seconds < 60,  # YouTube Shorts
        "is_medium": 60 <= duration_seconds <= 600,  # 1-10 min
        "is_long": duration_seconds > 600,  # 10+ min
        "duration_category": (
            "short" if duration_seconds < 60 
            else "medium" if duration_seconds <= 600 
            else "long"
        ),
    }


def calculate_engagement_metrics(stats, days_old):
    """Calculate engagement rates and velocities."""
    views = safe_int(stats.get("viewCount"))
    likes = safe_int(stats.get("likeCount"))
    comments = safe_int(stats.get("commentCount"))
    
    # Avoid division by zero
    views = max(views, 1)
    days_old = max(days_old, 1)
    
    return {
        "view_count": views,
        "like_count": likes,
        "comment_count": comments,
        "like_rate": round(likes / views, 6),
        "comment_rate": round(comments / views, 6),
        "engagement_rate": round((likes + comments) / views, 6),
        "views_per_day": round(views / days_old, 2),
        "likes_per_day": round(likes / days_old, 2),
        "comments_per_day": round(comments / days_old, 2),
    }


def calculate_channel_context(channel_data, recent_videos):
    """Calculate channel-level performance metrics."""
    stats = channel_data.get("statistics", {})
    
    subscriber_count = safe_int(stats.get("subscriberCount"))
    video_count = safe_int(stats.get("videoCount"), 1)  # Avoid division by zero
    total_views = safe_int(stats.get("viewCount"))
    
    # Calculate average views per video for this channel
    avg_views_per_video = round(total_views / video_count, 2)
    
    # Calculate recent performance (last 10 videos)
    recent_view_counts = [safe_int(v.get("statistics", {}).get("viewCount")) 
                          for v in recent_videos if v.get("statistics")]
    
    if recent_view_counts:
        avg_recent_views = round(sum(recent_view_counts) / len(recent_view_counts), 2)
        # Standard deviation shows consistency
        mean = avg_recent_views
        variance = sum((x - mean) ** 2 for x in recent_view_counts) / len(recent_view_counts)
        std_dev = round(variance ** 0.5, 2)
    else:
        avg_recent_views = avg_views_per_video
        std_dev = 0
    
    # Channel age
    created_at = channel_data.get("snippet", {}).get("publishedAt")
    channel_age_days = 0
    if created_at:
        created_date = parse_datetime(created_at)
        if created_date:
            channel_age_days = (datetime.now(timezone.utc) - created_date).days
    
    return {
        "subscriber_count": subscriber_count,
        "channel_video_count": video_count,
        "channel_total_views": total_views,
        "avg_views_per_video": avg_views_per_video,
        "avg_recent_views": avg_recent_views,
        "channel_consistency_score": std_dev,
        "channel_age_days": channel_age_days,
        "videos_per_week": round(video_count / max(channel_age_days / 7, 1), 2),
    }


def filter_video_by_age(published_at):
    """Check if video is within acceptable age range."""
    pub_date = parse_datetime(published_at)
    if not pub_date:
        return False
    
    days_old = (datetime.now(timezone.utc) - pub_date).days
    
    # Only collect videos that are stable (7+ days) but not too old (< 365 days)
    return CONFIG["MIN_VIDEO_AGE_DAYS"] <= days_old <= CONFIG["MAX_VIDEO_AGE_DAYS"]


# =========================
# CSV OPERATIONS
# =========================

def get_csv_fieldnames():
    """Define CSV column order."""
    return [
        # Identifiers
        "video_id", "channel_id", "title", "category_id", "category_name",
        
        # Target Variables (what we want to predict)
        "view_count", "views_per_day",
        
        # Engagement Metrics
        "like_count", "comment_count", "like_rate", "comment_rate", 
        "engagement_rate", "likes_per_day", "comments_per_day",
        
        # Title Features
        "title_length", "title_word_count", "title_has_numbers", 
        "title_caps_ratio", "title_exclamation_count", "title_question_mark",
        
        # Description Features
        "description_length", "description_url_count", 
        "description_hashtag_count", "description_line_count",
        
        # Tags
        "tag_count",
        
        # Temporal Features
        "published_at", "days_since_published", "upload_day_of_week", 
        "upload_hour", "is_weekend", "is_prime_time",
        
        # Duration Features
        "duration_seconds", "is_short", "is_medium", "is_long", "duration_category",
        
        # Channel Authority
        "subscriber_count", "channel_video_count", "channel_total_views",
        "avg_views_per_video", "avg_recent_views", "channel_consistency_score",
        "channel_age_days", "videos_per_week",
    ]


def save_batch_to_csv(rows):
    """Save multiple rows at once (efficient)."""
    if not rows:
        return
    
    file_exists = os.path.isfile(CONFIG["CSV_FILE"])
    
    try:
        with open(CONFIG["CSV_FILE"], "a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=get_csv_fieldnames())
            if not file_exists:
                writer.writeheader()
            writer.writerows(rows)
        print(f"   💾 Saved {len(rows)} videos to CSV")
    except IOError as e:
        errors.append(f"CSV write error: {e}")
        print(f"   ❌ Failed to save batch: {e}")


# =========================
# MAIN SCRAPING LOGIC
# =========================

def process_video(video, channel_data, recent_videos):
    """Process a single video and extract all features."""
    snippet = video.get("snippet", {})
    stats = video.get("statistics", {})
    content = video.get("contentDetails", {})
    
    video_id = video.get("id")
    channel_id = snippet.get("channelId")
    
    # Check if already processed
    if video_id in seen_video_ids:
        return None
    
    # Check video age
    if not filter_video_by_age(snippet.get("publishedAt")):
        return None
    
    seen_video_ids.add(video_id)
    
    # Extract all features
    title_features = extract_title_features(snippet.get("title"))
    desc_features = extract_description_features(snippet.get("description"))
    temporal_features = extract_temporal_features(snippet.get("publishedAt"))
    
    duration_seconds = iso8601_duration_to_seconds(content.get("duration"))
    duration_features = extract_duration_features(duration_seconds)
    
    engagement_metrics = calculate_engagement_metrics(
        stats, 
        temporal_features["days_since_published"]
    )
    
    channel_context = calculate_channel_context(channel_data, recent_videos)
    
    category_id = snippet.get("categoryId", "")
    
    # Combine all features
    row = {
        "video_id": video_id,
        "channel_id": channel_id,
        "title": snippet.get("title", "")[:200],  # Truncate long titles
        "category_id": category_id,
        "category_name": CATEGORY_NAMES.get(category_id, "Unknown"),
        "published_at": snippet.get("publishedAt", ""),
        "tag_count": len(snippet.get("tags", [])),
        **engagement_metrics,
        **title_features,
        **desc_features,
        **temporal_features,
        **duration_features,
        **channel_context,
    }
    
    return row


def main():
    """Main scraping loop with optimized batching."""
    validate_config()
    
    print("\n" + "="*60)
    print("🚀 STARTING ENHANCED YOUTUBE ML DATA SCRAPER")
    print("="*60)
    print(f"Target: {CONFIG['TOTAL_BATCHES']} batches × {CONFIG['BATCH_SIZE']} videos")
    print(f"CSV Output: {CONFIG['CSV_FILE']}")
    print(f"Video Age Filter: {CONFIG['MIN_VIDEO_AGE_DAYS']}-{CONFIG['MAX_VIDEO_AGE_DAYS']} days")
    print("="*60 + "\n")
    
    total_saved = 0
    strategy_index = 0
    
    for batch_num in range(CONFIG["TOTAL_BATCHES"]):
        print(f"\n{'='*60}")
        print(f"📦 BATCH {batch_num + 1}/{CONFIG['TOTAL_BATCHES']}")
        print(f"{'='*60}")
        
        # Rotate through search strategies
        strategy = CONFIG["SEARCH_STRATEGIES"][strategy_index % len(CONFIG["SEARCH_STRATEGIES"])]
        strategy_index += 1
        
        print(f"   🔍 Strategy: {strategy}")
        
        # Fetch video IDs
        video_ids = fetch_videos_by_strategy(strategy, CONFIG["BATCH_SIZE"])
        print(f"   📹 Found {len(video_ids)} video IDs")
        
        if not video_ids:
            print("   ⚠️  No videos found, skipping batch")
            continue
        
        # Fetch video details
        videos = fetch_video_details_batch(video_ids)
        print(f"   📊 Retrieved {len(videos)} video details")
        
        if not videos:
            print("   ⚠️  No video details retrieved")
            continue
        
        # Get unique channel IDs
        channel_ids = list(set(v["snippet"]["channelId"] for v in videos if v.get("snippet")))
        new_channel_ids = [cid for cid in channel_ids if cid not in channel_cache]
        
        print(f"   👥 Processing {len(channel_ids)} channels ({len(new_channel_ids)} new)")
        
        # Fetch new channel details in batches of 50
        for i in range(0, len(new_channel_ids), 50):
            batch = new_channel_ids[i:i+50]
            channels = fetch_channel_details_batch(batch)
            for c in channels:
                channel_cache[c["id"]] = c
        
        # Process each video
        rows_to_save = []
        for video in videos:
            channel_id = video.get("snippet", {}).get("channelId")
            channel_data = channel_cache.get(channel_id)
            
            if not channel_data:
                continue
            
            # Fetch recent videos for channel context (cached to avoid redundant calls)
            recent_videos = []
            if channel_id not in channel_cache.get("recent_cache", {}):
                recent_videos = fetch_channel_recent_videos(channel_id, max_results=10)
                if "recent_cache" not in channel_cache:
                    channel_cache["recent_cache"] = {}
                channel_cache["recent_cache"][channel_id] = recent_videos
            else:
                recent_videos = channel_cache["recent_cache"][channel_id]
            
            row = process_video(video, channel_data, recent_videos)
            if row:
                rows_to_save.append(row)
        
        # Save batch to CSV
        if rows_to_save:
            save_batch_to_csv(rows_to_save)
            total_saved += len(rows_to_save)
            print(f"   ✅ Processed {len(rows_to_save)} valid videos")
        else:
            print("   ⚠️  No valid videos in this batch")
        
        # Progress summary
        print(f"   📈 Total saved so far: {total_saved}")
        print(f"   📞 API calls made: {api_call_count}")
        print(f"   ⏳ Sleeping {CONFIG['SLEEP_BETWEEN_BATCHES']}s before next batch...")
        
        sleep(CONFIG["SLEEP_BETWEEN_BATCHES"])
    
    # Final summary
    print("\n" + "="*60)
    print("🎯 SCRAPING COMPLETE!")
    print("="*60)
    print(f"✅ Total videos saved: {total_saved}")
    print(f"📞 Total API calls: {api_call_count}")
    print(f"❌ Errors encountered: {len(errors)}")
    print(f"💾 Output file: {CONFIG['CSV_FILE']}")
    
    if errors:
        print(f"\n⚠️  Last 5 errors:")
        for error in errors[-5:]:
            print(f"   - {error}")
    
    print("="*60 + "\n")


if __name__ == "__main__":
    main()




