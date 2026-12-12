"""Verify the public assets over HTTP in the locally built NGINX image."""

import json
import subprocess
import time
import unittest
import urllib.request
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        href = dict(attrs).get("href", "")
        if tag == "a" and href.endswith(".json"):
            self.links.append(href)


class PublicSiteTests(unittest.TestCase):
    def test_packaged_exports(self):
        image = subprocess.check_output(
            ["docker", "build", "--quiet", str(ROOT)], text=True, timeout=120
        ).strip()
        container = subprocess.check_output(
            ["docker", "run", "-d", "-p", "127.0.0.1::8080", image], text=True, timeout=30
        ).strip()
        self.addCleanup(subprocess.run, ["docker", "rm", "-f", container], check=True, capture_output=True)
        address = subprocess.check_output(["docker", "port", container, "8080/tcp"], text=True).strip()
        self.assertRegex(address, r"^127\.0\.0\.1:\d+$")
        base = f"http://{address}/"
        client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for attempt in range(50):
            try:
                with client.open(base, timeout=2) as response:
                    page = response.read()
                break
            except OSError:
                if attempt == 49:
                    raise
                time.sleep(0.1)
        self.assertEqual(page, (ROOT / "index.html").read_bytes())
        links = Links()
        links.feed(page.decode())
        self.assertCountEqual(links.links, ["baseline-run.json", "agent-comparison.json"])
        for link in links.links:
            with self.subTest(link=link), client.open(base + link, timeout=2) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers.get_content_type(), "application/json")
                body = response.read()
                self.assertEqual(body, (ROOT / link).read_bytes())
                self.assertIsInstance(json.loads(body), dict)
