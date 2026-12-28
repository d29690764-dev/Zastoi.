"""Получение изображений строго по заданным источникам: локальный файл → точный файл
Commons → главное изображение конкретной статьи Википедии. Никакого поиска."""
from __future__ import annotations

import hashlib
import html
import json
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

import requests
from PIL import Image, ImageOps

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
WIKI_API = {"ru": "https://ru.wikipedia.org/w/api.php",
            "en": "https://en.wikipedia.org/w/api.php"}
UA = "ZastoiDeck/2.0 (educational presentation; fixed image sources)"
TIMEOUT = 20
MAX_SIDE = 2000
MIN_W, MIN_H = 400, 300

REJECT = re.compile(r"(logo|emblem|coat_of_arms|flag_of|_flag|map|diagram|chart|graph|"
                    r"poster|cover|\.svg|icon|stamp|ribbon|order_of|scheme|plan_|"
                    r"locator|signature|blank)", re.I)
TAGS = re.compile(r"<[^>]+>")


def clean(value: Optional[str], limit: int = 90) -> str:
    if not value:
        return ""
    text = html.unescape(TAGS.sub(" ", value))
    text = re.sub(r"\s+", " ", text).strip(" .;,")
    return text if len(text) <= limit else text[:limit - 1] + "…"


@dataclass
class Photo:
    key: str
    caption: str
    title: str
    page: str
    path: str
    width: int
    height: int
    author: str
    license: str
    date: str
    origin: str


class WikiImages:
    def __init__(self, cache_dir: Path, images_dir: Path,
                 offline: bool = False, refresh: bool = False):
        self.cache = Path(cache_dir)
        self.img_dir = self.cache / "img"
        self.img_dir.mkdir(parents=True, exist_ok=True)
        self.images_dir = Path(images_dir)
        self.manifest_path = self.cache / "manifest.json"
        self.offline, self.refresh = offline, refresh
        self.manifest: dict[str, dict] = {}
        if self.manifest_path.exists() and not refresh:
            try:
                self.manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            except Exception:
                self.manifest = {}
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA})

    # ---------- сеть ----------
    def _get(self, url: str, params: dict, tries: int = 3) -> dict:
        if self.offline:
            return {}
        payload = {"format": "json", "formatversion": 2, **params}
        for attempt in range(tries):
            try:
                resp = self.session.get(url, params=payload, timeout=TIMEOUT)
                if resp.status_code in (429, 500, 502, 503, 504):
                    time.sleep(1.5 * (attempt + 1))
                    continue
                resp.raise_for_status()
                data = resp.json()
                time.sleep(0.1)
                return data
            except Exception as exc:
                if attempt == tries - 1:
                    print(f"    ! сеть: {exc}", flush=True)
                    return {}
                time.sleep(1.5 * (attempt + 1))
        return {}

    def _download(self, url: str) -> Path:
        raw = self.img_dir / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".bin")
        if raw.exists() and raw.stat().st_size > 0:
            return raw
        for attempt in range(3):
            try:
                with self.session.get(url, timeout=TIMEOUT, stream=True) as resp:
                    resp.raise_for_status()
                    with raw.open("wb") as fh:
                        for chunk in resp.iter_content(1 << 16):
                            fh.write(chunk)
                return raw
            except Exception:
                raw.unlink(missing_ok=True)
                if attempt == 2:
                    raise
                time.sleep(1.5 * (attempt + 1))
        return raw

    @staticmethod
    def _prepare(raw: Path) -> tuple[Path, int, int]:
        try:
            with Image.open(raw) as im:
                im = ImageOps.exif_transpose(im)
                if im.mode != "RGB":
                    im = im.convert("RGB")
                if max(im.size) > MAX_SIDE:
                    k = MAX_SIDE / max(im.size)
                    im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))),
                                   Image.Resampling.LANCZOS)
                out = raw.with_suffix(".jpg")
                im.save(out, "JPEG", quality=92, optimize=True)
                return out, im.width, im.height
        except Exception:
            raw.unlink(missing_ok=True)
            raise

    # ---------- источники ----------
    def _page_image(self, lang: str, article: str) -> Optional[str]:
        data = self._get(WIKI_API[lang], {"action": "query", "prop": "pageimages",
                                         "piprop": "original|name", "titles": article,
                                         "redirects": 1})
        for page in data.get("query", {}).get("pages", []):
            if page.get("missing"):
                continue
            name = page.get("pageimage")
            if name:
                return name if name.startswith("File:") else "File:" + name
        return None

    def _commons_info(self, file_title: str) -> Optional[dict]:
        data = self._get(COMMONS_API, {"action": "query", "prop": "imageinfo",
                                       "iiprop": "url|size|mime|extmetadata",
                                       "iiurlwidth": 1600, "titles": file_title})
        for page in data.get("query", {}).get("pages", []):
            if page.get("missing"):
                continue
            infos = page.get("imageinfo") or []
            if infos:
                return infos[0]
        return None

    def _build(self, key: str, caption: str, file_title: str, info: dict) -> Optional[Photo]:
        if REJECT.search(file_title):
            print(f"    · отклонено (не фото): {file_title}", flush=True)
            return None
        if (info.get("width") or 0) < MIN_W or (info.get("height") or 0) < MIN_H:
            print(f"    · отклонено (мелкое): {file_title}", flush=True)
            return None
        url = info.get("thumburl") or info.get("url")
        if not url:
            return None
        try:
            path, width, height = self._prepare(self._download(url))
        except Exception as exc:
            print(f"    ! загрузка не удалась: {file_title} ({exc})", flush=True)
            return None
        meta = info.get("extmetadata", {}) or {}
        return Photo(
            key=key, caption=caption, title=file_title,
            page=info.get("descriptionurl") or
                 "https://commons.wikimedia.org/wiki/" + file_title.replace(" ", "_"),
            path=str(path), width=width, height=height,
            author=clean(meta.get("Artist", {}).get("value"), 80) or "автор не указан",
            license=clean(meta.get("LicenseShortName", {}).get("value"), 40) or "см. страницу",
            date=clean(meta.get("DateTimeOriginal", {}).get("value"), 40) or "—",
            origin="commons",
        )

    def _local(self, key: str, caption: str) -> Optional[Photo]:
        for ext in (".jpg", ".jpeg", ".png", ".webp"):
            src = self.images_dir / (key + ext)
            if src.exists():
                try:
                    path, width, height = self._prepare(src)
                except Exception as exc:
                    print(f"    ! локальный файл повреждён: {src} ({exc})", flush=True)
                    return None
                return Photo(key=key, caption=caption, title=src.name, page=str(src),
                             path=str(path), width=width, height=height,
                             author="локальный файл", license="задана пользователем",
                             date="—", origin="local")
        return None

    # ---------- публичное ----------
    def resolve(self, spec: dict) -> Optional[Photo]:
        key, caption = spec["key"], spec["caption"]

        local = self._local(key, caption)
        if local:
            return local

        cached = self.manifest.get(key)
        if cached and Path(cached["path"]).exists():
            return Photo(**cached)
        if self.offline:
            return None

        photo = None
        if spec.get("file"):
            info = self._commons_info(spec["file"])
            if info:
                photo = self._build(key, caption, spec["file"], info)
        for lang in ("ru", "en"):
            if photo:
                break
            article = spec.get(lang)
            if not article:
                continue
            file_title = self._page_image(lang, article)
            if not file_title:
                continue
            info = self._commons_info(file_title)
            if not info:
                print(f"    · нет на Commons: {file_title}", flush=True)
                continue
            photo = self._build(key, caption, file_title, info)

        if photo:
            self.manifest[key] = asdict(photo)
            self.save()
            return photo
        print(f"    ! НЕ НАЙДЕНО: {key} ({caption})", flush=True)
        return None

    def save(self) -> None:
        self.manifest_path.write_text(
            json.dumps(self.manifest, ensure_ascii=False, indent=2), encoding="utf-8")
