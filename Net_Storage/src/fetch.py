"""Download the RRC Form G-3 monthly report series, cached on disk."""
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

INDEX = (
    "https://www.rrc.texas.gov/gas-services/publications-statistics/"
    "gas-storage-statistics/"
)
LINK = re.compile(
    r'<a\b[^>]*href="([^"]+\.pdf)"[^>]*>\s*([A-Za-z]+\s+20\d\d)[^<]*</a>', re.I
)
# The RRC WAF rejects descriptive user agents and bare curl with a 403;
# this exact string is accepted. Keep concurrency low to stay polite.
AGENT = {"User-Agent": "Mozilla/5.0"}
ATTEMPTS = 4


def _get(url):
    for attempt in range(ATTEMPTS):
        try:
            request = urllib.request.Request(url, headers=AGENT)
            return urllib.request.urlopen(request, timeout=90).read()
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError):
            if attempt == ATTEMPTS - 1:
                raise
            time.sleep(2 ** attempt)


def report_urls():
    """{month: url} for every monthly report the index lists."""
    page = _get(INDEX).decode("utf-8", "replace")
    found = {}
    for href, label in LINK.findall(page):
        month = datetime.strptime(label.strip(), "%B %Y").strftime("%Y-%m")
        found[month] = urllib.parse.urljoin(INDEX, href)
    if not found:
        raise ValueError("no report links found; the index layout changed")
    return found


def download(cache_dir, urls=None, workers=2):
    """Cache every report locally and return {month: path}."""
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    urls = urls or report_urls()

    def one(item):
        month, url = item
        path = cache / f"g3-{month}.pdf"
        if not path.exists():
            path.write_bytes(_get(url))
        return month, path

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return dict(pool.map(one, sorted(urls.items())))
