import os
from dotenv import load_dotenv
from googleapiclient.discovery import build

load_dotenv()

yt_api_key = os.getenv("YT_API_KEY")

youtube = build("youtube", "v3", developerKey=yt_api_key)

request = youtube.search().list(
    part = "snippet",
    q = "blockchain tutorial",
    type = "video",
    maxResults = 10
)
response = request.execute()

video_ids = []
for item in response["items"]:
    video_ids.append(item["id"]["videoId"])
    
video_request = youtube.videos().list(
    part = "snippet,statistics",
    id = ",".join(video_ids)
)

video_response = video_request.execute()

activities_request = youtube.activities().list(
    part = "snippet,statistics,contentDetails",
    id = ",".join(video_ids)
)

activities_response = activities_request.execute()


# for video in video_response["items"]:
#     snippet = video["snippet"]
#     stats = video['statistics']
    
#     print("Title:", snippet["title"])
#     print("Channel:", snippet["channelTitle"])
#     print("Views:", stats.get("viewCount", "N/A"))
#     print("Likes:", stats.get("likeCount", "N/A"))
#     print("Tags:", snippet.get("tags", ["No tags"]))
#     print("-" * 20)

for activity in activities_response["items"]:
    snippet = activity["snippet"]
    cont = activity["contentDetails"]
    
    print(f"Title: {snippet["title"]}")
    print(f"recomendation: {cont["recomendation"]["resourceId"]["videoId"]}")