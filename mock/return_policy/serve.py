"""Serve the mock return policy page locally.

Usage:
  1. python serve.py
  2. In another terminal: ngrok http 8765
  3. Copy the ngrok HTTPS URL (e.g. https://abc123.ngrok-free.app/return-policy.html)
  4. Set POLICY_PAGE_URL in agentcore/.env.local and agentcore/agentcore.json
"""

from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

PORT = 8765
ROOT = Path(__file__).resolve().parent


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)


if __name__ == "__main__":
    server = HTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Serving return policy at http://localhost:{PORT}/return-policy.html")
    print("Expose with: ngrok http", PORT)
    server.serve_forever()
