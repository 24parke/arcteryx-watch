#!/usr/bin/env python3
"""Watch Arc'teryx Outlet (US) men's shell and insulated jackets and notify when any colour is in stock in a given size.

Usage:  python3 watch.py [--size M] [--interval 60] [--once]
Phone push (optional): export NTFY_TOPIC=some-unguessable-name, then subscribe to it in the ntfy app.
"""
import argparse, json, os, random, re, subprocess, sys, time
from datetime import datetime

BASE = "https://outlet.arcteryx.com/us/en"
CATEGORIES = [f"{BASE}/c/mens/shell-jackets", f"{BASE}/c/mens/insulated-jackets"]
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json")
NEXT_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def log(msg):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def page_props(url):
    # system curl uses the macOS keychain certs (python.org Python often has none)
    html = subprocess.run(["curl", "-sSL", "--fail", "--max-time", "30", "-A", UA,
                           "-H", "Accept-Language: en-US", url],
                          capture_output=True, text=True, check=True).stdout
    m = NEXT_RE.search(html)
    if not m:
        raise RuntimeError(f"no __NEXT_DATA__ at {url}")
    return json.loads(m.group(1))["props"]["pageProps"]


def in_stock_variants(size):
    """Return {key: description} for every in-stock (product, colour) in `size`."""
    products = {}
    for cat in CATEGORIES:
        pp = page_props(cat)
        items = pp["initialProductList"]
        total = pp.get("initialFilterFacets", {}).get("itemCount", {}).get("count")
        if total and total > len(items):
            log(f"warning: {cat} lists {total} items but page has {len(items)}; some may be missed")
        for item in items:
            products.setdefault(item["slug"], item)  # a product listed in two categories is checked once

    found = {}
    for item in products.values():
        url = f"{BASE}/shop/{item['slug']}"
        try:
            p = page_props(url)["product"]
            p = json.loads(p) if isinstance(p, str) else p
        except Exception as e:
            log(f"  failed {item['name']}: {e}")
            continue
        size_ids = {o["value"] for o in p["sizeOptions"]["options"] if o["label"].upper() == size}
        colours = {c["id"]: c["label"] for c in p["colourOptions"]}
        for v in p["variants"]:
            if v["sizeId"] in size_ids and v.get("stockStatus") not in ("OutOfStock", None):
                key = f"{p['id']}|{v['colourId']}"
                found[key] = (f"{p['name']} – {colours.get(v['colourId'], '?')} – ${v['discountPrice']}"
                              f" ({v['stockStatus']})", url)
        time.sleep(random.uniform(0.5, 1.5))  # be polite between product pages
    return found


LOCAL_MAC = sys.platform == "darwin" and not os.environ.get("CI")


def notify(title, body, url):
    if LOCAL_MAC:
        safe = lambda s: s.replace("\\", "").replace('"', "'")
        subprocess.run(["osascript", "-e",
                        f'display notification "{safe(body)}" with title "{safe(title)}" sound name "Glass"'])
        subprocess.run(["say", title], check=False)
        subprocess.run(["open", url])
    topic = os.environ.get("NTFY_TOPIC")
    if topic:
        try:
            subprocess.run(["curl", "-sS", "--max-time", "15", "-H", f"Title: {title}",
                            "-H", f"Click: {url}", "-H", "Priority: high",
                            "--data-binary", body, f"https://ntfy.sh/{topic}"],
                           capture_output=True, check=True)
        except Exception as e:
            log(f"ntfy failed: {e}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", default="M")
    ap.add_argument("--interval", type=int, default=60, help="seconds between checks")
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    size = a.size.upper()
    if not LOCAL_MAC and not os.environ.get("NTFY_TOPIC"):
        sys.exit("NTFY_TOPIC is not set; there is no way to notify you")

    try:
        seen = set(json.load(open(STATE)))
    except Exception:
        seen = set()

    while True:
        try:
            now = in_stock_variants(size)
            new = {k: v for k, v in now.items() if k not in seen}
            for k, (desc, url) in new.items():
                log(f"IN STOCK ({size}): {desc}  {url}")
                notify(f"Arc'teryx Outlet: size {size} available", desc, url)
            gone = seen - now.keys()
            if gone:
                log(f"{len(gone)} previously available item(s) sold out again")
            seen = set(now)
            json.dump(sorted(seen), open(STATE, "w"))
            log(f"checked: {len(now)} colourway(s) in stock in {size}, {len(new)} new")
        except Exception as e:
            log(f"check failed: {e}")
            if a.once:
                sys.exit(1)  # makes the GitHub run fail visibly (and email you) instead of going quiet
        if a.once:
            break
        time.sleep(a.interval + random.uniform(0, 10))


if __name__ == "__main__":
    main()
