#!/usr/bin/env python3
"""Linbai free-app Telegram bot. Stdlib only.

Env: BOT_TOKEN (required), PORT (health server, default 8080),
CHECK_INTERVAL seconds between feed checks (default 600).
Commands: /start subscribe, /free latest iOS free apps, /more latest
freebies (Epic etc.), /stop unsubscribe. New feed items are pushed to
subscribers once (dedupe by link, state in state.json).
"""
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, HTTPServer

TOKEN = os.environ.get("BOT_TOKEN", "")
PORT = int(os.environ.get("PORT", "8080"))
INTERVAL = int(os.environ.get("CHECK_INTERVAL", "600"))
STATE_FILE = os.environ.get("STATE_FILE", "state.json")
FEEDS = {
    "free": ("iOS 限免", [
        "https://apps.oodata.net/rss.xml",
        "https://free.apprcn.com/category/ios/feed/",
    ]),
    "more": ("免费福利", ["https://free.apprcn.com/feed/"]),
}
UA = {"User-Agent": "Mozilla/5.0 (compatible; LinbaiBot/1.0)"}

lock = threading.Lock()
state = {"subscribers": [], "seen": []}


def load_state():
    global state
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            state = json.load(f)
    except Exception:
        pass


def save_state():
    with lock:
        state["seen"] = state["seen"][-500:]
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f)
        os.replace(tmp, STATE_FILE)


def fetch_feed(urls, limit=10):
    if isinstance(urls, str):
        urls = [urls]
    last_err = None
    for url in urls:
        try:
            return _fetch_one(url, limit)
        except Exception as e:
            print("feed failed", url, e, flush=True)
            last_err = e
    raise last_err


def _fetch_one(url, limit=10):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=15) as resp:
        root = ET.fromstring(resp.read())
    items = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        raw = ET.tostring(item, encoding="unicode")
        m = re.search(r"apps\.apple\.com/(?:[a-z]{2}/)?app/(?:[^\"/]+/)?id(\d+)", raw)
        if title and link:
            items.append({"title": re.sub(r"\s+", " ", title), "link": link,
                          "app_id": m.group(1) if m else None})
        if len(items) >= limit:
            break
    return items


def tg(method, **params):
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{TOKEN}/{method}", data=data, headers=UA
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def send(chat_id, text):
    try:
        tg("sendMessage", chat_id=chat_id, text=text,
           disable_web_page_preview="true")
    except Exception as e:
        print("send failed", chat_id, e, flush=True)


def lookup_app(app_id):
    for country in ("cn", "us"):
        try:
            url = f"https://itunes.apple.com/lookup?id={app_id}&country={country}"
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.load(resp)
            if data.get("resultCount"):
                return data["results"][0]
        except Exception as e:
            print("lookup failed", app_id, e, flush=True)
    return None


def send_item(chat_id, label, it):
    """Send one item as photo + caption when possible, else text."""
    caption = f"【{label}】{it['title']}\n{it['link']}"
    photo = None
    if it.get("app_id"):
        app = lookup_app(it["app_id"])
        if app:
            shots = app.get("screenshotUrls") or []
            photo = shots[0] if shots else app.get("artworkUrl512")
            price = app.get("formattedPrice", "")
            store = f"https://apps.apple.com/cn/app/id{it['app_id']}"
            caption = (f"【{label}】{it['title']}\n"
                       f"现价：{price}\n下载：{store}\n详情：{it['link']}")
    if photo:
        try:
            tg("sendPhoto", chat_id=chat_id, photo=photo,
               caption=caption[:1024])
            return
        except Exception as e:
            print("sendPhoto failed", e, flush=True)
    send(chat_id, caption)


def format_items(label, items):
    lines = [f"【{label}】最新 {len(items)} 条"]
    for it in items:
        lines.append(f"• {it['title']}\n{it['link']}")
    return "\n\n".join(lines)


def handle_message(msg):
    chat_id = msg["chat"]["id"]
    text = (msg.get("text") or "").strip()
    cmd = text.split()[0].split("@")[0].lower() if text else ""
    if cmd == "/start":
        if chat_id not in state["subscribers"]:
            state["subscribers"].append(chat_id)
            save_state()
        send(chat_id, "已订阅 ✅\n每 5 分钟自动查 iOS 限免和免费福利，有新的就推给你。\n"
                      "/free 最新限免\n/more 最新福利\n/stop 取消订阅")
    elif cmd == "/stop":
        if chat_id in state["subscribers"]:
            state["subscribers"].remove(chat_id)
            save_state()
        send(chat_id, "已取消订阅，发 /start 可重新订阅。")
    elif cmd in ("/free", "/more"):
        key = cmd[1:]
        label, url = FEEDS[key]
        send(chat_id, "查一下，稍等…")
        try:
            for it in fetch_feed(url, 3):
                send_item(chat_id, label, it)
        except Exception as e:
            send(chat_id, f"暂时查不到，稍后再试。（{e}）")
    elif cmd == "/help":
        send(chat_id, "/free 最新限免\n/more 最新福利\n/start 订阅推送\n/stop 取消订阅")


def poll_loop():
    offset = 0
    while True:
        try:
            result = tg("getUpdates", offset=offset, timeout=50)
            for upd in result.get("result", []):
                offset = upd["update_id"] + 1
                if "message" in upd:
                    handle_message(upd["message"])
        except Exception as e:
            print("poll error", e, flush=True)
            time.sleep(10)


def check_loop():
    first = True
    while True:
        for key, (label, url) in FEEDS.items():
            try:
                items = fetch_feed(url, 10)
            except Exception as e:
                print("feed error", key, e, flush=True)
                continue
            new = [it for it in items if it["link"] not in state["seen"]]
            for it in items:
                if it["link"] not in state["seen"]:
                    state["seen"].append(it["link"])
            save_state()
            if new and not first and state["subscribers"]:
                for chat_id in list(state["subscribers"]):
                    for it in new[:5]:
                        send_item(chat_id, label + " · 新上架", it)
            print(f"checked {key}: {len(items)} items, {len(new)} new",
                  flush=True)
        first = False
        time.sleep(INTERVAL)


class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def main():
    if not TOKEN:
        raise SystemExit("BOT_TOKEN env is required")
    load_state()
    threading.Thread(target=poll_loop, daemon=True).start()
    threading.Thread(target=check_loop, daemon=True).start()
    print(f"bot running, health on :{PORT}", flush=True)
    HTTPServer(("0.0.0.0", PORT), Health).serve_forever()


if __name__ == "__main__":
    main()
