"""
OLX -> Telegram: нові вакансії в Любліні автоматично публікуються в групу LUBLIN_INFO, гілка «Робота».

Змінні середовища:
  TG_TOKEN    - токен бота від @BotFather (зберігається в GitHub Secrets)

Запуск:  python bot.py          (одна перевірка, для GitHub Actions / cron)
         python bot.py --loop   (працює постійно, перевіряє кожні 5 хв)
"""
import json
import os
import sys
import time
from pathlib import Path

import requests

CITY_ID = 10119        # Lublin
CATEGORY_ID = 4        # Praca (вакансії)
CHECK_EVERY = 300      # секунд, для режиму --loop
SEEN_FILE = Path(__file__).with_name("seen.json")
MAX_SEEN = 2000        # скільки останніх id пам'ятати

TG_TOKEN = os.environ["TG_TOKEN"]
# Група LUBLIN_INFO (@LublinInfo), гілка «Робота» (id 3)
TG_CHAT_ID = os.environ.get("TG_CHAT_ID") or "-1003712652197"
TG_THREAD_ID = os.environ.get("TG_THREAD_ID") or "3"

HEADERS = {"User-Agent": "Mozilla/5.0 (lublin-jobs-bot)"}


def fetch_offers(limit=40):
    r = requests.get(
        "https://www.olx.pl/api/v1/offers/",
        params={
            "offset": 0,
            "limit": limit,
            "category_id": CATEGORY_ID,
            "city_id": CITY_ID,
            "sort_by": "created_at:desc",
        },
        headers=HEADERS,
        timeout=30,
    )
    r.raise_for_status()
    return r.json().get("data", [])


def salary_text(offer):
    for p in offer.get("params", []):
        if p.get("key") == "salary":
            v = p.get("value") or {}
            lo, hi = v.get("from"), v.get("to")
            cur = v.get("currency", "PLN")
            per = {"monthly": "/міс", "hourly": "/год"}.get(v.get("type"), "")
            gross = " брутто" if v.get("gross") else " нетто" if v.get("gross") is False else ""
            if lo and hi and lo != hi:
                return f"{lo:g}–{hi:g} {cur}{per}{gross}"
            if lo or hi:
                return f"{(lo or hi):g} {cur}{per}{gross}"
    return None


def translate(text, target="uk"):
    """Безкоштовний переклад через Google Translate (без ключа).
    Якщо переклад не вдався — повертає оригінал."""
    if not text:
        return text
    try:
        r = requests.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "pl", "tl": target, "dt": "t", "q": text},
            headers=HEADERS,
            timeout=20,
        )
        r.raise_for_status()
        return "".join(part[0] for part in r.json()[0] if part[0]).strip() or text
    except Exception as e:
        print("Переклад не вдався:", e)
        return text


def short_description(offer, limit=350):
    import re
    desc = offer.get("description") or ""
    desc = re.sub(r"<[^>]+>", " ", desc)          # прибрати HTML
    desc = re.sub(r"\s+", " ", desc).strip()
    if len(desc) > limit:
        desc = desc[:limit].rsplit(" ", 1)[0] + "…"
    return desc


def format_message(offer):
    title = offer.get("title", "").strip()
    url = offer.get("url", "")
    title_uk = translate(title)
    lines = [f"💼 <b>{escape(title_uk)}</b>"]
    if title_uk != title:
        lines.append(f"<i>🇵🇱 {escape(title)}</i>")
    sal = salary_text(offer)
    if sal:
        lines.append(f"💰 {sal}")
    district = (offer.get("location") or {}).get("district") or {}
    place = "Lublin" + (f", {district['name']}" if district.get("name") else "")
    lines.append(f"📍 {escape(place)}")
    desc = short_description(offer)
    if desc:
        lines.append(f"\n{escape(translate(desc))}")
    lines.append(f'\n<a href="{url}">Переглянути на OLX</a>')
    return "\n".join(lines)


def escape(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def send(text):
    r = requests.post(
        f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
        data={
            "chat_id": TG_CHAT_ID,
            "message_thread_id": TG_THREAD_ID,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": "false",
        },
        timeout=30,
    )
    if r.status_code == 429:  # ліміт Telegram — почекати і повторити
        time.sleep(r.json().get("parameters", {}).get("retry_after", 5) + 1)
        return send(text)
    if not r.ok:
        print("Telegram error:", r.status_code, r.text)
    r.raise_for_status()


def load_seen():
    if SEEN_FILE.exists():
        return json.loads(SEEN_FILE.read_text())
    return None


def save_seen(ids):
    SEEN_FILE.write_text(json.dumps(ids[-MAX_SEEN:]))


def check_once():
    offers = fetch_offers()
    seen = load_seen()

    if seen is None:
        # Перший запуск: запам'ятати поточні оголошення, нічого не публікувати
        save_seen([o["id"] for o in offers][::-1])
        print(f"Перший запуск: запам'ятав {len(offers)} оголошень")
        return

    seen_set = set(seen)
    new = [o for o in offers if o["id"] not in seen_set]
    for offer in reversed(new):  # від старіших до новіших
        send(format_message(offer))
        seen.append(offer["id"])
        save_seen(seen)
        time.sleep(3)
    save_seen(seen)
    print(f"Опубліковано нових: {len(new)}")


if __name__ == "__main__":
    if "--loop" in sys.argv:
        while True:
            try:
                check_once()
            except Exception as e:
                print("Помилка:", e)
            time.sleep(CHECK_EVERY)
    else:
        check_once()
