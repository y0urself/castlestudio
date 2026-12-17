"""Synthetic transport shared by the SQLite and Compose tests."""

from datetime import datetime, timedelta
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

from castlestudio import bulk, reach, reports


def response(payload):
    reply = Mock(status_code=200)
    reply.json.return_value = payload
    return reply


class YouTube:
    def __init__(self):
        self.end = datetime.now(reports.PACIFIC).date() - timedelta(days=3)
        self.start = self.end - timedelta(days=1)
        self.days = [self.start, self.end]
        self.channel = "channel1"
        self.ids = ["vid1", "vid2"]
        self.downloads = []
        self.cursors = []
        self.analytics = []
        self.revision = 1
        self.broken = False
        self.views = 30
        self.missing = []
        self.deleted = set()

    def send(self, request, **kwargs):
        assert request.method == "GET"
        url = urlsplit(request.url)
        params = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path.endswith("/channels"):
            return response(
                {
                    "items": [
                        {
                            "id": self.channel,
                            "snippet": {
                                "title": "Test " + self.channel,
                                "publishedAt": str(self.start) + "T12:00:00Z",
                            },
                            "statistics": {"viewCount": "94", "videoCount": "2"},
                        }
                    ]
                }
            )
        if url.path.endswith("/videos"):
            return response(
                {
                    "items": [
                        {"id": v, "snippet": {"title": "Title " + v}}
                        for v in self.ids
                        if v not in self.deleted
                    ]
                }
            )
        if url.hostname == "youtubeanalytics.googleapis.com":
            return self.query(params)
        if url.path.endswith("/jobs"):
            return response(
                {
                    "jobs": [
                        {"id": str(i), "reportTypeId": s.report_type}
                        for i, s in enumerate(bulk.TYPES)
                    ]
                }
            )
        if url.path.endswith("/reports"):
            job = int(url.path.split("/")[-2])
            self.cursors.append(params.get("createdAfter"))
            files = []
            for day in self.days:
                if day in self.missing:
                    continue
                rev = self.revision if job == 0 and day == self.start else 1
                files.append(
                    {
                        "id": f"{job}-{day}-{rev}",
                        "startTime": f"{day}T08:00:00Z",
                        "createTime": f"{self.end}T1{rev}:30:00Z",
                        "downloadUrl": f"https://youtubereporting.googleapis.com/media/{job}/{day}",
                    }
                )
            return response({"reports": files})
        assert url.path.startswith("/media/")
        self.downloads.append(url.path)
        _, _, job, day = url.path.split("/")
        prefix = "date,channel_id,video_id,"
        rate = "100,0.10" if day == str(self.start) else "900,0.02"
        if job == "0" and day == str(self.start) and self.revision > 1:
            rate = "100,0.20"
            if self.broken:
                day = "invalid"
        values = [
            (f"{reach.IMPRESSIONS},{reach.CTR}", rate),
            (
                f"traffic_source_type,traffic_source_detail,{reach.IMPRESSIONS},{reach.CTR}",
                "5,term," + rate,
            ),
            (
                "end_screen_element_type,end_screen_element_impressions,end_screen_element_clicks",
                "501,100,3",
            ),
            ("traffic_source_type,traffic_source_detail,views", "20,vid2,7"),
        ]
        cols, data = values[int(job)]
        return Mock(
            status_code=200,
            content=(
                prefix + cols + "\n" + f"{day},{self.channel},vid1,{data}\n"
            ).encode(),
        )

    def query(self, params):
        self.analytics.append(params)
        dim = params.get("dimensions", "")
        days = [
            str(d)
            for d in self.days
            if params["startDate"] <= str(d) <= params["endDate"]
        ]
        ids = self.ids if "video" in dim else [None]
        if "filters" in params:
            ids = params["filters"].split("==")[1].split(",")
        if "creatorContentType" in dim and not ids[0]:
            ids = self.ids
        columns = (dim.split(",") if dim else []) + params["metrics"].split(",")
        rows = []
        for day in days if "day" in dim else [None]:
            for vid in ids:
                values = {
                    "day": day,
                    "video": vid,
                    "creatorContentType": "SHORTS"
                    if vid == "vid2"
                    else "VIDEO_ON_DEMAND",
                    "views": self.views if vid else 100,
                    "engagedViews": 9,
                    "estimatedMinutesWatched": 90,
                    "subscribersGained": 2,
                }
                rows.append([values[k] for k in columns])
        return response({"columnHeaders": [{"name": k} for k in columns], "rows": rows})
