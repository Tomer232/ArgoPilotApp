"""A fake Open-Meteo for the UI test: the same fixed forecast for any point, starting today.

Answers GET /v1/forecast (any query) with `forecast_days` days (default 7) of ET0 and rain,
in the shape weather-service parses (provider.py). The days start today in UTC and the
answer says utc_offset_seconds = 0, so weather-service's "today" is the same day.
Also answers GET /health, so Playwright knows when it is up.

Usage: python3 fake-open-meteo.py [port]   (default 8901). Standard library only.
"""

import datetime
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ET0_MM = 4.0  # every day: a warm, dry day, so the soil dries and the plan has something to do
RAIN_MM = 0.0
DEFAULT_DAYS = 7


def forecast_body(days: int) -> dict:
    """The Open-Meteo answer for `days` days starting today (UTC)."""
    today = datetime.datetime.now(datetime.timezone.utc).date()
    dates = [(today + datetime.timedelta(days=n)).isoformat() for n in range(days)]
    return {
        "latitude": 31.25,
        "longitude": 34.75,
        "utc_offset_seconds": 0,
        "timezone": "GMT",
        "daily_units": {"time": "iso8601", "et0_fao_evapotranspiration": "mm", "precipitation_sum": "mm"},
        "daily": {
            "time": dates,
            "et0_fao_evapotranspiration": [ET0_MM] * days,
            "precipitation_sum": [RAIN_MM] * days,
        },
    }


class Handler(BaseHTTPRequestHandler):
    """GET /v1/forecast gives the forecast, GET /health gives ok, anything else 404."""

    def do_GET(self):
        """Answer one GET request."""
        url = urlparse(self.path)
        if url.path == "/v1/forecast":
            days = int(parse_qs(url.query).get("forecast_days", [DEFAULT_DAYS])[0])
            self.send_json(200, forecast_body(days))
        elif url.path == "/health":
            self.send_json(200, {"status": "ok"})
        else:
            self.send_json(404, {"error": True, "reason": "not found"})

    def send_json(self, status: int, body: dict):
        """Send `body` as JSON with the given status."""
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    """Serve on 127.0.0.1 until stopped."""
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8901
    print(f"fake Open-Meteo on http://127.0.0.1:{port}/v1/forecast", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
