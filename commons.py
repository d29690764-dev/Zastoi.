"""Поиск и загрузка реальных фотографий с Wikimedia Commons (+ кэш и атрибуция)."""
from __future__ import annotations

import hashlib
import html
import io
import json
import re
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import requests
from PIL import Image, ImageOps

API = "https://commons.wikimedia.org/w/api.php"
UA = "ZastoiDeck/1.0 (educational presentation; GitHub Actions)"
TIMEOUT = 60
IMG_EXT = (".jpg", ".jpeg", ".png")
MAX_SIDE = 2200
MIN_W, MIN_H = 700, 480

BAD = re.compile(
    r"(map|diagram|chart|plan_|_plan|logo|coat_of_arms|flag_of|stamp|coin|banknote|"
    r"signature|autograph|blank|icon|svg|drawing|painting|portrait_painting|scheme|"
    r"locator|locator_map|order_of|ribbon|medal)", re.I)
GOOD = re.compile(r"(19[5-9]\d|20[0-2]\d|bundesarchiv|ria|tass|fond|archive|photo)", re.I)
TAGS = re.compile(r"<[^>]+>")


def clean(value: Optional[str], limit: int = 90) -> str:
    if not value:
        return ""
    text = html.unescape(TAGS.sub(" ", value))
    text = re.sub(r"\s+", " ", text).strip(" .;,")
    return text if len(text) <= limit else text[:limit - 1] + "…"


@dataclass
class Photo:
    label: str
    caption: str
    title: str
    page: str
    path: str
    width: int
    height: int
    author: str
    license: str
    date: str


class Commons:
    def __init__(self, cache_dir: Path, offline: bool = False, refresh: bool = False):
        self.cache = Path(cache_dir)
        self.img_dir = self.cache / "img"
        self.img_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.cache / "manifest.json"
        self.offline, self.refresh = offline, refresh
        self.manifest: Dict[str, dict] = {}
        if self.manifest_path.exists() and not refresh:
            self.manifest = json.loads(self.manifest_path.read_text("utf-8"))
        self.used: set[str] = set()
        self._cats: Dict[str, Optional[str]] = {}
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA})

    # ---------- HTTP ----------
    def _get(self, params: dict, tries: int = 4) -> dict:
        if self.offline:
            raise RuntimeError("offline mode")
        params = {"format": "json", "formatversion": 2, **params}
        for attempt in range(tries):
            try:
                resp = self.session.get(API, params=params, timeout=TIMEOUT)
                if resp.status_code in (429, 500, 502, 503, 504):
                    time.sleep(2 ** attempt)
                    continue
                resp.raise_for_status()
                return resp.json()
            except Exception:
                if attempt == tries - 1:
                    raise
                time.sleep(2 ** attempt)
        return {}

    def _download(self, url: str) -> Path:
        digest = hashlib.sha1(url.encode()).hexdigest()[:16]
        raw = self.img_dir / (digest + ".bin")
        if not raw.exists():
            last = None
            for attempt in range(4):
                try:
                    with self.session.get(url, timeout=TIMEOUT, stream=True) as resp:
                        resp.raise_for_status()
                        with raw.open("wb") as fh:
                            for chunk in resp.iter_content(1 << 16):
                                fh.write(chunk)
                    last = None
                    break
                except Exception as exc:
                    last = exc
                    time.sleep(2 ** attempt)
            if last is not None:
                raise last
        return raw

    @staticmethod
    def _prepare(raw: Path) -> tuple[Path, int, int]:
        out = raw.with_suffix(".jpg")
        with Image.open(raw) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode != "RGB":
                im = im.convert("RGB")
            if max(im.size) > MAX_SIDE:
                ratio = MAX_SIDE / max(im.size)
                im = im.resize((max(1, int(im.width * ratio)), max(1, int(im.height * ratio))),
                               Image.LANCZOS)
            im.save(out, "JPEG", quality=90, optimize=True)
            return out, im.width, im.height

    # ---------- API helpers ----------
    def _info(self, titles: Sequence[str]) -> List[dict]:
        result: List[dict] = []
        titles = list(titles)[:50]
        for i in range(0, len(titles), 20):
            data = self._get({
                "action": "query", "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata",
                "iiurlwidth": 1800, "titles": "|".join(titles[i:i + 20]),
            })
            for page in data.get("query", {}).get("pages", []):
                for info in page.get("imageinfo", []) or []:
                    info["_title"] = page.get("title", "")
                    result.append(info)
            time.sleep(0.15)
        return result

    def _search(self, query: str, limit: int = 24) -> List[str]:
        data = self._get({"action": "query", "list": "search", "srnamespace": 6,
                          "srlimit": limit, "srsearch": query})
        return [r["title"] for r in data.get("query", {}).get("search", [])]

    def _resolve_category(self, name: str) -> Optional[str]:
        if name in self._cats:
            return self._cats[name]
        found = None
        try:
            data = self._get({"action": "query", "list": "search", "srnamespace": 14,
                              "srlimit": 5, "srsearch": name})
            for row in data.get("query", {}).get("search", []):
                title = row["title"]
                if title.lower().replace("category:", "") == name.lower():
                    found = title
                    break
            if not found:
                rows = data.get("query", {}).get("search", [])
                found = rows[0]["title"] if rows else None
        except Exception:
            found = None
        self._cats[name] = found
        return found

    def _category_files(self, category: str, limit: int = 60) -> List[str]:
        data = self._get({"action": "query", "list": "categorymembers", "cmtitle": category,
                          "cmtype": "file", "cmsort": "timestamp", "cmdir": "desc",
                          "cmlimit": limit})
        return [m["title"] for m in data.get("query", {}).get("categorymembers", [])]

    @staticmethod
    def _score(info: dict) -> float:
        title = info.get("_title", "")
        if BAD.search(title):
            return -100.0
        score = 0.0
        if info.get("mime") == "image/jpeg":
            score += 3
        if GOOD.search(title):
            score += 4
        meta = info.get("extmetadata", {}) or {}
        date = clean(meta.get("DateTimeOriginal", {}).get("value", ""), 40)
        if re.search(r"19[6-8]\d", date):
            score += 3
        width = info.get("width") or 0
        score += 2 if width >= 1600 else (1 if width >= 1000 else 0)
        return score

    def _candidates(self, titles: Sequence[str]) -> List[dict]:
        titles = [t for t in titles
                  if t.lower().endswith(IMG_EXT) and t not in self.used and not BAD.search(t)]
        if not titles:
            return []
        infos = [i for i in self._info(titles)
                 if (i.get("width") or 0) >= MIN_W and (i.get("height") or 0) >= MIN_H]
        infos.sort(key=lambda i: (-self._score(i), i.get("_title", "")))
        return infos

    def _make(self, label: str, caption: str, info: dict) -> Optional[Photo]:
        url = info.get("thumburl") or info.get("url")
        if not url:
            return None
        try:
            raw = self._download(url)
            path, width, height = self._prepare(raw)
        except Exception as exc:
            print(f"    ! не удалось скачать {info.get('_title')}: {exc}")
            return None
        meta = info.get("extmetadata", {}) or {}
        title = info.get("_title", "")
        return Photo(
            label=label, caption=caption, title=title,
            page=info.get("descriptionurl") or "https://commons.wikimedia.org/wiki/" + title.replace(" ", "_"),
            path=str(path), width=width, height=height,
            author=clean(meta.get("Artist", {}).get("value"), 80) or "автор не указан",
            license=clean(meta.get("LicenseShortName", {}).get("value"), 40) or "см. страницу файла",
            date=clean(meta.get("DateTimeOriginal", {}).get("value"), 40) or "—",
        )

    def _try_titles(self, label, caption, titles) -> Optional[Photo]:
        for info in self._candidates(titles):
            photo = self._make(label, caption, info)
            if photo:
                self.used.add(photo.title)
                return photo
        return None

    # ---------- public ----------
    def fetch(self, spec: dict) -> Optional[Photo]:
        label, caption = spec["label"], spec.get("caption", "")
        cached = self.manifest.get(label)
        if cached and Path(cached["path"]).exists():
            self.used.add(cached["title"])
            return Photo(**cached)
        if self.offline:
            return None

        photo = None
        if spec.get("files"):
            photo = self._try_titles(label, caption, spec["files"])
        for category in spec.get("cats", []):
            if photo:
                break
            resolved = self._resolve_category(category)
            if resolved:
                photo = self._try_titles(label, caption, self._category_files(resolved))
        for query in spec.get("queries", []):
            if photo:
                break
            photo = self._try_titles(label, caption, self._search(query))

        if photo:
            self.manifest[label] = asdict(photo)
            self.save_manifest()
            return photo
        print(f"    ! фото не найдено: {label}")
        return None

    def save_manifest(self) -> None:
        self.manifest_path.write_text(json.dumps(self.manifest, ensure_ascii=False, indent=2), "utf-8")0
