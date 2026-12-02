# -*- coding: utf-8 -*-
"""
Local Music — локальный музыкальный клиент для Windows.

Цель этой версии:
    - аккуратная десктопная компоновка в духе Яндекс Музыки;
    - универсальный первый запуск: выбор папки с музыкой;
    - переносимая библиотека: в БД хранится относительный путь к файлу;
    - SQLite индексирует метаданные и технические параметры;
    - обложки извлекаются во время сканирования в отдельный локальный кэш;
    - GUI никогда не читает MP3/M4A напрямую для показа обложек;
    - изображения декодируются Pillow, а не Qt image plugins;
    - фоновые задачи через QThreadPool;
    - поиск, сортировка, фильтр жанра, направление сортировки;
    - альбомы, библиотека, страница альбома, текущий трек;
    - очередь, shuffle, repeat, перемотка, громкость;
    - горячие клавиши и контекстное меню треков;
    - изменение папки и фоновая пересборка библиотеки;
    - автоматический ярлык на рабочем столе;
    - воспроизведение локальных аудиоформатов через VLC; метаданные через Mutagen.

Зависимости:
    pip install -r requirements.txt

Для разработки нужен установленный VLC Media Player.
Для EXE BAT-скрипт пытается скопировать libVLC и plugins из установленного VLC
рядом с программой, поэтому конечному пользователю VLC ставить не обязательно,
если сборка выполнена на машине, где VLC уже установлен.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import queue
import random
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime
from collections import OrderedDict
from pathlib import Path
from typing import Optional

from mutagen import File as MutagenFile
from artwork_fetcher import find_cover_bytes
from playback_resume import find_saved_track_index, saved_resume_position_ms
from yearly_recap import fetch_available_years, fetch_yearly_recap

# ============================================================================
# ПУТИ И НАСТРОЙКИ ПРИЛОЖЕНИЯ
# ============================================================================

APP_NAME = "Local Music"
APP_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "LocalMusic"
APP_DIR.mkdir(parents=True, exist_ok=True)
SETTINGS_PATH = APP_DIR / "settings.json"
DB_PATH = APP_DIR / "music_collection.db"
COVER_CACHE_DIR = APP_DIR / "covers"
COVER_CACHE_DIR.mkdir(parents=True, exist_ok=True)
ICON_PATH = APP_DIR / "local_music.ico"

AUDIO_EXTENSIONS = {
    ".mp3", ".m4a", ".flac", ".wav", ".ogg", ".opus",
    ".wma", ".aac", ".ape", ".aif", ".aiff", ".alac",
}
COVER_FILENAMES = (
    "cover.jpg", "cover.jpeg", "cover.png", "cover.webp",
    "folder.jpg", "folder.jpeg", "folder.png", "folder.webp",
    "front.jpg", "front.jpeg", "front.png", "front.webp",
    "album.jpg", "album.jpeg", "album.png", "album.webp",
)

# Визуальные размеры намеренно умеренные: никаких гигантских плиток на 27-дюймовом
# мониторе, но при этом элементы управления остаются удобными на ноутбуке.
SIDEBAR_WIDTH = 240
BOTTOM_PLAYER_HEIGHT = 100
ALBUM_CARD_WIDTH = 230
ALBUM_CARD_HEIGHT = 314
ALBUM_COVER_SIZE = 210
TRACK_ROW_HEIGHT = 72
TRACK_BATCH = 90
ALBUM_BATCH = 30

# Палитра — близкая к современной тёмной схеме музыкальных клиентов.
BG = "#111114"
BG_DEEP = "#0c0c0f"
SURFACE = "#19191d"
SURFACE_HOVER = "#25252a"
SURFACE_ACTIVE = "#303035"
SURFACE_SOFT = "#151518"
BORDER = "#303036"
TEXT = "#ffffff"
MUTED = "#b8b8c0"
DIM = "#8c8c96"
ACCENT = "#ffdf00"
ACCENT_HOVER = "#ffe84a"
ACCENT_PRESSED = "#e6c900"
SUCCESS = "#a6df4f"
DANGER = "#ff6666"

# Genre labels are translated for display only. Original tag values remain
# unchanged in SQLite and are used for filtering, so custom genres are preserved.
GENRE_TRANSLATIONS = {
    "acoustic": "Акустика",
    "alternative": "Альтернатива",
    "alternative & punk": "Альтернатива и панк",
    "alternative rock": "Альтернативный рок",
    "ambient": "Эмбиент",
    "ambient techno": "Эмбиент-техно",
    "anime": "Аниме",
    "blues": "Блюз",
    "bluegrass": "Блюграсс",
    "bossa nova": "Босса-нова",
    "breakbeat": "Брейкбит",
    "children": "Детская музыка",
    "children's music": "Детская музыка",
    "chillout": "Чилаут",
    "classical": "Классическая музыка",
    "club": "Клубная музыка",
    "comedy": "Юмор",
    "country": "Кантри",
    "country rock": "Кантри-рок",
    "dance": "Танцевальная музыка",
    "dance pop": "Танцевальный поп",
    "darkwave": "Дарквейв",
    "death metal": "Дэт-метал",
    "disco": "Диско",
    "downtempo": "Даунтемпо",
    "drill": "Дрилл",
    "drum & bass": "Драм-н-бейс",
    "drum and bass": "Драм-н-бейс",
    "dubstep": "Дабстеп",
    "easy listening": "Лёгкая музыка",
    "electro": "Электро",
    "electro house": "Электро-хаус",
    "electronic": "Электронная музыка",
    "electronic music": "Электронная музыка",
    "electronica": "Электроника",
    "emo": "Эмо",
    "experimental": "Экспериментальная музыка",
    "film score": "Музыка к кино",
    "folk": "Фолк",
    "funk": "Фанк",
    "garage rock": "Гаражный рок",
    "glitch": "Глитч",
    "gospel": "Госпел",
    "gothic": "Готика",
    "gothic rock": "Готик-рок",
    "grindcore": "Грайндкор",
    "grunge": "Гранж",
    "hard rock": "Хард-рок",
    "hardcore": "Хардкор",
    "hardstyle": "Хардстайл",
    "heavy metal": "Хеви-метал",
    "hip hop": "Хип-хоп",
    "hip-hop": "Хип-хоп",
    "hiphop": "Хип-хоп",
    "house": "Хаус",
    "indie": "Инди",
    "indie pop": "Инди-поп",
    "indie rock": "Инди-рок",
    "industrial": "Индастриал",
    "instrumental": "Инструментальная музыка",
    "j-pop": "Джей-поп",
    "jazz": "Джаз",
    "k-pop": "К-поп",
    "latin": "Латиноамериканская музыка",
    "lo-fi": "Лоу-фай",
    "lounge": "Лаунж",
    "metal": "Метал",
    "minimal": "Минимал",
    "minimal techno": "Минимал-техно",
    "musical": "Мюзикл",
    "new age": "Нью-эйдж",
    "new wave": "Новая волна",
    "noise": "Нойз",
    "opera": "Опера",
    "other": "Другое",
    "phonk": "Фонк",
    "pop": "Поп",
    "pop rock": "Поп-рок",
    "post-hardcore": "Пост-хардкор",
    "post-punk": "Постпанк",
    "post punk": "Постпанк",
    "post-rock": "Пост-рок",
    "post rock": "Пост-рок",
    "progressive": "Прогрессивная музыка",
    "progressive metal": "Прогрессивный метал",
    "progressive rock": "Прогрессивный рок",
    "psychedelic": "Психоделическая музыка",
    "psychedelic rock": "Психоделический рок",
    "psytrance": "Псайтранс",
    "punk": "Панк",
    "punk rock": "Панк-рок",
    "r&b": "Ритм-н-блюз",
    "rap": "Рэп",
    "reggae": "Регги",
    "reggaeton": "Реггетон",
    "rock": "Рок",
    "rock & roll": "Рок-н-ролл",
    "rock and roll": "Рок-н-ролл",
    "ska": "Ска",
    "shoegaze": "Шугейз",
    "singer-songwriter": "Авторская песня",
    "soul": "Соул",
    "soundtrack": "Саундтрек",
    "spoken word": "Разговорный жанр",
    "surf": "Сёрф-рок",
    "swing": "Свинг",
    "synth-pop": "Синти-поп",
    "synthpop": "Синти-поп",
    "tech house": "Тек-хаус",
    "techno": "Техно",
    "trance": "Транс",
    "trap": "Трэп",
    "trip-hop": "Трип-хоп",
    "vocal": "Вокальная музыка",
    "world": "Музыка народов мира",
}


def genre_display_name(value: str) -> str:
    """Return a Russian label for known genres; preserve unknown/custom tag values."""
    raw = str(value or "").strip()
    if not raw:
        return "Разное"
    normalized = " ".join(raw.casefold().replace("_", " ").split())
    return GENRE_TRANSLATIONS.get(normalized, raw)


def genre_display_options(genres: list[str]) -> list[tuple[str, tuple[str, ...]]]:
    """Group original genre tags by displayed label for an unambiguous UI filter."""
    groups: dict[str, list[str]] = {}
    for value in genres:
        raw = str(value or "").strip()
        if not raw:
            continue
        label = genre_display_name(raw)
        groups.setdefault(label, []).append(raw)
    return [
        (label, tuple(sorted(set(values), key=str.casefold)))
        for label, values in sorted(groups.items(), key=lambda item: item[0].casefold())
    ]


DEFAULT_SETTINGS = {
    "music_folder": "",
    "volume": 70,
    "repeat_mode": 0,
    "shuffle": False,
    "last_track_rel": "",
    "last_position_ms": 0,
    "geometry": None,
    "maximized": True,
}


def configured_music_folder(settings: dict) -> Optional[Path]:
    """Return None for an unset folder; Path('') would incorrectly mean the current directory."""
    raw_path = str(settings.get("music_folder") or "").strip()
    if not raw_path:
        return None
    try:
        return Path(raw_path).expanduser()
    except (OSError, ValueError):
        return None


def load_settings() -> dict:
    result = dict(DEFAULT_SETTINGS)
    if not SETTINGS_PATH.exists():
        return result
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            result.update(data)
    except (OSError, ValueError, TypeError):
        pass
    return result


def save_settings(data: dict) -> None:
    temp = SETTINGS_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(SETTINGS_PATH)


def _desktop_path() -> Path:
    # Ask Windows for the real desktop known-folder path first. The Desktop
    # directory may be redirected to OneDrive or another location, so building
    # a shortcut under USERPROFILE\\Desktop can create a duplicate elsewhere.
    if os.name == "nt":
        try:
            import ctypes

            buffer = ctypes.create_unicode_buffer(32768)
            result = ctypes.windll.shell32.SHGetFolderPathW(
                None, 0x0010, None, 0, buffer
            )
            if result == 0 and buffer.value:
                return Path(buffer.value)
        except (AttributeError, OSError, TypeError, ValueError):
            pass

    candidates = [
        Path.home() / "Desktop",
        Path(os.environ.get("USERPROFILE", "")) / "Desktop",
    ]
    for path in candidates:
        try:
            if path.exists():
                return path
        except OSError:
            continue
    return candidates[0]


def _create_runtime_icon() -> Path:
    """Install the current bundled brand icon, replacing stale cached copies."""
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "local_music.ico")
    candidates.append(Path(__file__).resolve().parent / "local_music.ico")
    for source in candidates:
        try:
            if source.is_file() and source.stat().st_size > 100:
                shutil.copy2(source, ICON_PATH)
                return ICON_PATH
        except OSError:
            continue
    # Fall back to an existing cached icon only when the package/source icon
    # cannot be found, e.g. a legacy installation missing its icon resource.
    try:
        if ICON_PATH.is_file() and ICON_PATH.stat().st_size > 100:
            return ICON_PATH
    except OSError:
        pass
    return Path("")


def create_desktop_shortcut_async() -> None:
    """Refresh the matching shortcut for a packaged build, never for source runs.

    Development builds use a separate preview shortcut so running main.py or
    testing a preview EXE cannot replace the user's stable desktop launcher.
    The build script is the only component that creates a shortcut for a source
    checkout.
    """
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return

    def worker() -> None:
        try:
            executable = Path(sys.executable).resolve()
            is_preview = (
                "preview" in executable.stem.casefold()
                or "preview" in executable.parent.name.casefold()
            )
            shortcut_name = "Local Music Preview.lnk" if is_preview else "Local Music.lnk"
            desktop = _desktop_path()
            desktop.mkdir(parents=True, exist_ok=True)
            shortcut = desktop / shortcut_name
            icon = _create_runtime_icon()

            target = str(executable)
            working_dir = str(executable.parent)
            icon_location = str(icon) if icon else target
            description = (
                "Локальный музыкальный плеер Local Music — тестовая сборка"
                if is_preview
                else "Локальный музыкальный плеер Local Music"
            )

            ps = f"""
$ErrorActionPreference = 'Stop'
try {{
    $ws = New-Object -ComObject WScript.Shell
    $sc = $ws.CreateShortcut({json.dumps(str(shortcut))})
    $sc.TargetPath = {json.dumps(target)}
    $sc.Arguments = ''
    $sc.WorkingDirectory = {json.dumps(working_dir)}
    $sc.IconLocation = {json.dumps(icon_location)}
    $sc.Description = {json.dumps(description)}
    $sc.Save()
}} catch {{
    exit 1
}}
"""
            subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    ps,
                ],
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass

    threading.Thread(target=worker, daemon=True).start()


# ============================================================================
# VLC: ищем локальную копию libVLC и обычную установку
# ============================================================================


def _candidate_vlc_dirs() -> list[Path]:
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.extend([exe_dir / "vlc", exe_dir])
    else:
        here = Path(__file__).resolve().parent
        candidates.append(here / "vlc")

    candidates.extend(
        [
            Path(r"C:\Program Files\VideoLAN\VLC"),
            Path(r"C:\Program Files (x86)\VideoLAN\VLC"),
        ]
    )
    return candidates


VLC_DIR = None
for _dir in _candidate_vlc_dirs():
    if (_dir / "libvlc.dll").exists():
        VLC_DIR = _dir
        try:
            os.add_dll_directory(str(_dir))
        except (AttributeError, OSError):
            pass
        os.environ["PATH"] = str(_dir) + os.pathsep + os.environ.get("PATH", "")
        plugins = _dir / "plugins"
        if plugins.exists():
            os.environ["VLC_PLUGIN_PATH"] = str(plugins)
        break

try:
    import vlc
except Exception as exc:  # pragma: no cover - зависит от машины
    vlc = None
    VLC_IMPORT_ERROR = exc
else:
    VLC_IMPORT_ERROR = None

from mutagen.mp3 import MP3
from mutagen.mp4 import MP4

from PyQt6.QtCore import (
    Qt,
    QObject,
    QRunnable,
    QThreadPool,
    QTimer,
    QRectF,
    QSize,
    QPoint,
    QPropertyAnimation,
    QEasingCurve,
    pyqtSignal,
    QUrl,
)
from PyQt6.QtGui import (
    QFont,
    QFontMetrics,
    QCursor,
    QIcon,
    QPixmap,
    QImage,
    QPainter,
    QPainterPath,
    QColor,
    QLinearGradient,
    QBrush,
    QPen,
)
from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QLabel,
    QPushButton,
    QToolButton,
    QSlider,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QScrollArea,
    QListWidget,
    QListWidgetItem,
    QFrame,
    QSizePolicy,
    QMessageBox,
    QLineEdit,
    QComboBox,
    QStackedWidget,
    QAbstractItemView,
    QGraphicsOpacityEffect,
    QFileDialog,
    QProgressBar,
    QMenu,
    QSpacerItem,
    QStyle,
    QStyleOptionSlider,
    QStyleOptionComboBox,
    QStylePainter,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
)

from PIL import Image, ImageOps


# ============================================================================
# БАЗА ДАННЫХ
# ============================================================================

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS albums (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artist TEXT NOT NULL,
    album_name TEXT NOT NULL,
    year INTEGER DEFAULT NULL,
    cover_path TEXT DEFAULT NULL,
    UNIQUE(artist, album_name)
);

CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    album_id INTEGER,
    track_name TEXT NOT NULL,
    genre TEXT DEFAULT 'Разное',
    file_path TEXT NOT NULL UNIQUE,
    relative_path TEXT DEFAULT NULL,
    duration_ms INTEGER DEFAULT 0,
    file_size INTEGER DEFAULT 0,
    mtime REAL DEFAULT 0,
    favorite INTEGER DEFAULT 0,
    FOREIGN KEY(album_id) REFERENCES albums(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS listening_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_key TEXT NOT NULL,
    track_name TEXT NOT NULL,
    artist TEXT NOT NULL,
    album_artist TEXT DEFAULT NULL,
    album TEXT NOT NULL,
    file_path TEXT NOT NULL DEFAULT '',
    started_at REAL NOT NULL,
    ended_at REAL DEFAULT NULL,
    listened_ms INTEGER NOT NULL DEFAULT 0,
    completed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_listening_started ON listening_sessions(started_at);
CREATE INDEX IF NOT EXISTS idx_listening_track ON listening_sessions(track_key);
CREATE INDEX IF NOT EXISTS idx_listening_artist ON listening_sessions(artist);
CREATE INDEX IF NOT EXISTS idx_listening_album ON listening_sessions(artist, album);

CREATE TABLE IF NOT EXISTS cover_lookup_cache (
    album_id INTEGER PRIMARY KEY,
    checked_at REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'miss',
    provider TEXT DEFAULT NULL,
    FOREIGN KEY(album_id) REFERENCES albums(id) ON DELETE CASCADE
);

"""


def db_connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.execute("PRAGMA foreign_keys = ON")
    # Journal mode is persistent for the database and is set during schema
    # initialization. Reissuing PRAGMA journal_mode=WAL on every read connection
    # can contend with a concurrent scanner transaction.
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.create_function(
        "CASEFOLD",
        1,
        lambda value: value.casefold() if isinstance(value, str) else value,
    )
    return conn


def ensure_database_schema() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=20)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        current_journal = conn.execute("PRAGMA journal_mode").fetchone()
        if not current_journal or str(current_journal[0]).lower() != "wal":
            conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.executescript(SCHEMA_SQL)
        track_cols = {row[1] for row in conn.execute("PRAGMA table_info(tracks)")}
        album_cols = {row[1] for row in conn.execute("PRAGMA table_info(albums)")}
        session_cols = {row[1] for row in conn.execute("PRAGMA table_info(listening_sessions)")}

        additions_tracks = {
            "relative_path": "TEXT DEFAULT NULL",
            "duration_ms": "INTEGER DEFAULT 0",
            "file_size": "INTEGER DEFAULT 0",
            "mtime": "REAL DEFAULT 0",
            "favorite": "INTEGER DEFAULT 0",
            "track_artist": "TEXT DEFAULT NULL",
        }
        additions_albums = {"cover_path": "TEXT DEFAULT NULL"}
        additions_sessions = {"album_artist": "TEXT DEFAULT NULL"}

        for column, definition in additions_tracks.items():
            if column not in track_cols:
                conn.execute(f"ALTER TABLE tracks ADD COLUMN {column} {definition}")
        for column, definition in additions_albums.items():
            if column not in album_cols:
                conn.execute(f"ALTER TABLE albums ADD COLUMN {column} {definition}")
        for column, definition in additions_sessions.items():
            if column not in session_cols:
                conn.execute(f"ALTER TABLE listening_sessions ADD COLUMN {column} {definition}")

        # Indexes must be created only after ALTER TABLE has added newer columns.
        # The previous ordering failed on databases created by older player builds.
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tracks_name ON tracks(track_name)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tracks_genre ON tracks(genre)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tracks_album ON tracks(album_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tracks_duration ON tracks(duration_ms)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tracks_relative_path ON tracks(relative_path)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_albums_artist ON albums(artist)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_albums_name ON albums(album_name)")
        conn.commit()
    finally:
        conn.close()


def migrate_relative_paths(music_folder: Path) -> None:
    """Однократно переводит старые абсолютные пути в относительные."""
    if not music_folder or not music_folder.exists():
        return
    conn = db_connect()
    try:
        rows = conn.execute(
            "SELECT id, file_path FROM tracks WHERE relative_path IS NULL OR relative_path = ''"
        ).fetchall()
        changed = 0
        root = music_folder.resolve()
        for track_id, file_path in rows:
            if not file_path:
                continue
            try:
                rel = Path(str(file_path)).resolve().relative_to(root).as_posix()
            except (OSError, ValueError):
                continue
            conn.execute("UPDATE tracks SET relative_path=? WHERE id=?", (rel, track_id))
            changed += 1
            if changed % 500 == 0:
                conn.commit()
        conn.commit()
    finally:
        conn.close()


def clear_database(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM tracks")
    conn.execute("DELETE FROM albums")
    conn.commit()


def safe_text(value, fallback="—") -> str:
    if value is None:
        return fallback
    text = str(value).strip()
    return text if text else fallback


def format_ms(milliseconds: int | None) -> str:
    total = max(0, int(milliseconds or 0)) // 1000
    hours, rem = divmod(total, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def format_bytes(size: int | None) -> str:
    value = max(0, int(size or 0))
    units = ["Б", "КБ", "МБ", "ГБ"]
    unit = units[0]
    for unit in units:
        if value < 1024 or unit == units[-1]:
            break
        value /= 1024
    if unit == "Б":
        return f"{int(value)} {unit}"
    return f"{value:.1f} {unit}"


def format_listening_ms(milliseconds: int | None) -> str:
    """Compact human-readable lifetime listening time."""
    total_minutes = max(0, int(milliseconds or 0)) // 60_000
    if total_minutes == 0:
        return "—" if not milliseconds else "< 1 мин"
    hours, minutes = divmod(total_minutes, 60)
    if hours:
        return f"{hours} ч {minutes:02d} мин" if minutes else f"{hours} ч"
    return f"{minutes} мин"


def start_listening_session(track: dict) -> Optional[int]:
    """Persist a playback session immediately, so history survives a crash."""
    file_path = str(track.get("file_path") or "")
    if not file_path:
        return None
    started_at = time.time()
    conn = db_connect()
    try:
        cursor = conn.execute(
            """INSERT INTO listening_sessions
               (track_key, track_name, artist, album_artist, album, file_path, started_at, listened_ms, completed)
               VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0)""",
            (
                file_path,
                safe_text(track.get("track_name"), "Неизвестный трек"),
                safe_text(track.get("track_artist") or track.get("artist"), "Неизвестный исполнитель"),
                safe_text(track.get("artist"), "Неизвестный исполнитель"),
                safe_text(track.get("album"), "Без названия"),
                file_path,
                started_at,
            ),
        )
        conn.commit()
        return int(cursor.lastrowid)
    finally:
        conn.close()


def update_listening_session(
    session_id: Optional[int],
    listened_ms: int,
    *,
    finished: bool = False,
    completed: bool = False,
) -> None:
    if not session_id:
        return
    conn = db_connect()
    try:
        if finished:
            conn.execute(
                """UPDATE listening_sessions
                   SET listened_ms=?, ended_at=?, completed=?
                   WHERE id=?""",
                (max(0, int(listened_ms)), time.time(), int(bool(completed)), session_id),
            )
        else:
            conn.execute(
                "UPDATE listening_sessions SET listened_ms=? WHERE id=?",
                (max(0, int(listened_ms)), session_id),
            )
        conn.commit()
    finally:
        conn.close()


class ListeningSessionWriterSignals(QObject):
    started = pyqtSignal(int, object, str)
    error = pyqtSignal(int, str)


class ListeningSessionWriter:
    """Serialize listening-history writes outside the GUI thread.

    The background scanner may hold SQLite's single writer lock while indexing
    changed media. Playback must not wait for that lock on the Qt event thread.
    Commands are ordered so start/update/finish operations for a session cannot
    race each other.
    """

    def __init__(self):
        self.signals = ListeningSessionWriterSignals()
        self._commands = queue.Queue()
        self._pending = 0
        self._pending_condition = threading.Condition()
        self._thread = threading.Thread(
            target=self._run,
            name="ListeningSessionWriter",
            daemon=True,
        )
        self._thread.start()

    def _enqueue(self, command) -> None:
        with self._pending_condition:
            self._pending += 1
        self._commands.put(command)

    def start_session(self, generation: int, track: dict) -> None:
        self._enqueue(("start", int(generation), dict(track)))

    def update_session(self, generation: int, listened_ms: int) -> None:
        self._enqueue(("update", int(generation), max(0, int(listened_ms))))

    def finish_session(
        self, generation: int, listened_ms: int, *, completed: bool = False
    ) -> None:
        self._enqueue(
            ("finish", int(generation), max(0, int(listened_ms)), bool(completed))
        )

    def wait_for_idle(self, timeout: float = 0.5) -> bool:
        deadline = time.monotonic() + max(0.0, float(timeout))
        with self._pending_condition:
            while self._pending:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._pending_condition.wait(remaining)
            return True

    def shutdown(self) -> None:
        self._commands.put(None)

    @staticmethod
    def _with_locked_retry(operation):
        for attempt in range(3):
            try:
                return operation()
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).casefold() or attempt == 2:
                    raise
                time.sleep(0.25 * (attempt + 1))

    def _run(self) -> None:
        sessions: dict[int, Optional[int]] = {}
        while True:
            command = self._commands.get()
            if command is None:
                self._commands.task_done()
                return

            kind, generation, *args = command
            try:
                if kind == "start":
                    session_id = self._with_locked_retry(
                        lambda: start_listening_session(args[0])
                    )
                    sessions[generation] = session_id
                    self.signals.started.emit(generation, session_id, "")
                elif kind == "update":
                    session_id = sessions.get(generation)
                    if session_id:
                        self._with_locked_retry(
                            lambda: update_listening_session(session_id, args[0])
                        )
                elif kind == "finish":
                    session_id = sessions.get(generation)
                    if session_id:
                        self._with_locked_retry(
                            lambda: update_listening_session(
                                session_id,
                                args[0],
                                finished=True,
                                completed=args[1],
                            )
                        )
                    sessions.pop(generation, None)
            except Exception as exc:
                if kind == "start":
                    sessions[generation] = None
                    self.signals.started.emit(generation, None, str(exc))
                else:
                    self.signals.error.emit(generation, f"{kind}: {exc}")
            finally:
                with self._pending_condition:
                    self._pending -= 1
                    self._pending_condition.notify_all()
                self._commands.task_done()


def fetch_listening_summary() -> dict:
    conn = db_connect()
    try:
        row = conn.execute(
            """SELECT COALESCE(SUM(listened_ms), 0),
                      COUNT(*),
                      COUNT(DISTINCT track_key),
                      MAX(started_at)
               FROM listening_sessions"""
        ).fetchone()
    finally:
        conn.close()
    row = row or (0, 0, 0, None)
    return {
        "listened_ms": int(row[0] or 0),
        "sessions": int(row[1] or 0),
        "tracks": int(row[2] or 0),
        "last_played": row[3],
    }


def fetch_listening_view(mode: str, limit: int = 500) -> list[dict]:
    conn = db_connect()
    try:
        if mode == "История":
            # One row per track, not per listening session.
            rows = conn.execute(
                """SELECT MAX(track_name), MAX(artist), MAX(album), track_key,
                          COUNT(*) AS sessions, SUM(listened_ms) AS total_ms,
                          MAX(started_at), MAX(completed)
                   FROM listening_sessions
                   GROUP BY track_key
                   ORDER BY MAX(started_at) DESC, SUM(listened_ms) DESC LIMIT ?""",
                (int(limit),),
            ).fetchall()
            return [
                {"title": safe_text(r[0], "Неизвестный трек"),
                 "artist": safe_text(r[1], "Неизвестный исполнитель"),
                 "album": safe_text(r[2], "Без названия"),
                 "file_path": str(r[3] or ""),
                 "sessions": int(r[4] or 0), "listened_ms": int(r[5] or 0),
                 "last_played": r[6], "completed": bool(r[7])}
                for r in rows
            ]

        if mode == "Исполнители":
            # Recency determines artist order; lifetime totals remain visible.
            rows = conn.execute(
                """SELECT MAX(artist), COUNT(DISTINCT track_key),
                          SUM(listened_ms), MAX(started_at), COUNT(*)
                   FROM listening_sessions
                   GROUP BY artist COLLATE NOCASE
                   ORDER BY MAX(started_at) DESC, SUM(listened_ms) DESC,
                            MAX(artist) COLLATE NOCASE LIMIT ?""",
                (int(limit),),
            ).fetchall()
            return [
                {"title": safe_text(r[0], "Неизвестный исполнитель"),
                 "artist": "",
                 "album": f"{int(r[1] or 0)} треков · {int(r[4] or 0)} сессий",
                 "track_count": int(r[1] or 0), "sessions": int(r[4] or 0),
                 "listened_ms": int(r[2] or 0), "last_played": r[3],
                 "file_path": ""}
                for r in rows
            ]

        if mode == "Альбомы":
            rows = conn.execute(
                """SELECT album, COALESCE(album_artist, artist), COUNT(DISTINCT track_key),
                          SUM(listened_ms), MAX(started_at)
                   FROM listening_sessions
                   GROUP BY COALESCE(album_artist, artist) COLLATE NOCASE, album COLLATE NOCASE
                   ORDER BY SUM(listened_ms) DESC, album COLLATE NOCASE LIMIT ?""",
                (int(limit),),
            ).fetchall()
            return [
                {"title": safe_text(r[0], "Без названия"),
                 "artist": safe_text(r[1], "Неизвестный исполнитель"),
                 "album": f"{int(r[2] or 0)} треков",
                 "track_count": int(r[2] or 0),
                 "listened_ms": int(r[3] or 0), "last_played": r[4]}
                for r in rows
            ]

        rows = conn.execute(
            """SELECT MAX(track_name), MAX(artist), MAX(album), track_key,
                      COUNT(*) AS sessions, SUM(listened_ms) AS total_ms,
                      MAX(started_at)
               FROM listening_sessions
               GROUP BY track_key
               ORDER BY SUM(listened_ms) DESC, MAX(started_at) DESC LIMIT ?""",
            (int(limit),),
        ).fetchall()
        return [
            {"title": safe_text(r[0], "Неизвестный трек"),
             "artist": safe_text(r[1], "Неизвестный исполнитель"),
             "album": safe_text(r[2], "Без названия"),
             "file_path": str(r[3] or ""),
             "sessions": int(r[4] or 0), "listened_ms": int(r[5] or 0),
             "last_played": r[6]}
            for r in rows
        ]
    finally:
        conn.close()


def fetch_artist_track_history(artist: str, limit: int = 500) -> list[dict]:
    """Return unique tracks for an artist, ranked by cumulative listening time."""
    conn = db_connect()
    try:
        rows = conn.execute(
            """SELECT MAX(track_name), MAX(artist), MAX(album), track_key,
                      COUNT(*) AS sessions, SUM(listened_ms) AS total_ms,
                      MAX(started_at)
               FROM listening_sessions
               WHERE artist = ? COLLATE NOCASE
               GROUP BY track_key
               ORDER BY COUNT(*) DESC, SUM(listened_ms) DESC, MAX(started_at) DESC,
                        MAX(track_name) COLLATE NOCASE LIMIT ?""",
            (str(artist), int(limit)),
        ).fetchall()
    finally:
        conn.close()
    return [
        {"title": safe_text(r[0], "Неизвестный трек"),
         "artist": safe_text(r[1], "Неизвестный исполнитель"),
         "album": safe_text(r[2], "Без названия"),
         "file_path": str(r[3] or ""),
         "sessions": int(r[4] or 0), "listened_ms": int(r[5] or 0),
         "last_played": r[6]}
        for r in rows
    ]


def resolve_track_path(track: dict, music_folder: Path) -> str:
    relative = track.get("relative_path")
    if relative:
        try:
            return str((music_folder / Path(relative)).resolve())
        except (OSError, ValueError):
            pass
    path = str(track.get("file_path") or "")
    return path


def relative_path_for(path: Path, music_folder: Path) -> str:
    try:
        return path.resolve().relative_to(music_folder.resolve()).as_posix()
    except (OSError, ValueError):
        return path.name


# ============================================================================
# ОБЛОЖКИ
# ============================================================================


def _cover_hash(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()  # noqa: S324 - локальный кэш, не безопасность


def save_cover_bytes(data: Optional[bytes]) -> Optional[str]:
    if not data:
        return None
    digest = _cover_hash(data)
    output = COVER_CACHE_DIR / f"{digest}.jpg"
    if output.exists() and output.stat().st_size > 100:
        try:
            with Image.open(output) as cached:
                cached.verify()
            return str(output)
        except Exception:
            # Rebuild damaged cache entries from the original embedded bytes.
            pass
    temp = output.with_name(f"{output.stem}.{threading.get_ident()}.tmp")
    try:
        from io import BytesIO

        with Image.open(BytesIO(data)) as image:
            image = ImageOps.exif_transpose(image)
            if image.mode not in ("RGB", "L"):
                image = image.convert("RGB")
            else:
                image = image.convert("RGB")
            image.thumbnail((1400, 1400), Image.Resampling.LANCZOS)
            image.save(temp, format="JPEG", quality=92, optimize=True)
        temp.replace(output)
        return str(output)
    except Exception as exc:
        _artwork_log(f"save image failed | {digest} | {type(exc).__name__}: {exc}")
        try:
            if temp.exists():
                temp.unlink()
        except OSError:
            pass
        return None


def is_valid_cover_file(path: Optional[str]) -> bool:
    """Check that a cached/album artwork path contains a decodable image."""
    if not path:
        return False
    try:
        with Image.open(path) as image:
            image.verify()
        return True
    except Exception as exc:
        _artwork_log(f"invalid cover file | {path} | {type(exc).__name__}: {exc}")
        return False


def find_folder_cover_path(folder: Path) -> Optional[Path]:
    """Find local artwork using conventional names first, then any image in the album folder."""
    for filename in COVER_FILENAMES:
        candidate = folder / filename
        try:
            if candidate.is_file() and candidate.stat().st_size > 100:
                return candidate
        except OSError:
            continue

    image_extensions = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
    preferred_stems = {
        "cover", "folder", "front", "album", "albumart", "coverart",
        "artwork", "art", "poster", "folderart",
    }
    try:
        candidates = [
            path for path in folder.iterdir()
            if path.is_file()
            and path.suffix.casefold() in image_extensions
            and path.stat().st_size > 100
        ]
    except (OSError, RuntimeError):
        return None

    def priority(path: Path) -> tuple[int, str]:
        stem = path.stem.casefold().strip()
        if stem in preferred_stems:
            rank = 0
        elif any(stem.startswith(prefix) for prefix in ("cover", "front", "album", "artwork")):
            rank = 1
        elif stem == folder.name.casefold().strip():
            rank = 2
        else:
            rank = 3
        return rank, path.name.casefold()

    return min(candidates, key=priority) if candidates else None


def find_folder_cover_bytes(folder: Path) -> Optional[bytes]:
    candidate = find_folder_cover_path(folder)
    if candidate is None:
        return None
    try:
        return candidate.read_bytes()
    except OSError:
        return None


def _artwork_log(message: str) -> None:
    """Best-effort local diagnostics for artwork extraction/display failures."""
    try:
        log_path = APP_DIR / "artwork.log"
        with open(log_path, "a", encoding="utf-8") as log:
            log.write(f"{datetime.now().isoformat(timespec='seconds')} | {message}\n")
    except OSError:
        pass


def _picture_payload(value) -> Optional[bytes]:
    """Accept Mutagen picture objects, APIC frames, and raw bytes."""
    if value is None:
        return None
    data = getattr(value, "data", None)
    if data is not None:
        try:
            payload = bytes(data)
            return payload if payload else None
        except (TypeError, ValueError):
            return None
    try:
        payload = bytes(value)
        return payload if payload else None
    except (TypeError, ValueError):
        return None


def _valid_picture_payload(payload: Optional[bytes]) -> bool:
    if not payload:
        return False
    try:
        from io import BytesIO
        with Image.open(BytesIO(payload)) as image:
            image.verify()
        return True
    except Exception:
        return False


def _front_cover_first(pictures) -> Optional[bytes]:
    if not pictures:
        return None
    items = list(pictures)
    front = [item for item in items if getattr(item, "type", None) == 3]
    # Avoid duplicate validation but keep front-cover priority.
    ordered = front + [item for item in items if item not in front]
    for item in ordered:
        payload = _picture_payload(item)
        if _valid_picture_payload(payload):
            return payload
    return None


def _decode_tag_picture(value) -> Optional[bytes]:
    if value is None:
        return None
    try:
        raw = value.encode("ascii") if isinstance(value, str) else bytes(value)
        if _valid_picture_payload(raw):
            return raw
        decoded = base64.b64decode(raw, validate=False)
        return decoded if _valid_picture_payload(decoded) else None
    except Exception:
        return None


def extract_embedded_cover(path: str, audio_obj=None) -> Optional[bytes]:
    """Read embedded cover art from common Mutagen tag formats.

    Front-cover images are preferred where the format marks picture type.
    Failures are recorded in the app-local artwork diagnostic log.
    """
    try:
        extension = Path(path).suffix.lower()
        audio = audio_obj
        if audio is None:
            if extension == ".mp3":
                audio = MP3(path)
            elif extension in {".m4a", ".mp4"}:
                audio = MP4(path)
            else:
                audio = MutagenFile(path, easy=False)

        if audio is None:
            return None

        tags = getattr(audio, "tags", None)

        # MP4/M4A stores images as MP4Cover objects in the covr tag.
        if extension in {".m4a", ".mp4"} and tags:
            covers = tags.get("covr") or []
            for cover in covers:
                payload = _picture_payload(cover)
                if _valid_picture_payload(payload):
                    return payload

        # ID3: prefer front-cover APIC (type 3), not arbitrary attached pictures.
        if tags is not None and hasattr(tags, "getall"):
            apic_frames = tags.getall("APIC")
            payload = _front_cover_first(apic_frames)
            if payload:
                return payload

        # FLAC, Ogg FLAC, WavPack, and other Mutagen formats expose pictures.
        payload = _front_cover_first(getattr(audio, "pictures", None))
        if payload:
            return payload

        if tags:
            # Vorbis/Opus/FLAC picture blocks, including key-case variants.
            for key in ("metadata_block_picture", "METADATA_BLOCK_PICTURE"):
                picture_values = tags.get(key) if hasattr(tags, "get") else None
                if picture_values:
                    values = picture_values if isinstance(picture_values, (list, tuple)) else [picture_values]
                    from mutagen.flac import Picture

                    for value in values:
                        encoded_picture = _decode_tag_picture(value)
                        if not encoded_picture:
                            continue
                        try:
                            picture = Picture(encoded_picture)
                            payload = _picture_payload(picture)
                            if _valid_picture_payload(payload):
                                return payload
                        except Exception:
                            # Some libraries expose the raw image bytes instead of a FLAC
                            # Picture block; accept those when they are valid image bytes.
                            if _valid_picture_payload(encoded_picture):
                                return encoded_picture

            # Vorbis-style raw base64 COVERART.
            for key in ("coverart", "COVERART", "cover_art", "COVER_ART"):
                cover_values = tags.get(key) if hasattr(tags, "get") else None
                if cover_values:
                    values = cover_values if isinstance(cover_values, (list, tuple)) else [cover_values]
                    for value in values:
                        payload = _decode_tag_picture(value)
                        if _valid_picture_payload(payload):
                            return payload
    except Exception as exc:
        _artwork_log(f"extract failed | {path} | {type(exc).__name__}: {exc}")
    return None

def resolve_track_cover_path(
    audio_path: str,
    fallback_cover_path: Optional[str] = None,
) -> Optional[str]:
    """Resolve per-track embedded artwork without blocking the GUI thread.

    Artwork is cached by the audio file and nearby-cover fingerprints. Files
    without embedded art fall back to a nearby image, then the album cover.
    This function is called only from a background cover task.
    """
    fallback = str(fallback_cover_path or "")
    fallback = fallback if is_valid_cover_file(fallback) else ""
    if not audio_path:
        return fallback or None

    try:
        source = Path(audio_path).resolve()
        if not source.is_file():
            return fallback or None
        source_stat = source.stat()
    except (OSError, RuntimeError, ValueError):
        return fallback or None

    sidecar = find_folder_cover_path(source.parent)
    sidecar_fingerprint = ""
    if sidecar is not None:
        try:
            sidecar_stat = sidecar.stat()
            sidecar_fingerprint = (
                f"{os.path.normcase(str(sidecar.resolve()))}|"
                f"{sidecar_stat.st_size}|{sidecar_stat.st_mtime_ns}"
            )
        except (OSError, RuntimeError, ValueError):
            sidecar = None

    identity = (
        f"cover-resolver-v3|{os.path.normcase(str(source))}|"
        f"{source_stat.st_size}|{source_stat.st_mtime_ns}|{sidecar_fingerprint}"
    )
    cache_key = hashlib.sha1(identity.encode("utf-8", "surrogatepass")).hexdigest()
    track_cache = COVER_CACHE_DIR / "track-art"
    try:
        track_cache.mkdir(parents=True, exist_ok=True)
    except OSError:
        return str(sidecar) if sidecar else fallback or None

    cached_cover_ref = track_cache / f"{cache_key}.ref"
    no_art_marker = track_cache / f"{cache_key}.none"
    try:
        if cached_cover_ref.is_file():
            cached_path = Path(cached_cover_ref.read_text(encoding="utf-8").strip())
            if cached_path.is_file() and cached_path.stat().st_size > 100:
                return str(cached_path)
        if no_art_marker.is_file():
            return str(sidecar) if sidecar else fallback or None
    except (OSError, ValueError):
        pass

    artwork = extract_embedded_cover(str(source))
    if artwork:
        artwork_path = save_cover_bytes(artwork)
        if artwork_path and Path(artwork_path).is_file():
            try:
                cached_cover_ref.write_text(artwork_path, encoding="utf-8")
            except OSError:
                pass
            return artwork_path

    # Negative cache avoids repeatedly parsing audio tags for tracks that use a
    # folder image or don't have their own artwork. The sidecar fingerprint is
    # part of the key, so replacing/adding a folder image invalidates this entry.
    try:
        no_art_marker.write_text("no embedded track art", encoding="ascii")
    except OSError:
        pass
    if sidecar is not None:
        return str(sidecar)
    return fallback or None


class CoverMemoryCache:
    """Thread-safe LRU for decoded images with a strict memory budget."""

    def __init__(self, max_bytes: int = 64 * 1024 * 1024):
        self.max_bytes = max(1024, int(max_bytes))
        self._lock = threading.RLock()
        self._images: OrderedDict[tuple[str, int], QImage] = OrderedDict()
        self._image_bytes: dict[tuple[str, int], int] = {}
        self._total_bytes = 0

    @staticmethod
    def _byte_size(image: QImage) -> int:
        try:
            return max(0, int(image.sizeInBytes()))
        except (AttributeError, RuntimeError):
            return max(0, int(image.bytesPerLine() * image.height()))

    def get(self, path: str, size: int) -> Optional[QImage]:
        key = (path, int(size))
        with self._lock:
            image = self._images.get(key)
            if image is not None:
                self._images.move_to_end(key)
            return image

    def put(self, path: str, size: int, image: Optional[QImage]) -> None:
        if image is None or image.isNull():
            return
        key = (path, int(size))
        image_bytes = self._byte_size(image)
        # Do not let one unusually large image evict the entire useful cache.
        if image_bytes > self.max_bytes:
            return

        with self._lock:
            previous_size = self._image_bytes.pop(key, 0)
            if key in self._images:
                self._images.pop(key, None)
                self._total_bytes -= previous_size

            self._images[key] = image
            self._image_bytes[key] = image_bytes
            self._total_bytes += image_bytes

            while self._total_bytes > self.max_bytes and self._images:
                old_key, _old_image = self._images.popitem(last=False)
                old_size = self._image_bytes.pop(old_key, 0)
                self._total_bytes -= old_size

    def clear(self) -> None:
        with self._lock:
            self._images.clear()
            self._image_bytes.clear()
            self._total_bytes = 0


COVER_CACHE = CoverMemoryCache()


def make_placeholder(size: int, radius: int = 14) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size, size), radius, radius)
    gradient = QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0, QColor("#303033"))
    gradient.setColorAt(1, QColor("#151516"))
    painter.fillPath(path, QBrush(gradient))
    painter.setPen(QColor(255, 221, 0, 90))
    painter.setFont(QFont("Segoe UI Symbol", max(18, int(size * 0.26))))
    painter.drawText(QRectF(0, 0, size, size), int(Qt.AlignmentFlag.AlignCenter), "♪")
    painter.end()
    return pm


def load_qimage_from_cover(path: str, size: int) -> Optional[QImage]:
    cached = COVER_CACHE.get(path, size)
    if cached is not None:
        return cached
    if not path:
        return None
    try:
        from io import BytesIO

        with Image.open(path) as source:
            source = ImageOps.exif_transpose(source).convert("RGBA")
            fitted = ImageOps.fit(
                source,
                (int(size), int(size)),
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.5),
            )
            # Passing a temporary Python byte buffer to a QImage constructor can
            # be fragile across Windows/PyQt builds. Decode a real PNG payload
            # through Qt's own image plugin instead, then keep a detached copy.
            png_buffer = BytesIO()
            fitted.save(png_buffer, format="PNG")
            image = QImage.fromData(png_buffer.getvalue(), "PNG")
            if image.isNull():
                raise ValueError("Qt failed to decode normalized PNG artwork")
            image = image.copy()
        COVER_CACHE.put(path, size, image)
        return image
    except Exception as exc:
        _artwork_log(f"decode image failed | {path} | {type(exc).__name__}: {exc}")
        return None


def rounded_pixmap(image: Optional[QImage], size: int, radius: int = 14) -> QPixmap:
    if image is None or image.isNull():
        return make_placeholder(size, radius)
    pm = QPixmap.fromImage(image)
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size, size), radius, radius)
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, pm)
    painter.end()
    return out


# ============================================================================
# ФОНОВЫЕ ЗАДАЧИ
# ============================================================================


class WorkerSignals(QObject):
    ready = pyqtSignal(object)
    finished = pyqtSignal(object)


class CoverTaskRegistry(QObject):
    """Retain QRunnable instances and their signals until Qt delivers results."""

    def __init__(self):
        super().__init__()
        self._tasks: dict[int, QRunnable] = {}

    def start(self, task: QRunnable) -> None:
        task.setAutoDelete(False)
        task_id = id(task)
        self._tasks[task_id] = task
        task.signals.finished.connect(self._release)
        QThreadPool.globalInstance().start(task, -1)

    def _release(self, task_id: object) -> None:
        self._tasks.pop(int(task_id), None)


COVER_TASK_REGISTRY = CoverTaskRegistry()


class CoverTask(QRunnable):
    def __init__(self, path: str, size: int, token: int):
        super().__init__()
        self.path = path
        self.size = size
        self.token = token
        self.signals = WorkerSignals()
        self.setAutoDelete(True)

    def run(self):
        try:
            image = load_qimage_from_cover(self.path, self.size)
            self.signals.ready.emit((self.token, image))
        except Exception:
            try:
                self.signals.ready.emit((self.token, None))
            except RuntimeError:
                pass
        finally:
            self.signals.finished.emit(id(self))


class TrackCoverTask(QRunnable):
    """Extract embedded art for a visible track without blocking Qt's UI thread."""

    def __init__(
        self,
        audio_path: str,
        fallback_path: Optional[str],
        size: int,
        token: int,
    ):
        super().__init__()
        self.audio_path = audio_path
        self.fallback_path = fallback_path
        self.size = int(size)
        self.token = int(token)
        self.signals = WorkerSignals()
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            cover_path = resolve_track_cover_path(self.audio_path, self.fallback_path)
            image = load_qimage_from_cover(cover_path, self.size) if cover_path else None
            if image is None or image.isNull():
                _artwork_log(
                    f"display resolve miss | {self.audio_path} | "
                    f"fallback={self.fallback_path or ''} | resolved={cover_path or ''}"
                )
            self.signals.ready.emit((self.token, image))
        except Exception as exc:
            _artwork_log(
                f"display task failed | {self.audio_path} | {type(exc).__name__}: {exc}"
            )
            try:
                self.signals.ready.emit((self.token, None))
            except RuntimeError:
                pass
        finally:
            self.signals.finished.emit(id(self))


class AsyncCover(QLabel):
    def __init__(self, size: int, radius: int = 14, parent=None):
        super().__init__(parent)
        self.size_px = int(size)
        self.radius = int(radius)
        self.token = 0
        self.pool = QThreadPool.globalInstance()
        self.setFixedSize(self.size_px, self.size_px)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setPixmap(make_placeholder(self.size_px, self.radius))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def load(self, path: Optional[str]) -> None:
        self.token += 1
        self.setPixmap(make_placeholder(self.size_px, self.radius))
        if not path:
            return
        task = CoverTask(path, self.size_px, self.token)
        task.signals.ready.connect(self._on_ready)
        COVER_TASK_REGISTRY.start(task)

    def load_track(self, audio_path: str, fallback_path: Optional[str] = None) -> None:
        """Load embedded per-track artwork asynchronously, with local fallbacks."""
        self.token += 1
        self.setPixmap(make_placeholder(self.size_px, self.radius))
        task = TrackCoverTask(audio_path, fallback_path, self.size_px, self.token)
        task.signals.ready.connect(self._on_ready)
        COVER_TASK_REGISTRY.start(task)

    def reset(self) -> None:
        self.token += 1
        self.setPixmap(make_placeholder(self.size_px, self.radius))

    def _on_ready(self, payload) -> None:
        try:
            token, image = payload
            if token != self.token or image is None or image.isNull():
                return
            self.setPixmap(rounded_pixmap(image, self.size_px, self.radius))
        except RuntimeError:
            pass


# ============================================================================
# СКАНЕР
# ============================================================================


class ScanSignals(QObject):
    progress = pyqtSignal(int, int, str)
    finished = pyqtSignal(int, int)
    error = pyqtSignal(str)


class ScanTask(QRunnable):
    """Фоновая инкрементальная индексация: неизменившиеся треки не читаются повторно."""

    def __init__(self, folder: Path):
        super().__init__()
        self.folder = folder.resolve()
        self.signals = ScanSignals()
        self.setAutoDelete(True)

    @staticmethod
    def _path_key(path) -> str:
        return os.path.normcase(os.path.abspath(os.fspath(path)))

    @staticmethod
    def _is_inside_root(file_path: str, root: Path) -> bool:
        try:
            Path(file_path).resolve().relative_to(root.resolve())
            return True
        except (OSError, ValueError, RuntimeError):
            return False

    @staticmethod
    def parse_media(path: Path) -> dict:
        result = {
            # Album artist determines album grouping; track artist remains per-track.
            "artist": "Разные исполнители",
            "track_artist": "Неизвестный исполнитель",
            "album": path.parent.name or "Синглы",
            "title": path.stem,
            "genre": "Разное",
            "year": None,
            "duration_ms": 0,
            "file_size": 0,
            "mtime": 0.0,
            "_audio": None,
        }

        try:
            stat = path.stat()
            result["file_size"] = int(stat.st_size)
            result["mtime"] = float(stat.st_mtime)
        except OSError:
            pass

        try:
            ext = path.suffix.lower()
            audio = None

            if ext == ".mp3":
                audio = MP3(str(path))
                result["duration_ms"] = max(
                    0,
                    int(float(getattr(audio.info, "length", 0) or 0) * 1000),
                )
                tags = audio.tags
                if tags:
                    if tags.get("TPE1") and tags["TPE1"].text:
                        result["track_artist"] = str(tags["TPE1"].text[0]).strip()
                    if tags.get("TPE2") and tags["TPE2"].text:
                        result["artist"] = str(tags["TPE2"].text[0]).strip()
                    if tags.get("TALB") and tags["TALB"].text:
                        result["album"] = str(tags["TALB"].text[0]).strip()
                    if tags.get("TIT2") and tags["TIT2"].text:
                        result["title"] = str(tags["TIT2"].text[0]).strip()
                    if tags.get("TCON") and tags["TCON"].text:
                        result["genre"] = str(tags["TCON"].text[0]).strip()
                    if tags.get("TDRC") and tags["TDRC"].text:
                        raw = str(tags["TDRC"].text[0]).strip()
                        if raw[:4].isdigit():
                            result["year"] = int(raw[:4])

            elif ext == ".m4a":
                audio = MP4(str(path))
                result["duration_ms"] = max(
                    0,
                    int(float(getattr(audio.info, "length", 0) or 0) * 1000),
                )
                tags = audio.tags
                if tags:
                    if tags.get("\xa9ART"):
                        result["track_artist"] = str(tags["\xa9ART"][0]).strip()
                    if tags.get("aART"):
                        result["artist"] = str(tags["aART"][0]).strip()
                    if tags.get("\xa9alb"):
                        result["album"] = str(tags["\xa9alb"][0]).strip()
                    if tags.get("\xa9nam"):
                        result["title"] = str(tags["\xa9nam"][0]).strip()
                    if tags.get("\xa9gen"):
                        result["genre"] = str(tags["\xa9gen"][0]).strip()
                    if tags.get("\xa9day"):
                        raw = str(tags["\xa9day"][0]).strip()
                        if raw[:4].isdigit():
                            result["year"] = int(raw[:4])

            else:
                # Mutagen's easy tags cover FLAC, WAV, Ogg/Vorbis, Opus, WMA,
                # APE and other supported formats without format-specific code.
                audio = MutagenFile(str(path), easy=True)
                if audio is not None:
                    result["duration_ms"] = max(
                        0,
                        int(float(getattr(audio.info, "length", 0) or 0) * 1000),
                    )
                    tags = getattr(audio, "tags", None) or {}
                    for tag_name, result_name in (
                        ("artist", "track_artist"),
                        ("albumartist", "artist"),
                        ("album_artist", "artist"),
                        ("album artist", "artist"),
                        ("album", "album"),
                        ("title", "title"),
                        ("genre", "genre"),
                    ):
                        values = tags.get(tag_name) if hasattr(tags, "get") else None
                        if values:
                            value = values[0] if isinstance(values, (list, tuple)) else values
                            text_value = str(value).strip()
                            if text_value:
                                if result_name == "artist" and result["artist"] != "Разные исполнители":
                                    continue
                                result[result_name] = text_value
                    dates = tags.get("date") if hasattr(tags, "get") else None
                    if dates:
                        raw = dates[0] if isinstance(dates, (list, tuple)) else dates
                        raw = str(raw).strip()
                        if raw[:4].isdigit():
                            result["year"] = int(raw[:4])

            # If no Album Artist tag exists, use the track artist.
            if result["track_artist"] == "Неизвестный исполнитель":
                result["track_artist"] = result["artist"]
            if result["artist"] == "Разные исполнители" and result["track_artist"] != "Неизвестный исполнитель":
                result["artist"] = result["track_artist"]
            result["_audio"] = audio
        except Exception:
            # Битые/неподдерживаемые теги не должны ронять всё сканирование.
            result["_audio"] = None

        result["artist"] = safe_text(result["artist"], "Разные исполнители")
        result["album"] = safe_text(result["album"], "Синглы")
        result["title"] = safe_text(result["title"], path.stem)
        result["genre"] = safe_text(result["genre"], "Разное")
        return result

    def run(self) -> None:
        conn = None
        try:
            if not self.folder.is_dir():
                raise FileNotFoundError(f"Музыкальная папка недоступна: {self.folder}")

            ensure_database_schema()
            # Legacy relative-path migration is done on this worker, never in
            # the UI thread where a large SQLite index could delay first paint.
            migrate_relative_paths(self.folder)

            # Сначала перечисляем лёгкие пути файлов. Ошибка обхода отменяет
            # сканирование до любых изменений БД, чтобы не потерять индекс.
            walk_errors = []
            files = []
            for root, _dirs, names in os.walk(self.folder, onerror=walk_errors.append):
                for name in names:
                    path = Path(root) / name
                    if path.suffix.lower() in AUDIO_EXTENSIONS:
                        files.append(path)

            if walk_errors:
                first_error = walk_errors[0]
                raise OSError(
                    f"Не удалось полностью прочитать музыкальную папку: {first_error}"
                )

            files.sort(key=lambda item: str(item).casefold())
            total = len(files)

            conn = db_connect()
            existing_rows = conn.execute(
                "SELECT file_path, file_size, mtime, track_artist FROM tracks"
            ).fetchall()

            # Если в БД уже есть треки из другой папки, это смена библиотеки:
            # перестраиваем её в транзакции, сохраняя старый индекс до commit.
            same_library = (
                not existing_rows
                or all(
                    self._is_inside_root(str(row[0] or ""), self.folder)
                    for row in existing_rows
                )
            )

            existing_by_path = {}
            if same_library:
                for file_path, file_size, mtime, track_artist in existing_rows:
                    if not file_path:
                        continue
                    existing_by_path[self._path_key(file_path)] = {
                        "file_path": str(file_path),
                        "file_size": int(file_size or 0),
                        "mtime": float(mtime or 0),
                        "track_artist": track_artist,
                    }

            conn.execute("BEGIN")
            if not same_library:
                conn.execute("DELETE FROM tracks")
                conn.execute("DELETE FROM albums")
                existing_by_path = {}

            current_path_keys = set()
            album_cache = {}
            album_cover_cache = {}
            folder_cover_cache = {}
            successes = 0
            failed = 0

            for index, path in enumerate(files, start=1):
                try:
                    resolved_path = path.resolve()
                except (OSError, RuntimeError):
                    failed += 1
                    continue

                path_key = self._path_key(resolved_path)
                current_path_keys.add(path_key)

                try:
                    stat = path.stat()
                except OSError:
                    # Оставляем старую запись нетронутой, если файл временно
                    # недоступен: её нельзя считать удалённой.
                    failed += 1
                    continue

                previous = existing_by_path.get(path_key)
                unchanged = (
                    previous is not None
                    and previous["file_size"] == int(stat.st_size)
                    and abs(previous["mtime"] - float(stat.st_mtime)) < 0.001
                    # NULL marks an old index that needs regrouping by Album Artist.
                    and previous.get("track_artist") is not None
                )

                if unchanged:
                    successes += 1
                    if index == 1 or index % 40 == 0 or index == total:
                        self.signals.progress.emit(index, total, path.stem)
                    continue

                meta = self.parse_media(path)
                album_key = (meta["artist"], meta["album"])

                if album_key not in album_cache:
                    row = conn.execute(
                        "SELECT id, year, cover_path FROM albums "
                        "WHERE artist=? AND album_name=?",
                        album_key,
                    ).fetchone()

                    if row:
                        album_id = int(row[0])
                        old_year = row[1]
                        old_cover_path = str(row[2]) if row[2] else None
                        if old_cover_path and not is_valid_cover_file(old_cover_path):
                            conn.execute(
                                "UPDATE albums SET cover_path=NULL WHERE id=?",
                                (album_id,),
                            )
                            old_cover_path = None
                        if old_year is None and meta["year"]:
                            conn.execute(
                                "UPDATE albums SET year=? WHERE id=?",
                                (meta["year"], album_id),
                            )
                    else:
                        conn.execute(
                            "INSERT OR IGNORE INTO albums "
                            "(artist, album_name, year, cover_path) VALUES (?, ?, ?, NULL)",
                            (meta["artist"], meta["album"], meta["year"]),
                        )
                        row = conn.execute(
                            "SELECT id, year, cover_path FROM albums "
                            "WHERE artist=? AND album_name=?",
                            album_key,
                        ).fetchone()
                        if not row:
                            failed += 1
                            continue
                        album_id = int(row[0])
                        old_cover_path = str(row[2]) if row[2] else None

                    album_cache[album_key] = album_id
                    album_cover_cache[album_key] = old_cover_path

                album_id = album_cache[album_key]

                # Читаем обложку только если у альбома ещё нет действующего файла.
                # При наличии готовой обложки не копируем APIC/COVR с каждого трека.
                if not album_cover_cache.get(album_key):
                    folder_key = self._path_key(path.parent)
                    if folder_key not in folder_cover_cache:
                        folder_bytes = find_folder_cover_bytes(path.parent)
                        folder_cover_cache[folder_key] = (
                            save_cover_bytes(folder_bytes) if folder_bytes else None
                        )

                    cover_path = folder_cover_cache.get(folder_key)
                    if not cover_path:
                        # The generic easy-tag view may hide format-specific picture
                        # structures; reopen only when a cover is actually needed.
                        audio_for_cover = (
                            meta.get("_audio")
                            if path.suffix.lower() in {".mp3", ".m4a"}
                            else None
                        )
                        cover_bytes = extract_embedded_cover(
                            str(path), audio_for_cover
                        )
                        if cover_bytes:
                            cover_path = save_cover_bytes(cover_bytes)

                    if cover_path:
                        album_cover_cache[album_key] = cover_path
                        conn.execute(
                            "UPDATE albums SET cover_path=? WHERE id=?",
                            (cover_path, album_id),
                        )

                conn.execute(
                    """
                    INSERT INTO tracks
                    (album_id, track_name, genre, file_path, relative_path,
                     duration_ms, file_size, mtime, favorite, track_artist)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                    ON CONFLICT(file_path) DO UPDATE SET
                        album_id=excluded.album_id,
                        track_name=excluded.track_name,
                        genre=excluded.genre,
                        relative_path=excluded.relative_path,
                        duration_ms=excluded.duration_ms,
                        file_size=excluded.file_size,
                        mtime=excluded.mtime,
                        track_artist=excluded.track_artist
                    """,
                    (
                        album_id,
                        meta["title"],
                        meta["genre"],
                        str(resolved_path),
                        relative_path_for(path, self.folder),
                        meta["duration_ms"],
                        int(stat.st_size),
                        float(stat.st_mtime),
                        meta.get("track_artist") or meta.get("artist") or "Неизвестный исполнитель",
                    ),
                )

                successes += 1
                if index == 1 or index % 40 == 0 or index == total:
                    self.signals.progress.emit(index, total, meta["title"])

            # Удаляем только действительно исчезнувшие записи текущей папки.
            # При другой папке это уже была транзакционная полная перестройка.
            if same_library:
                for key, old_row in existing_by_path.items():
                    if key not in current_path_keys:
                        conn.execute(
                            "DELETE FROM tracks WHERE file_path=?",
                            (old_row["file_path"],),
                        )

            conn.execute(
                "DELETE FROM albums WHERE NOT EXISTS "
                "(SELECT 1 FROM tracks WHERE tracks.album_id=albums.id)"
            )
            conn.commit()
            self.signals.finished.emit(successes, failed)

        except Exception as exc:
            try:
                if conn:
                    conn.rollback()
            except Exception:
                pass
            self.signals.error.emit(str(exc))
        finally:
            if conn:
                conn.close()


class CoverRepairSignals(QObject):
    progress = pyqtSignal(int, int)
    finished = pyqtSignal(int)
    error = pyqtSignal(str)


class CoverRepairTask(QRunnable):
    """Восстанавливает отсутствующие обложки старых БД без полного пересканирования."""

    def __init__(self, folder: Path):
        super().__init__()
        self.folder = folder.resolve()
        self.signals = CoverRepairSignals()
        self.setAutoDelete(True)

    def run(self) -> None:
        conn = None
        try:
            conn = db_connect()
            albums = conn.execute("SELECT id, artist, album_name, cover_path FROM albums ORDER BY id").fetchall()
            repaired = 0
            total = len(albums)

            for index, (album_id, album_artist, album_name, cover_path) in enumerate(albums, start=1):
                if cover_path and is_valid_cover_file(str(cover_path)):
                    if index == 1 or index % 30 == 0 or index == total:
                        self.signals.progress.emit(index, total)
                    continue
                if cover_path:
                    # Clear stale/corrupt paths first so the repaired image can
                    # replace them, rather than being blocked by the null-only update.
                    conn.execute(
                        "UPDATE albums SET cover_path=NULL WHERE id=? AND cover_path=?",
                        (album_id, cover_path),
                    )

                # Try every track in the album until artwork is found: it is
                # common for only some files in an album to carry embedded art.
                track_rows = conn.execute(
                    "SELECT file_path, relative_path FROM tracks WHERE album_id=? ORDER BY id",
                    (album_id,),
                ).fetchall()

                found = None
                checked_paths = []
                for old_path, relative in track_rows:
                    if relative:
                        candidate = self.folder / Path(relative)
                    else:
                        candidate = Path(old_path)
                    if not candidate.is_file():
                        continue
                    checked_paths.append(candidate)

                    # Обложка рядом с папкой альбома имеет приоритет.
                    found = find_folder_cover_bytes(candidate.parent)
                    if found is not None:
                        break

                    # Обложка может быть только в одном из треков сборника.
                    # Поэтому проверяем файлы последовательно до первого валидного изображения.
                    found = extract_embedded_cover(str(candidate))
                    if found is not None:
                        break

                saved = save_cover_bytes(found) if found is not None else None
                if saved:
                    conn.execute(
                        "UPDATE albums SET cover_path=? WHERE id=? "
                        "AND (cover_path IS NULL OR cover_path='')",
                        (saved, album_id),
                    )
                    repaired += 1
                else:
                    extensions = sorted({path.suffix.lower() for path in checked_paths})
                    _artwork_log(
                        "album repair miss | "
                        f"id={album_id} | artist={safe_text(str(album_artist), '')} | "
                        f"album={safe_text(str(album_name), '')} | "
                        f"album_tracks={len(track_rows)} | checked_files={len(checked_paths)} | "
                        f"formats={','.join(extensions)}"
                    )

                if index == 1 or index % 30 == 0 or index == total:
                    self.signals.progress.emit(index, total)

            conn.commit()
            self.signals.finished.emit(repaired)
        except Exception as exc:
            self.signals.error.emit(str(exc))
        finally:
            if conn:
                conn.close()


class OnlineCoverRepairSignals(QObject):
    progress = pyqtSignal(int, int, str)
    finished = pyqtSignal(int, int, int, bool)
    error = pyqtSignal(str)


class OnlineCoverRepairTask(QRunnable):
    """User-triggered, conservative online search for albums with no local artwork."""

    RETRY_AFTER_SECONDS = 30 * 24 * 60 * 60

    def __init__(self):
        super().__init__()
        self.signals = OnlineCoverRepairSignals()
        self.cancel_event = threading.Event()
        self.setAutoDelete(True)

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        conn = None
        found = 0
        misses = 0
        total = 0
        processed = 0
        try:
            conn = db_connect()
            now = time.time()
            rows = conn.execute(
                """
                SELECT a.id, a.artist, a.album_name, a.cover_path, c.checked_at, c.status
                FROM albums a
                LEFT JOIN cover_lookup_cache c ON c.album_id=a.id
                WHERE a.cover_path IS NULL OR a.cover_path=''
                ORDER BY a.artist COLLATE NOCASE, a.album_name COLLATE NOCASE
                """
            ).fetchall()
            todo = [
                row for row in rows
                if not (row[4] and now - float(row[4]) < self.RETRY_AFTER_SECONDS)
            ]
            total = len(todo)
            for index, (album_id, artist, album, _cover, _checked, _status) in enumerate(todo, 1):
                if self.cancel_event.is_set():
                    break
                artwork = find_cover_bytes(str(artist or ""), str(album or ""))
                saved_path = save_cover_bytes(artwork) if artwork else None
                if saved_path and Path(saved_path).is_file():
                    cursor = conn.execute(
                        "UPDATE albums SET cover_path=? WHERE id=? "
                        "AND (cover_path IS NULL OR cover_path='')",
                        (saved_path, album_id),
                    )
                    if cursor.rowcount:
                        status = "found"
                        found += 1
                    else:
                        # Local cover repair may finish concurrently; never replace it.
                        status = "skipped"
                else:
                    status = "miss"
                    misses += 1
                conn.execute(
                    "INSERT INTO cover_lookup_cache(album_id, checked_at, status, provider) "
                    "VALUES (?, ?, ?, 'MusicBrainz/Cover Art Archive') "
                    "ON CONFLICT(album_id) DO UPDATE SET checked_at=excluded.checked_at, "
                    "status=excluded.status, provider=excluded.provider",
                    (album_id, time.time(), status),
                )
                conn.commit()
                processed += 1
                self.signals.progress.emit(processed, total, f"{artist} — {album}")
            self.signals.finished.emit(found, misses, processed, self.cancel_event.is_set())
        except Exception as exc:
            self.signals.error.emit(str(exc))
        finally:
            if conn:
                conn.close()


# ============================================================================
# DB-ВЫБОРКИ
# ============================================================================


def _track_from_row(row) -> dict:
    (
        tid,
        title,
        genre,
        file_path,
        relative_path,
        duration,
        file_size,
        mtime,
        favorite,
        artist,
        track_artist,
        album,
        year,
        cover_path,
        listened_ms,
    ) = row
    return {
        "id": int(tid),
        "track_name": safe_text(title, Path(file_path).stem if file_path else "Неизвестный трек"),
        "genre": safe_text(genre, "Разное"),
        "file_path": file_path or "",
        "relative_path": relative_path or "",
        "duration_ms": int(duration or 0),
        "file_size": int(file_size or 0),
        "mtime": float(mtime or 0),
        "favorite": bool(favorite),
        "artist": safe_text(artist, "Неизвестный исполнитель"),
        "track_artist": safe_text(track_artist, safe_text(artist, "Неизвестный исполнитель")),
        "album": safe_text(album, "Без названия"),
        "year": year,
        "cover_path": cover_path or "",
        "listened_ms": int(listened_ms or 0),
    }


def _base_track_sql() -> str:
    return """
        SELECT
            t.id,
            t.track_name,
            t.genre,
            t.file_path,
            t.relative_path,
            t.duration_ms,
            t.file_size,
            t.mtime,
            t.favorite,
            a.artist,
            COALESCE(t.track_artist, a.artist),
            a.album_name,
            a.year,
            a.cover_path,
            COALESCE((
                SELECT SUM(ls.listened_ms)
                FROM listening_sessions ls
                WHERE ls.track_key=t.file_path
            ), 0) AS listened_ms
        FROM tracks t
        JOIN albums a ON a.id=t.album_id
    """


def fetch_all_tracks(
    music_folder: Path,
    sort_mode: str = "Название",
    reverse: bool = False,
    genre: str = "Все жанры",
) -> list[dict]:
    order_map = {
        "Название": "t.track_name COLLATE NOCASE, a.artist COLLATE NOCASE",
        "Исполнитель": "t.track_artist COLLATE NOCASE, t.track_name COLLATE NOCASE",
        "Альбом": "a.album_name COLLATE NOCASE, t.track_name COLLATE NOCASE",
        "Жанр": "t.genre COLLATE NOCASE, t.track_name COLLATE NOCASE",
        "Год": "a.year IS NULL, a.year, t.track_name COLLATE NOCASE",
        "Длительность": "t.duration_ms, t.track_name COLLATE NOCASE",
        "Размер файла": "t.file_size, t.track_name COLLATE NOCASE",
        "Изменение файла": "t.mtime, t.track_name COLLATE NOCASE",
        "Время прослушивания": "COALESCE((SELECT SUM(ls.listened_ms) FROM listening_sessions ls WHERE ls.track_key=t.file_path), 0), t.track_name COLLATE NOCASE",
    }
    direction = "DESC" if reverse else "ASC"
    order = order_map.get(sort_mode, order_map["Название"])
    conn = db_connect()
    try:
        sql = _base_track_sql()
        args: list[object] = []
        if genre != "Все жанры":
            sql += " WHERE t.genre = ?"
            args.append(genre)
        if sort_mode == "Время прослушивания":
            primary_order = order.split(", t.track_name COLLATE NOCASE", 1)[0]
            sql += f" ORDER BY {primary_order} {direction}, t.track_name COLLATE NOCASE ASC"
        else:
            sql += f" ORDER BY {order} {direction}"
        rows = conn.execute(sql, args).fetchall()
    finally:
        conn.close()
    return [_track_from_row(row) for row in rows]


def search_tracks(
    query: str,
    genre: str | tuple[str, ...] | None,
    sort_mode: str,
    reverse: bool,
    music_folder: Path,
) -> list[dict]:
    order_map = {
        "Название": "t.track_name COLLATE NOCASE",
        "Исполнитель": "t.track_artist COLLATE NOCASE, t.track_name COLLATE NOCASE",
        "Альбом": "a.album_name COLLATE NOCASE, t.track_name COLLATE NOCASE",
        "Жанр": "t.genre COLLATE NOCASE, t.track_name COLLATE NOCASE",
        "Год": "a.year IS NULL, a.year, t.track_name COLLATE NOCASE",
        "Длительность": "t.duration_ms, t.track_name COLLATE NOCASE",
        "Размер файла": "t.file_size, t.track_name COLLATE NOCASE",
        "Изменение файла": "t.mtime, t.track_name COLLATE NOCASE",
        "Время прослушивания": "COALESCE((SELECT SUM(ls.listened_ms) FROM listening_sessions ls WHERE ls.track_key=t.file_path), 0), t.track_name COLLATE NOCASE",
    }
    direction = "DESC" if reverse else "ASC"
    order = order_map.get(sort_mode, order_map["Название"])
    pattern = f"%{query.strip()}%"
    sql = _base_track_sql()
    conditions: list[str] = []
    args: list[object] = []

    if query.strip():
        conditions.append(
            "(CASEFOLD(t.track_name) LIKE CASEFOLD(?) "
            "OR CASEFOLD(t.track_artist) LIKE CASEFOLD(?) "
            "OR CASEFOLD(a.artist) LIKE CASEFOLD(?) "
            "OR CASEFOLD(a.album_name) LIKE CASEFOLD(?) "
            "OR CASEFOLD(t.genre) LIKE CASEFOLD(?) "
            "OR CASEFOLD(t.file_path) LIKE CASEFOLD(?))"
        )
        args.extend([pattern] * 6)
    if genre and genre != "Все жанры":
        selected_genres = (genre,) if isinstance(genre, str) else tuple(genre)
        selected_genres = tuple(value for value in selected_genres if value)
        if len(selected_genres) == 1:
            conditions.append("t.genre=?")
            args.append(selected_genres[0])
        elif selected_genres:
            placeholders = ",".join("?" for _ in selected_genres)
            conditions.append(f"t.genre IN ({placeholders})")
            args.extend(selected_genres)

    conn = db_connect()
    try:
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        if sort_mode == "Время прослушивания":
            primary_order = order.split(", t.track_name COLLATE NOCASE", 1)[0]
            sql += f" ORDER BY {primary_order} {direction}, t.track_name COLLATE NOCASE ASC"
        else:
            sql += f" ORDER BY {order} {direction}"
        rows = conn.execute(sql, args).fetchall()
    finally:
        conn.close()
    return [_track_from_row(row) for row in rows]


def fetch_genres() -> list[str]:
    conn = db_connect()
    try:
        rows = conn.execute(
            "SELECT DISTINCT genre FROM tracks "
            "WHERE genre IS NOT NULL AND TRIM(genre)<>'' "
            "ORDER BY genre COLLATE NOCASE"
        ).fetchall()
    finally:
        conn.close()
    return [safe_text(row[0], "Разное") for row in rows]


def fetch_albums(sort_mode: str = "Количество треков", reverse: bool = True) -> list[dict]:
    order_map = {
        "Исполнитель": "a.artist COLLATE NOCASE, a.album_name COLLATE NOCASE",
        "Название": "a.album_name COLLATE NOCASE, a.artist COLLATE NOCASE",
        "Год": "a.year IS NULL, a.year, a.album_name COLLATE NOCASE",
        "Количество треков": "COUNT(t.id), a.album_name COLLATE NOCASE",
    }
    direction = "DESC" if reverse else "ASC"
    order = order_map.get(sort_mode, order_map["Исполнитель"])
    conn = db_connect()
    try:
        rows = conn.execute(
            f"""
            SELECT
                a.id,
                a.artist,
                a.album_name,
                a.year,
                a.cover_path,
                COUNT(t.id) AS track_count,
                (
                    SELECT COALESCE(SUM(ls.listened_ms), 0)
                    FROM listening_sessions ls
                    WHERE ls.artist=a.artist AND ls.album=a.album_name
                ) AS listened_ms,
                (
                    SELECT t2.file_path FROM tracks t2
                    WHERE t2.album_id=a.id ORDER BY t2.id LIMIT 1
                ) AS sample_track_path
            FROM albums a
            LEFT JOIN tracks t ON t.album_id=a.id
            GROUP BY a.id
            ORDER BY {order} {direction}
            """
        ).fetchall()
    finally:
        conn.close()
    if sort_mode == "Количество треков":
        # Python-side tie-break makes the desired default deterministic across
        # SQLite versions and avoids alias-resolution differences in ORDER BY.
        rows.sort(
            key=lambda row: (
                -int(row[5] or 0) if reverse else int(row[5] or 0),
                safe_text(row[2], "Без названия").casefold(),
            )
        )
    return [
        {
            "id": int(row[0]),
            "artist": safe_text(row[1], "Неизвестный исполнитель"),
            "album": safe_text(row[2], "Без названия"),
            "year": row[3],
            "cover_path": row[4] or "",
            "track_count": int(row[5] or 0),
            "listened_ms": int(row[6] or 0),
            "sample_track_path": row[7] or "",
        }
        for row in rows
    ]


def fetch_album_info(album_id: int) -> Optional[dict]:
    conn = db_connect()
    try:
        row = conn.execute(
            """SELECT id, artist, album_name, year, cover_path,
                      (SELECT COALESCE(SUM(ls.listened_ms), 0)
                       FROM listening_sessions ls
                       WHERE ls.artist=albums.artist AND ls.album=albums.album_name)
               FROM albums WHERE id=?""",
            (album_id,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return {
        "id": int(row[0]),
        "artist": safe_text(row[1], "Неизвестный исполнитель"),
        "album": safe_text(row[2], "Без названия"),
        "year": row[3],
        "cover_path": row[4] or "",
        "listened_ms": int(row[5] or 0),
    }


def fetch_album_tracks(album_id: int) -> list[dict]:
    conn = db_connect()
    try:
        rows = conn.execute(
            _base_track_sql() + " WHERE a.id=? ORDER BY t.id ASC",
            (album_id,),
        ).fetchall()
    finally:
        conn.close()
    return [_track_from_row(row) for row in rows]


def set_favorite(track_id: int, value: bool) -> None:
    conn = db_connect()
    try:
        conn.execute("UPDATE tracks SET favorite=? WHERE id=?", (1 if value else 0, track_id))
        conn.commit()
    finally:
        conn.close()


def fetch_favorite_tracks(music_folder: Path) -> list[dict]:
    conn = db_connect()
    try:
        rows = conn.execute(
            _base_track_sql() + " WHERE t.favorite=1 ORDER BY t.track_name COLLATE NOCASE, "
            "COALESCE(t.track_artist, a.artist) COLLATE NOCASE"
        ).fetchall()
    finally:
        conn.close()
    return [_track_from_row(row) for row in rows]


# ============================================================================
# ВСПОМОГАТЕЛЬНЫЕ ВИДЖЕТЫ
# ============================================================================


class ElidedLabel(QLabel):
    def __init__(self, text: str = "", color: str = TEXT, parent=None):
        super().__init__(parent)
        self._full_text = text or ""
        self._color = color
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._apply_color()
        self._refresh()

    def setText(self, text: str) -> None:
        text = text or ""
        if text == self._full_text:
            return
        self._full_text = text
        self._refresh()

    def full_text(self) -> str:
        return self._full_text

    def set_color(self, color: str) -> None:
        if color != self._color:
            self._color = color
            self._apply_color()
        self._refresh()

    def _apply_color(self) -> None:
        # Repolishing a stylesheet on every resize can trigger costly style
        # invalidations during hover/layout changes. Update it only on color changes.
        self.setStyleSheet(f"color: {self._color};")

    def setFont(self, font: QFont) -> None:
        super().setFont(font)
        self._refresh()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refresh()

    def _refresh(self) -> None:
        metrics = QFontMetrics(self.font())
        text = metrics.elidedText(
            self._full_text,
            Qt.TextElideMode.ElideRight,
            max(0, self.width()),
        )
        if self.text() != text:
            super().setText(text)
        tooltip = self._full_text if text != self._full_text else ""
        if self.toolTip() != tooltip:
            self.setToolTip(tooltip)


class ClickableElidedLabel(ElidedLabel):
    clicked = pyqtSignal()

    def __init__(
        self,
        text: str = "",
        color: str = TEXT,
        parent=None,
        compact: bool = False,
    ):
        super().__init__(text, color, parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setMouseTracking(True)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._compact = bool(compact)
        self._text_hit_width = 0
        self._hover_text = False
        self._apply_color()

    def _update_text_hit_width(self) -> int:
        # The QLabel may fill the row for layout purposes; only the rendered
        # text and its small horizontal padding should intercept clicks.
        metrics = QFontMetrics(self.font())
        self._text_hit_width = min(
            self.width(), metrics.horizontalAdvance(self.text()) + 10
        )
        return self._text_hit_width

    def _apply_color(self) -> None:
        focused = self.hasFocus()
        if getattr(self, "_compact", False):
            background = "rgba(138,118,43,22)" if focused else "transparent"
            self.setStyleSheet(
                f"color: {self._color}; border: none; border-radius: 5px; padding: 0px; background: {background};"
            )
            self.update()
            return

        border = "#8a762b" if focused else "transparent"
        background = "rgba(255,255,255,8)" if focused else "transparent"
        self.setStyleSheet(
            f"color: {self._color}; border: 1px solid {border}; border-radius: 5px; padding: 2px 4px; background: {background};"
        )

    def _apply_hover(self) -> None:
        if getattr(self, "_compact", False):
            self.setStyleSheet(
                f"color: {self._color}; border: none; border-radius: 5px; padding: 0px; background: rgba(255,255,255,8);"
            )
            self.update()
            return

        border = "#8a762b" if self.hasFocus() else "#494950"
        self.setStyleSheet(
            f"color: {self._color}; border: 1px solid {border}; border-radius: 5px; padding: 2px 4px; background: rgba(255,255,255,8);"
        )

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if getattr(self, "_compact", False) and self.hasFocus():
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QColor("#8a762b"))
            painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 5, 5)
            painter.end()

    def focusInEvent(self, event) -> None:
        self._apply_hover() if self._hover_text else self._apply_color()
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:
        self._apply_hover() if self._hover_text else self._apply_color()
        super().focusOutEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
            Qt.Key.Key_Space,
        ):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def enterEvent(self, event) -> None:
        self._update_text_hit_width()
        super().enterEvent(event)

    def mouseMoveEvent(self, event) -> None:
        hover_text = event.pos().x() <= self._update_text_hit_width()
        if hover_text != self._hover_text:
            self._hover_text = hover_text
            self._apply_hover() if hover_text else self._apply_color()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_text = False
        self._apply_color()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and event.pos().x() <= self._update_text_hit_width()
        ):
            self.clicked.emit()
            event.accept()
            return
        # Let clicks in the empty area pass through to the row/container,
        # so they perform the normal track-open action instead.
        event.ignore()
        super().mousePressEvent(event)



class IconButton(QToolButton):
    def __init__(
        self,
        text: str,
        size: int = 40,
        tooltip: str = "",
        checkable: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.setText(text)
        self.setFixedSize(size, size)
        self.setObjectName("IconButton")
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setToolTip(tooltip)
        self.setCheckable(checkable)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFont(QFont("Segoe UI Symbol", 20))


# ============================================================================
# САЙДБАР
# ============================================================================


class Sidebar(QFrame):
    home_clicked = pyqtSignal()
    collection_clicked = pyqtSignal()
    history_clicked = pyqtSignal()
    search_clicked = pyqtSignal()
    favorites_clicked = pyqtSignal()
    yearly_recap_clicked = pyqtSignal()
    folder_clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(SIDEBAR_WIDTH)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 20, 18, 18)
        root.setSpacing(5)

        logo_row = QHBoxLayout()
        logo_row.setContentsMargins(5, 0, 0, 0)
        logo = QLabel()
        logo.setObjectName("LogoMark")
        logo.setFixedSize(34, 34)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo_candidates = [
            Path(__file__).resolve().parent / "assets" / "local_music_moon.png",
            Path(sys.executable).resolve().parent / "assets" / "local_music_moon.png",
        ]
        logo_source = next((p for p in logo_candidates if p.is_file()), None)
        if logo_source is not None:
            logo_pixmap = QPixmap(str(logo_source))
            if not logo_pixmap.isNull():
                logo.setPixmap(logo_pixmap.scaled(
                    30, 30,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                ))
        else:
            logo.setText("☾")
        logo_row.addWidget(logo)
        logo_text = QLabel("LOCAL MUSIC")
        logo_text.setObjectName("LogoText")
        logo_row.addWidget(logo_text)
        logo_row.addStretch()
        root.addLayout(logo_row)

        sub = QLabel("Локальная библиотека")
        sub.setObjectName("SidebarSub")
        sub.setContentsMargins(40, 0, 0, 0)
        root.addWidget(sub)
        root.addSpacing(24)

        home = self._make_button("home", "Главная")
        collection = self._make_button("albums", "Альбомы")
        history = self._make_button("history", "История")
        yearly_recap = self._make_button("yearly", "Итоги года")
        search = self._make_button("search", "Поиск")
        favorites = self._make_button("favorites", "Любимые треки")
        self.btn_home = home
        self.btn_collection = collection
        self.btn_history = history
        self.btn_yearly = yearly_recap
        self.btn_search = search
        self.btn_favorites = favorites
        root.addWidget(home)
        root.addWidget(collection)
        root.addWidget(history)
        root.addWidget(yearly_recap)
        root.addWidget(search)
        root.addWidget(favorites)

        root.addSpacing(20)
        sep_label = QLabel("БИБЛИОТЕКА")
        sep_label.setObjectName("SidebarCaption")
        root.addWidget(sep_label)

        folder = self._make_button("folder", "Папка музыки")
        folder.setCheckable(False)
        folder.setAutoExclusive(False)
        self.btn_folder = folder
        root.addWidget(folder)

        self.path_label = QLabel("Папка не выбрана")
        self.path_label.setObjectName("SidebarPath")
        self.path_label.setWordWrap(True)
        self.path_label.setToolTip("")
        root.addWidget(self.path_label)

        root.addStretch(1)

        status = QLabel("●  offline · локальный режим")
        status.setObjectName("SidebarStatus")
        root.addWidget(status)

        self.btn_home.clicked.connect(self.home_clicked.emit)
        self.btn_collection.clicked.connect(self.collection_clicked.emit)
        self.btn_history.clicked.connect(self.history_clicked.emit)
        self.btn_yearly.clicked.connect(self.yearly_recap_clicked.emit)
        self.btn_search.clicked.connect(self.search_clicked.emit)
        self.btn_favorites.clicked.connect(self.favorites_clicked.emit)
        self.btn_folder.clicked.connect(self.folder_clicked.emit)

    def _icon_for(self, icon_key: str, active: bool = False) -> QIcon:
        # Draw icons with Qt primitives rather than SVG so packaged builds do not
        # depend on the optional Qt SVG image plugin.
        pixmap = QPixmap(24, 24)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        color = QColor("#ffdf00" if active else "#a9a9b2")
        painter.setPen(QPen(color, 1.8, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)

        if icon_key == "home":
            path = QPainterPath()
            path.moveTo(3, 10.5)
            path.lineTo(12, 3.2)
            path.lineTo(21, 10.5)
            path.moveTo(5.5, 9.5)
            path.lineTo(5.5, 20)
            path.lineTo(18.5, 20)
            path.lineTo(18.5, 9.5)
            path.moveTo(9.5, 20)
            path.lineTo(9.5, 14)
            path.lineTo(14.5, 14)
            path.lineTo(14.5, 20)
            painter.drawPath(path)
        elif icon_key == "albums":
            painter.drawRoundedRect(QRectF(4, 4, 13, 13), 2.2, 2.2)
            painter.drawRoundedRect(QRectF(8, 8, 13, 13), 2.2, 2.2)
        elif icon_key == "history":
            painter.drawEllipse(QRectF(3, 3, 18, 18))
            painter.drawLine(12, 7, 12, 12)
            painter.drawLine(12, 12, 16, 14)
        elif icon_key == "yearly":
            star = QPainterPath()
            star.moveTo(12, 2.5)
            star.lineTo(14.4, 8.7)
            star.lineTo(21, 9.1)
            star.lineTo(16, 13.4)
            star.lineTo(17.6, 20.5)
            star.lineTo(12, 16.7)
            star.lineTo(6.4, 20.5)
            star.lineTo(8, 13.4)
            star.lineTo(3, 9.1)
            star.lineTo(9.6, 8.7)
            star.closeSubpath()
            painter.drawPath(star)
        elif icon_key == "favorites":
            heart = QPainterPath()
            heart.moveTo(12, 20)
            heart.cubicTo(8, 17, 3, 13, 3, 8)
            heart.cubicTo(3, 3, 9, 2, 12, 7)
            heart.cubicTo(15, 2, 21, 3, 21, 8)
            heart.cubicTo(21, 13, 16, 17, 12, 20)
            painter.drawPath(heart)
        elif icon_key == "search":
            painter.drawEllipse(QRectF(4, 4, 13.5, 13.5))
            painter.drawLine(16, 16, 21, 21)
        elif icon_key == "folder":
            path = QPainterPath()
            path.moveTo(3, 7.5)
            path.lineTo(3, 18)
            path.quadTo(3, 20, 5, 20)
            path.lineTo(19, 20)
            path.quadTo(21, 20, 21, 18)
            path.lineTo(21, 9.5)
            path.quadTo(21, 7.5, 19, 7.5)
            path.lineTo(12, 7.5)
            path.lineTo(10, 5.5)
            path.lineTo(5, 5.5)
            path.quadTo(3, 5.5, 3, 7.5)
            painter.drawPath(path)
            painter.drawLine(3, 10, 21, 10)
        painter.end()
        return QIcon(pixmap)

    def _make_button(self, icon_key: str, title: str) -> QToolButton:
        button = QToolButton()
        button.setObjectName("SideButton")
        button.setText(title)
        button.setIcon(self._icon_for(icon_key))
        button.setProperty("iconKey", icon_key)
        button.setCheckable(True)
        button.setAutoExclusive(True)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setIconSize(QSize(20, 20))
        button.setMinimumHeight(46)
        button.setFont(QFont("Segoe UI", 12))
        button.setToolTip(title)
        button.toggled.connect(lambda checked, b=button, key=icon_key: b.setIcon(self._icon_for(key, checked)))
        return button

    def set_active(self, button: Optional[QToolButton]) -> None:
        for candidate in (
            self.btn_home,
            self.btn_collection,
            self.btn_history,
            self.btn_yearly,
            self.btn_search,
            self.btn_favorites,
        ):
            candidate.blockSignals(True)
            candidate.setChecked(candidate is button)
            candidate.blockSignals(False)

    def set_music_path(self, path: Optional[Path]) -> None:
        text = str(path) if path else "Папка не выбрана"
        self.path_label.setText(text)
        self.path_label.setToolTip(text)


# ============================================================================
# ПОИСК В ВЕРХНЕЙ ПАНЕЛИ
# ============================================================================


class SearchHeader(QWidget):
    submitted = pyqtSignal(str)
    text_changed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        root = QHBoxLayout(self)
        root.setContentsMargins(28, 16, 28, 8)
        root.setSpacing(12)

        self.icon = QLabel("⌕")
        self.icon.setObjectName("SearchIcon")
        self.icon.setFixedWidth(30)
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.icon)

        self.edit = QLineEdit()
        self.edit.setObjectName("SearchField")
        self.edit.setPlaceholderText("Поиск по трекам, исполнителям, альбомам и жанрам")
        self.edit.setClearButtonEnabled(True)
        self.edit.setFixedHeight(52)
        root.addWidget(self.edit, 1)

        self.status = QLabel("")
        self.status.setObjectName("HeaderStatus")
        root.addWidget(self.status)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(220)
        self._timer.timeout.connect(lambda: self.submitted.emit(self.edit.text().strip()))
        self.edit.textChanged.connect(self._on_changed)
        self.edit.returnPressed.connect(lambda: self.submitted.emit(self.edit.text().strip()))

    def _on_changed(self, text: str) -> None:
        self.text_changed.emit(text)
        self._timer.start()

    def clear(self) -> None:
        self.edit.clear()


# ============================================================================
# СОРТИРОВКА
# ============================================================================


class SortBar(QWidget):
    changed = pyqtSignal(str, bool)

    def __init__(self, items: list[str], parent=None):
        super().__init__(parent)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        self.combo = QComboBox()
        self.combo.setObjectName("Combo")
        self.combo.addItems(items)
        self.combo.setMinimumWidth(162)
        root.addWidget(self.combo)

        self.direction = IconButton("↑", 48, "По возрастанию / по убыванию", True)
        root.addWidget(self.direction)

        self.combo.currentTextChanged.connect(self._emit)
        self.direction.toggled.connect(self._emit)

    def _emit(self) -> None:
        self.direction.setText("↓" if self.direction.isChecked() else "↑")
        self.changed.emit(self.combo.currentText(), self.direction.isChecked())

    def current(self) -> tuple[str, bool]:
        return self.combo.currentText(), self.direction.isChecked()


# ============================================================================
# СТРОКА ТРЕКА
# ============================================================================


class TrackRow(QWidget):
    clicked = pyqtSignal(int)
    favorite_changed = pyqtSignal(int, bool)
    artist_clicked = pyqtSignal(str)
    album_clicked = pyqtSignal(int, str)

    def __init__(self, index: int, track: dict, music_folder: Path, parent=None):
        super().__init__(parent)
        self.index = index
        self.track = track
        self.music_folder = music_folder
        self.playing = False
        self.cover_requested = False
        self.setObjectName("TrackRow")
        self.setProperty("playing", False)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(TRACK_ROW_HEIGHT)

        root = QHBoxLayout(self)
        root.setContentsMargins(10, 6, 16, 6)
        root.setSpacing(12)

        self.num = QLabel(str(index + 1))
        self.num.setObjectName("RowNum")
        self.num.setFixedWidth(28)
        self.num.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(self.num)

        self.cover = AsyncCover(46, 8)
        root.addWidget(self.cover)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 2, 0, 2)
        text_col.setSpacing(2)
        title = ElidedLabel(safe_text(track.get("track_name"), "Неизвестный трек"))
        title_font = QFont("Segoe UI", 10)
        title_font.setWeight(QFont.Weight.DemiBold)
        title.setFont(title_font)
        self.title = title
        text_col.addWidget(title)

        artist = ClickableElidedLabel(safe_text(track.get("track_artist") or track.get("artist"), "Неизвестный исполнитель"), MUTED)
        artist.setFont(QFont("Segoe UI", 9))
        self.artist = artist
        artist.clicked.connect(lambda: self.artist_clicked.emit(self.artist.full_text()))
        text_col.addWidget(artist)
        root.addLayout(text_col, 6)

        self.album = ClickableElidedLabel(safe_text(track.get("album"), "—"), DIM)
        self.album.setFont(QFont("Segoe UI", 9))
        self.album.setMinimumWidth(150)
        self.album.clicked.connect(lambda: self.album_clicked.emit(int(self.track.get("album_id") or 0), self.album.full_text()))
        root.addWidget(self.album, 4)

        self.favorite_button = IconButton(
            "♥" if track.get("favorite") else "♡",
            56,
            "Убрать из избранного" if track.get("favorite") else "Добавить в избранное",
            checkable=True,
        )
        self.favorite_button.setObjectName("TrackFavoriteButton")
        self.favorite_button.setChecked(bool(track.get("favorite")))
        self.favorite_button.setFont(QFont("Segoe UI Symbol", 32))
        self.favorite_button.clicked.connect(self._toggle_favorite)
        root.addWidget(self.favorite_button)

        self.duration = QLabel(format_ms(track.get("duration_ms")))
        self.duration.setObjectName("RowDuration")
        self.duration.setFixedWidth(64)
        self.duration.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(self.duration)

        # Compact metadata: title, artist, album and duration only.
        for child in (
            self.num,
            self.cover,
            self.title,
            self.duration,
        ):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def _toggle_favorite(self) -> None:
        value = self.favorite_button.isChecked()
        self.favorite_button.setText("♥" if value else "♡")
        self.favorite_button.setToolTip("Убрать из избранного" if value else "Добавить в избранное")
        self.favorite_changed.emit(int(self.track.get("id") or 0), value)

    def set_favorite(self, value: bool) -> None:
        value = bool(value)
        self.track["favorite"] = value
        self.favorite_button.blockSignals(True)
        self.favorite_button.setChecked(value)
        self.favorite_button.setText("♥" if value else "♡")
        self.favorite_button.setToolTip("Убрать из избранного" if value else "Добавить в избранное")
        self.favorite_button.blockSignals(False)

    def _resolved_cover(self) -> str:
        cover = self.track.get("cover_path") or ""
        return cover if is_valid_cover_file(cover) else ""

    def ensure_cover(self) -> None:
        if self.cover_requested:
            return
        self.cover_requested = True
        audio_path = resolve_track_path(self.track, self.music_folder)
        self.cover.load_track(audio_path, self._resolved_cover())

    def set_playing(self, state: bool) -> None:
        state = bool(state)
        if self.playing == state:
            return
        self.playing = state
        self.setProperty("playing", state)
        self.num.setText("▶" if state else str(self.index + 1))
        self.title.set_color(ACCENT if state else TEXT)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def contextMenuEvent(self, event) -> None:
        path = resolve_track_path(self.track, self.music_folder)
        menu = QMenu(self)
        play = menu.addAction("▶  Играть")
        menu.addSeparator()
        copy_path = menu.addAction("Копировать путь")
        open_folder = menu.addAction("Открыть папку")
        menu.addSeparator()
        chosen = menu.exec(event.globalPos())
        if chosen == play:
            self.clicked.emit(self.index)
        elif chosen == copy_path:
            QApplication.clipboard().setText(path)
        elif chosen == open_folder:
            from PyQt6.QtGui import QDesktopServices
            folder = str(Path(path).parent) if path else ""
            if folder:
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        super().contextMenuEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.index)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.index)
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
            Qt.Key.Key_Space,
        ):
            self.clicked.emit(self.index)
            event.accept()
            return
        super().keyPressEvent(event)


class TrackList(QWidget):
    track_clicked = pyqtSignal(int)
    favorite_changed = pyqtSignal(int, bool)
    artist_clicked = pyqtSignal(str)
    album_clicked = pyqtSignal(int, str)

    def __init__(self, music_folder: Path, parent=None):
        super().__init__(parent)
        self.music_folder = music_folder
        self.tracks: list[dict] = []
        self.rows: list[TrackRow] = []
        self.loaded = 0
        self.playing_path = ""
        self.batch = TRACK_BATCH

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(2)
        self.container = root
        self.container.addStretch(1)

    def set_tracks(self, tracks: list[dict]) -> None:
        self.tracks = list(tracks or [])
        self._clear_rows()
        self.loaded = 0
        self._append_batch()

    def _clear_rows(self) -> None:
        for row in self.rows:
            row.setParent(None)
            row.deleteLater()
        self.rows.clear()

    def _append_batch(self) -> None:
        if self.loaded >= len(self.tracks):
            return
        end = min(len(self.tracks), self.loaded + self.batch)
        for index in range(self.loaded, end):
            row = TrackRow(index, self.tracks[index], self.music_folder, self)
            row.clicked.connect(self.track_clicked.emit)
            row.favorite_changed.connect(self.favorite_changed.emit)
            row.artist_clicked.connect(self.artist_clicked.emit)
            row.album_clicked.connect(self.album_clicked.emit)
            if self.playing_path:
                row.set_playing(self.tracks[index].get("file_path") == self.playing_path)
            self.container.insertWidget(self.container.count() - 1, row)
            self.rows.append(row)
        self.loaded = end

    def maybe_load_more(self, scroll_value: int, maximum: int) -> None:
        if self.loaded >= len(self.tracks):
            return
        if maximum <= 0 or maximum - scroll_value < 900:
            self._append_batch()

    def load_visible_covers(self, scroll_value: int, viewport_height: int) -> None:
        if not self.rows:
            return
        first = max(0, scroll_value // max(1, TRACK_ROW_HEIGHT) - 4)
        count = viewport_height // TRACK_ROW_HEIGHT + 10
        last = min(len(self.rows), first + count)
        for row in self.rows[first:last]:
            row.ensure_cover()

    def set_playing_path(self, path: Optional[str]) -> None:
        self.playing_path = path or ""
        for row in self.rows:
            row.set_playing(bool(self.playing_path and row.track.get("file_path") == self.playing_path))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        QTimer.singleShot(0, lambda: self.load_visible_covers(0, self.height()))


# ============================================================================
# КАРТОЧКА АЛЬБОМА
# ============================================================================


class AlbumCard(QFrame):
    clicked = pyqtSignal(int)
    artist_clicked = pyqtSignal(str)
    play_requested = pyqtSignal(int)

    def __init__(self, album: dict, parent=None):
        super().__init__(parent)
        self.album_id = int(album["id"])
        self.setObjectName("AlbumCard")
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedSize(ALBUM_CARD_WIDTH, ALBUM_CARD_HEIGHT)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 12)
        root.setSpacing(8)

        cover_wrap = QWidget()
        cover_wrap.setFixedSize(ALBUM_COVER_SIZE, ALBUM_COVER_SIZE)
        cover_wrap.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        cover_layout = QVBoxLayout(cover_wrap)
        cover_layout.setContentsMargins(0, 0, 0, 0)
        self.cover = AsyncCover(ALBUM_COVER_SIZE, 14, cover_wrap)
        cover_layout.addWidget(self.cover)

        self.play_button = IconButton("▶", 52, "Играть альбом", parent=cover_wrap)
        self.play_button.setObjectName("AlbumPlayButton")
        self.play_button.setVisible(False)
        self._play_target_visible = False
        self._play_opacity = QGraphicsOpacityEffect(self.play_button)
        self._play_opacity.setOpacity(0.0)
        self.play_button.setGraphicsEffect(self._play_opacity)
        self._play_animation = QPropertyAnimation(self._play_opacity, b"opacity", self)
        self._play_animation.setDuration(140)
        self._play_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._play_animation.finished.connect(self._finish_play_visibility)
        self.play_button.move(ALBUM_COVER_SIZE - 60, ALBUM_COVER_SIZE - 60)
        self.play_button.clicked.connect(lambda: self.play_requested.emit(self.album_id))
        root.addWidget(cover_wrap, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.cover_wrap = cover_wrap

        self.title = ElidedLabel(safe_text(album.get("album"), "Без названия"))
        title_font = QFont("Segoe UI", 10)
        title_font.setWeight(QFont.Weight.DemiBold)
        self.title.setFont(title_font)
        self.title.setFixedHeight(20)
        self.title.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        root.addWidget(self.title)

        artist = safe_text(album.get("artist"), "Неизвестный исполнитель")
        year = album.get("year")
        count = int(album.get("track_count") or 0)
        suffix = []
        if year:
            suffix.append(str(year))
        suffix.append(f"{count} тр." if count else "нет треков")
        listened_ms = int(album.get("listened_ms") or 0)
        if listened_ms > 0:
            suffix.append(f"слушали {format_listening_ms(listened_ms)}")
        self.subtitle = ClickableElidedLabel(
            f"{artist}  •  " + "  •  ".join(suffix),
            MUTED,
            compact=True,
        )
        self.subtitle.setFont(QFont("Segoe UI", 9))
        self.subtitle.setFixedHeight(20)
        self.subtitle.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.subtitle.clicked.connect(lambda: self.artist_clicked.emit(artist))
        root.addWidget(self.subtitle)

        self.cover_path = album.get("cover_path") or ""
        self.sample_track_path = str(album.get("sample_track_path") or "")
        self.cover_requested = False

    def ensure_cover(self) -> None:
        if self.cover_requested:
            return
        self.cover_requested = True
        path = self.cover_path if is_valid_cover_file(self.cover_path) else ""
        if self.sample_track_path and Path(self.sample_track_path).is_file():
            self.cover.load_track(self.sample_track_path, path)
        else:
            self.cover.load(path)

    def set_play_visible(self, visible: bool) -> None:
        visible = bool(visible)
        self._play_target_visible = visible
        current_opacity = self._play_opacity.opacity()
        self._play_animation.stop()

        if visible:
            if not self.play_button.isVisible():
                self.play_button.setVisible(True)
            if current_opacity >= 0.999:
                return
            self._play_animation.setStartValue(current_opacity)
            self._play_animation.setEndValue(1.0)
        else:
            if not self.play_button.isVisible():
                return
            if current_opacity <= 0.001:
                self.play_button.setVisible(False)
                return
            self._play_animation.setStartValue(current_opacity)
            self._play_animation.setEndValue(0.0)

        self._play_animation.start()

    def _finish_play_visibility(self) -> None:
        if not self._play_target_visible and self._play_opacity.opacity() <= 0.01:
            self.play_button.setVisible(False)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.album_id)
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
            Qt.Key.Key_Space,
        ):
            self.clicked.emit(self.album_id)
            event.accept()
            return
        super().keyPressEvent(event)

    def enterEvent(self, event) -> None:
        self.play_button.setVisible(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        # Child widgets can briefly receive the pointer while the user moves
        # over the artwork. Defer hiding until the pointer is confirmed outside
        # the whole card; this prevents enter/leave churn and visible flicker.
        QTimer.singleShot(45, self._sync_hover_controls)
        super().leaveEvent(event)

    def _sync_hover_controls(self) -> None:
        pointer = self.mapFromGlobal(QCursor.pos())
        self.set_play_visible(self.isVisible() and self.rect().contains(pointer))


# ============================================================================
# БЛОК «СЕЙЧАС ИГРАЕТ»
# ============================================================================


class NowPlayingHero(QFrame):
    open_album_requested = pyqtSignal()
    artist_clicked = pyqtSignal(str)
    open_folder_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("NowPlayingHero")
        self.setMinimumHeight(222)
        self.setMaximumHeight(222)

        root = QHBoxLayout(self)
        root.setContentsMargins(24, 18, 26, 18)
        root.setSpacing(24)

        self.cover = AsyncCover(186, 16)
        root.addWidget(self.cover, alignment=Qt.AlignmentFlag.AlignVCenter)

        info = QVBoxLayout()
        info.setContentsMargins(0, 6, 0, 6)
        info.setSpacing(5)

        self.caption = QLabel("ВЫБРАННЫЙ ТРЕК")
        self.caption.setObjectName("AccentCaption")
        self._is_playing = False
        info.addWidget(self.caption)

        self.title = QLabel("Ничего не играет")
        self.title.setObjectName("HeroTitle")
        self.title.setWordWrap(True)
        info.addWidget(self.title)

        self.artist = ClickableElidedLabel("—", "#f0f0f3")
        self.artist.setObjectName("HeroArtist")
        self.artist.clicked.connect(lambda: self.artist_clicked.emit(self.artist.full_text()))
        info.addWidget(self.artist)

        self.album = ClickableElidedLabel("Альбом: —", "#b1b1b5")
        self.album.setObjectName("HeroMeta")
        self.album.clicked.connect(self.open_album_requested.emit)
        info.addWidget(self.album)

        self.meta = QLabel("Жанр: —  •  Год: —  •  Длительность: —")
        self.meta.setObjectName("HeroMetaSecondary")
        info.addWidget(self.meta)

        path_row = QHBoxLayout()
        path_row.setSpacing(8)
        self.open_album = QPushButton("Открыть альбом")
        self.open_album.setObjectName("GhostButton")
        self.open_album.clicked.connect(self.open_album_requested.emit)
        path_row.addWidget(self.open_album)
        self.open_folder = QPushButton("Открыть папку")
        self.open_folder.setObjectName("GhostButton")
        self.open_folder.clicked.connect(self.open_folder_requested.emit)
        path_row.addWidget(self.open_folder)
        path_row.addStretch()
        info.addLayout(path_row)
        info.addStretch()

        root.addLayout(info, 1)

    def set_playing(self, playing: bool) -> None:
        playing = bool(playing)
        if self._is_playing == playing:
            return
        self._is_playing = playing
        self.caption.setText("СЕЙЧАС ИГРАЕТ" if playing else "ВЫБРАННЫЙ ТРЕК")

    def set_track(self, track: Optional[dict]) -> None:
        if not track:
            self.set_playing(False)
            self.title.setText("Ничего не играет")
            self.artist.setText("—")
            self.album.setText("Альбом: —")
            self.meta.setText("Жанр: —  •  Год: —  •  Длительность: —")
            self.cover.reset()
            return
        self.title.setText(safe_text(track.get("track_name"), "Неизвестный трек"))
        self.artist.setText(safe_text(track.get("track_artist") or track.get("artist"), "Неизвестный исполнитель"))
        self.album.setText(f"Альбом: {safe_text(track.get('album'), '—')}")
        self.meta.setText(
            f"Жанр: {safe_text(track.get('genre'), 'Разное')}  •  "
            f"Год: {track.get('year') or '—'}  •  "
            f"Длительность: {format_ms(track.get('duration_ms'))}"
        )
        cover = track.get("cover_path") or ""
        fallback = cover if is_valid_cover_file(cover) else ""
        audio_path = str(track.get("file_path") or "")
        if audio_path and Path(audio_path).is_file():
            self.cover.load_track(audio_path, fallback)
        else:
            self.cover.load(fallback)


# ============================================================================
# ДОМАШНЯЯ СТРАНИЦА
# ============================================================================


class AlbumQuerySignals(QObject):
    finished = pyqtSignal(int, object, str)


class AlbumQueryTask(QRunnable):
    """Loads album summaries from SQLite without blocking the Qt UI thread."""

    def __init__(self, generation: int, sort_mode: str, reverse: bool):
        super().__init__()
        self.generation = generation
        self.sort_mode = sort_mode
        self.reverse = reverse
        self.signals = AlbumQuerySignals()
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            albums = fetch_albums(self.sort_mode, self.reverse)
            self.signals.finished.emit(self.generation, albums, "")
        except Exception as exc:
            self.signals.finished.emit(self.generation, [], str(exc))


class HomePage(QWidget):
    album_selected = pyqtSignal(int)
    artist_selected = pyqtSignal(str)
    album_play_requested = pyqtSignal(int)
    play_all = pyqtSignal()
    shuffle_all = pyqtSignal()
    sort_changed = pyqtSignal(str, bool)
    online_cover_search_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._albums: list[dict] = []
        self.cards: list[AlbumCard] = []
        self._loaded_once = False
        self._created = 0
        self._columns = 1
        self._query_generation = 0
        self._query_in_progress = False
        self._query_task = None
        self._sort_mode = "Количество треков"
        self._reverse = True
        self._cover_update_timer = QTimer(self)
        self._cover_update_timer.setSingleShot(True)
        self._cover_update_timer.setInterval(24)
        self._cover_update_timer.timeout.connect(self._update_visible_covers)

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 8, 28, 22)
        root.setSpacing(15)

        heading = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Альбомы")
        title.setObjectName("PageTitle")
        title_box.addWidget(title)
        self.count = QLabel("Загрузка альбомов…")
        self.count.setObjectName("MutedText")
        title_box.addWidget(self.count)
        heading.addLayout(title_box)
        heading.addStretch()

        self.sort = SortBar(["Исполнитель", "Название", "Год", "Количество треков"])
        self.sort.combo.blockSignals(True)
        self.sort.direction.blockSignals(True)
        self.sort.combo.setCurrentText("Количество треков")
        self.sort.direction.setChecked(True)
        self.sort.direction.setText("↓")
        self.sort.direction.blockSignals(False)
        self.sort.combo.blockSignals(False)
        self.sort.changed.connect(self.sort_changed.emit)
        heading.addWidget(self.sort)

        self.online_covers_button = QPushButton("Обложки онлайн")
        self.online_covers_button.setObjectName("GhostButton")
        self.online_covers_button.setToolTip(
            "Найти изображения для альбомов без локальных обложек. Поиск выполняется только по нажатию."
        )
        self.online_covers_button.clicked.connect(self.online_cover_search_requested.emit)
        heading.addWidget(self.online_covers_button)

        shuffle = PlayerModeButton("shuffle")
        shuffle.setCheckable(False)
        shuffle.setToolTip("Перемешать всю библиотеку")
        shuffle.clicked.connect(self.shuffle_all.emit)
        heading.addWidget(shuffle)

        listen = QPushButton("▶  Слушать всё")
        listen.setObjectName("AccentButton")
        listen.clicked.connect(self.play_all.emit)
        heading.addWidget(listen)
        root.addLayout(heading)

        self.now = NowPlayingHero()
        self.now.setVisible(False)
        root.addWidget(self.now)

        section = QLabel("Альбомы")
        section.setObjectName("SectionTitle")
        root.addWidget(section)

        self.empty = QLabel("")
        self.empty.setObjectName("EmptyState")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setVisible(False)
        root.addWidget(self.empty, 1)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("ScrollArea")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.grid_widget = QWidget()
        self.grid = QGridLayout(self.grid_widget)
        self.grid.setContentsMargins(4, 4, 4, 20)
        self.grid.setHorizontalSpacing(20)
        self.grid.setVerticalSpacing(20)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.scroll.setWidget(self.grid_widget)
        root.addWidget(self.scroll, 1)

        self.scroll.verticalScrollBar().valueChanged.connect(
            lambda _v: self._cover_update_timer.start()
        )
        self._relayout_timer = QTimer(self)
        self._relayout_timer.setSingleShot(True)
        self._relayout_timer.setInterval(160)
        self._relayout_timer.timeout.connect(self._relayout)

    def load_albums(self, mode="Количество треков", reverse=True) -> None:
        self._loaded_once = True
        self._sort_mode = mode
        self._reverse = bool(reverse)
        self._query_generation += 1
        generation = self._query_generation
        self._query_in_progress = True
        self.count.setText("Загружаем альбомы…")
        if self._albums:
            self.empty.hide()
            self.scroll.show()
        else:
            self.empty.setText("Загружаем альбомы…")
            self.empty.show()
            self.scroll.hide()

        # SQLite aggregation is now off the UI thread. Stale query results are
        # discarded when the user changes sorting or a newer refresh is requested.
        task = AlbumQueryTask(generation, mode, self._reverse)
        self._query_task = task
        task.signals.finished.connect(self._albums_loaded)
        QThreadPool.globalInstance().start(task)

    def _albums_loaded(self, generation: int, albums: list, error: str) -> None:
        if generation != self._query_generation:
            return

        self._query_in_progress = False
        self._query_task = None
        if error:
            self.count.setToolTip(error)
            if self._albums:
                self.count.setText(
                    "Не удалось обновить · показана предыдущая версия"
                )
                self.empty.hide()
                self.scroll.show()
            else:
                self.count.setText("Не удалось загрузить библиотеку")
                self.empty.setText(
                    "Не удалось загрузить альбомы.\n"
                    "Проверь доступность папки с музыкой и запусти сканирование ещё раз."
                )
                self.empty.show()
                self.scroll.hide()
            return

        self.count.setToolTip("")
        self._render_albums(albums)

    def _render_albums(self, albums: list[dict]) -> None:
        self._albums = list(albums)
        self.count.setText(f"{len(self._albums)} альбомов")

        for card in self.cards:
            card.setParent(None)
            card.deleteLater()
        self.cards.clear()
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        width = max(750, self.scroll.viewport().width())
        self._columns = max(2, min(8, (width - 24) // (ALBUM_CARD_WIDTH + 20)))
        self._created = 0

        if not self._albums:
            self.grid_widget.setMinimumHeight(1)
            self.scroll.verticalScrollBar().setValue(0)
            self.empty.setText(
                "Альбомов пока нет.\n"
                "Добавь музыку в выбранную папку, чтобы они появились здесь."
            )
            self.empty.show()
            self.scroll.hide()
            return

        self.empty.hide()
        self.scroll.show()

        # Reserve the full scroll height without creating a QWidget for every
        # album. Cards are materialized only near the viewport as the user scrolls.
        row_step = ALBUM_CARD_HEIGHT + self.grid.verticalSpacing()
        row_count = (len(self._albums) + self._columns - 1) // self._columns
        margins = self.grid.contentsMargins()
        self.grid_widget.setMinimumHeight(
            max(1, row_count * row_step + margins.top() + margins.bottom())
        )
        self._append_album_batch()
        QTimer.singleShot(0, self._update_visible_covers)

    def _append_album_batch(self) -> None:
        if self._created >= len(self._albums):
            return

        end = min(len(self._albums), self._created + ALBUM_BATCH)
        for pos in range(self._created, end):
            card = AlbumCard(self._albums[pos])
            card.clicked.connect(self.album_selected.emit)
            card.artist_clicked.connect(self.artist_selected.emit)
            card.play_requested.connect(self.album_play_requested.emit)
            self.grid.addWidget(card, pos // self._columns, pos % self._columns)
            self.cards.append(card)
        self._created = end

    def _update_visible_covers(self) -> None:
        if not self._albums:
            return

        bar = self.scroll.verticalScrollBar()
        value = max(0, bar.value())
        viewport_height = max(1, self.scroll.viewport().height())
        row_step = max(1, ALBUM_CARD_HEIGHT + self.grid.verticalSpacing())

        first_row = max(0, value // row_step - 2)
        last_row = (value + viewport_height) // row_step + 3
        # Include a few rows ahead so scrolling does not reveal blank cards.
        needed_end = min(len(self._albums), (last_row + 1) * self._columns)

        if self._created < needed_end:
            # Add one batch per event-loop turn. Dragging the scrollbar far down
            # should not synchronously instantiate thousands of widgets at once.
            before = self._created
            self._append_album_batch()
            if self._created < needed_end and self._created > before:
                self._cover_update_timer.start(0)
                return
            if self._created == before:
                return

        first_index = first_row * self._columns
        last_index = min(self._created, needed_end)
        for card in self.cards[first_index:last_index]:
            card.ensure_cover()

    def set_now_playing(
        self,
        track: Optional[dict],
        playing: Optional[bool] = None,
    ) -> None:
        self.now.set_track(track)
        if playing is not None:
            self.now.set_playing(playing)
        self.now.setVisible(track is not None)

    def _relayout(self) -> None:
        if not self._loaded_once:
            return
        width = max(750, self.scroll.viewport().width())
        columns = max(2, min(8, (width - 24) // (ALBUM_CARD_WIDTH + 20)))
        if columns != self._columns:
            if self._query_in_progress:
                # The upcoming query result will be rendered using the new width.
                return
            # Resizing changes layout, not the album data; avoid another SQLite query.
            self._render_albums(self._albums)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._relayout_timer.start()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._loaded_once:
            mode, reverse = self.sort.current()
            QTimer.singleShot(0, lambda: self.load_albums(mode, reverse))
        else:
            QTimer.singleShot(0, self._update_visible_covers)


# ============================================================================
# СТРАНИЦА АЛЬБОМА
# ============================================================================


class AlbumPage(QWidget):
    back = pyqtSignal()
    artist_clicked = pyqtSignal(str)
    play_from = pyqtSignal(int)

    def __init__(self, music_folder: Path, parent=None):
        super().__init__(parent)
        self.music_folder = music_folder
        self.album_id: Optional[int] = None
        self.tracks: list[dict] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 8, 28, 22)
        root.setSpacing(15)

        top = QHBoxLayout()
        back = IconButton("←", 40, "Назад")
        back.clicked.connect(self.back.emit)
        top.addWidget(back)
        crumb = QLabel("Коллекция  /  Альбом")
        crumb.setObjectName("MutedText")
        top.addWidget(crumb)
        top.addStretch()
        root.addLayout(top)

        self.hero = QFrame()
        self.hero.setObjectName("AlbumHero")
        hero_root = QHBoxLayout(self.hero)
        hero_root.setContentsMargins(24, 20, 26, 20)
        hero_root.setSpacing(22)

        self.cover = AsyncCover(184, 16)
        hero_root.addWidget(self.cover)

        info = QVBoxLayout()
        info.setContentsMargins(0, 4, 0, 4)
        info.setSpacing(5)
        cap = QLabel("АЛЬБОМ")
        cap.setObjectName("AccentCaption")
        info.addWidget(cap)
        self.title = QLabel("Альбом")
        self.title.setObjectName("PageTitleLarge")
        self.title.setWordWrap(True)
        info.addWidget(self.title)
        self.artist = ClickableElidedLabel("—", "#f0f0f3")
        self.artist.setObjectName("HeroArtist")
        self.artist.clicked.connect(lambda: self.artist_clicked.emit(self.artist.full_text()))
        info.addWidget(self.artist)
        self.details = QLabel("—")
        self.details.setObjectName("MutedText")
        info.addWidget(self.details)
        info.addStretch()

        actions = QHBoxLayout()
        play = QPushButton("▶  Слушать")
        play.setObjectName("AccentButton")
        play.clicked.connect(lambda: self.play_from.emit(0))
        actions.addWidget(play)
        self.open_folder = QPushButton("Открыть папку")
        self.open_folder.setObjectName("GhostButton")
        actions.addWidget(self.open_folder)
        actions.addStretch()
        info.addLayout(actions)
        hero_root.addLayout(info, 1)
        root.addWidget(self.hero)

        header = QHBoxLayout()
        title_tracks = QLabel("Треки")
        title_tracks.setObjectName("SectionTitle")
        header.addWidget(title_tracks)
        header.addStretch()
        root.addLayout(header)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("ScrollArea")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.track_list = TrackList(self.music_folder)
        self.track_list.track_clicked.connect(self.play_from.emit)
        self.scroll.setWidget(self.track_list)
        self.scroll.verticalScrollBar().valueChanged.connect(self._on_scroll)
        root.addWidget(self.scroll, 1)

    def load(self, album_id: int) -> None:
        self.album_id = album_id
        info = fetch_album_info(album_id)
        self.tracks = fetch_album_tracks(album_id)
        if not info:
            self.title.setText("Альбом не найден")
            self.artist.setText("—")
            self.details.setText("")
            self.cover.reset()
            self.track_list.set_tracks([])
            return

        self.title.setText(info["album"])
        self.artist.setText(info["artist"])
        listened_ms = int(info.get("listened_ms") or 0)
        played_hint = f"  •  прослушано {format_listening_ms(listened_ms)}" if listened_ms else ""
        self.details.setText(
            f"{info.get('year') or 'Год не указан'}  •  {len(self.tracks)} треков{played_hint}"
        )
        cover = info.get("cover_path") or (self.tracks[0].get("cover_path") if self.tracks else "")
        fallback = cover if is_valid_cover_file(cover) else ""
        if self.tracks:
            audio_path = resolve_track_path(self.tracks[0], self.music_folder)
            self.cover.load_track(audio_path, fallback)
        else:
            self.cover.load(fallback)
        self.track_list.set_tracks(self.tracks)
        QTimer.singleShot(0, lambda: self.track_list.load_visible_covers(0, self.scroll.viewport().height()))

        def open_folder() -> None:
            if not self.tracks:
                return
            path = resolve_track_path(self.tracks[0], self.music_folder)
            from PyQt6.QtGui import QDesktopServices
            if path:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))

        try:
            self.open_folder.clicked.disconnect()
        except TypeError:
            pass
        self.open_folder.clicked.connect(open_folder)

    def _on_scroll(self, value: int) -> None:
        bar = self.scroll.verticalScrollBar()
        self.track_list.maybe_load_more(value, bar.maximum())
        self.track_list.load_visible_covers(value, self.scroll.viewport().height())


# ============================================================================
# БИБЛИОТЕКА / ПОИСК
# ============================================================================


class LibraryPage(QWidget):
    track_clicked = pyqtSignal(int)
    play_all = pyqtSignal()
    shuffle_all = pyqtSignal()

    def __init__(self, music_folder: Path, parent=None):
        super().__init__(parent)
        self.setObjectName("LibraryPage")
        self.music_folder = music_folder
        self.results: list[dict] = []
        self.sort_mode = "Название"
        self.reverse = False
        self.genre = None
        self._genre_filter_values: dict[str, tuple[str, ...] | None] = {"Все жанры": None}

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 8, 28, 22)
        root.setSpacing(14)

        head = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Треки")
        title.setObjectName("PageTitle")
        self.title_label = title
        title_box.addWidget(title)
        self.count = QLabel("Загрузка…")
        self.count.setObjectName("MutedText")
        title_box.addWidget(self.count)
        head.addLayout(title_box)
        head.addStretch()

        self.genre_combo = QComboBox()
        self.genre_combo.setObjectName("Combo")
        self.genre_combo.setMinimumWidth(164)
        self.genre_combo.addItem("Все жанры")
        try:
            for label, raw_values in genre_display_options(fetch_genres()):
                # Keep the actual audio-tag values behind each Russian label.
                if label == "Все жанры":
                    label = "Все жанры (исходный тег)"
                self.genre_combo.addItem(label)
                self._genre_filter_values[label] = raw_values
        except Exception:
            pass
        self.genre_combo.currentTextChanged.connect(self._genre_changed)
        head.addWidget(self.genre_combo)

        self.sort = SortBar(
            [
                "Время прослушивания",
                "Название",
                "Исполнитель",
                "Альбом",
                "Жанр",
                "Год",
                "Длительность",
                "Размер файла",
                "Изменение файла",
            ]
        )
        self.sort.combo.blockSignals(True)
        self.sort.direction.blockSignals(True)
        self.sort.combo.setCurrentText("Название")
        self.sort.direction.setChecked(False)
        self.sort.direction.setText("↑")
        self.sort.direction.blockSignals(False)
        self.sort.combo.blockSignals(False)
        self.sort.changed.connect(self._sort_changed)
        head.addWidget(self.sort)

        shuffle = PlayerModeButton("shuffle")
        shuffle.setCheckable(False)
        shuffle.setToolTip("Перемешать результат")
        shuffle.clicked.connect(self.shuffle_all.emit)
        head.addWidget(shuffle)

        play = QPushButton("▶  Слушать")
        play.setObjectName("AccentButton")
        play.clicked.connect(self.play_all.emit)
        head.addWidget(play)
        root.addLayout(head)

        columns = QHBoxLayout()
        columns.setContentsMargins(10, 0, 16, 0)
        columns.setSpacing(12)
        for text, width in (
            ("", 28),
            ("", 46),
            ("Название / исполнитель", 0),
            ("Альбом", 0),
            ("", 56),
            ("Длительность", 64),
        ):
            label = QLabel(text)
            label.setObjectName("TableHeader")
            if width:
                label.setFixedWidth(width)
            elif text == "Альбом":
                label.setMinimumWidth(150)
                columns.addWidget(label, 4)
                continue
            columns.addWidget(label, 6 if text == "Название / исполнитель" else 0)
        root.addLayout(columns)

        self.empty = QLabel("")
        self.empty.setObjectName("EmptyState")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setVisible(False)
        root.addWidget(self.empty, 1)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("ScrollArea")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.track_list = TrackList(self.music_folder)
        self.track_list.track_clicked.connect(self._clicked)
        self.scroll.setWidget(self.track_list)
        self.scroll.verticalScrollBar().valueChanged.connect(self._on_scroll)
        root.addWidget(self.scroll, 1)

    def _clicked(self, index: int) -> None:
        self.track_clicked.emit(index)

    def refresh(self, query: str = "") -> None:
        self.genre = self._genre_filter_values.get(self.genre_combo.currentText())
        try:
            results = search_tracks(
                query,
                self.genre,
                self.sort_mode,
                self.reverse,
                self.music_folder,
            )
        except Exception as exc:
            self.count.setText("Не удалось загрузить треки")
            self.count.setToolTip(str(exc))
            if self.results:
                self.empty.hide()
                self.scroll.show()
            else:
                self.empty.setText(
                    "Не удалось прочитать музыкальную библиотеку.\n"
                    "Проверь доступность папки с музыкой и запусти сканирование ещё раз."
                )
                self.empty.show()
                self.scroll.hide()
            return

        self.results = list(results or [])
        self.count.setToolTip("")
        self.count.setText(f"{len(self.results)} треков")
        self.track_list.set_tracks(self.results)
        if self.results:
            self.empty.hide()
            self.scroll.show()
        else:
            self.empty.setText(
                "Треки не найдены.\n"
                "Измени поиск или фильтр либо проверь выбранную папку с музыкой."
            )
            self.empty.show()
            self.scroll.hide()
        QTimer.singleShot(0, lambda: self.track_list.load_visible_covers(0, self.scroll.viewport().height()))

    def _genre_changed(self, _text: str) -> None:
        self.refresh()

    def _sort_changed(self, mode: str, reverse: bool) -> None:
        self.sort_mode = mode
        self.reverse = reverse
        self.refresh()

    def set_playing(self, path: Optional[str]) -> None:
        self.track_list.set_playing_path(path)

    def _on_scroll(self, value: int) -> None:
        bar = self.scroll.verticalScrollBar()
        self.track_list.maybe_load_more(value, bar.maximum())
        self.track_list.load_visible_covers(value, self.scroll.viewport().height())


# ============================================================================
# ИСТОРИЯ И СТАТИСТИКА ПРОСЛУШИВАНИЯ
# ============================================================================


class ListeningHistoryPage(QWidget):
    """Aggregated listening history: artists first, then their unique tracks."""

    track_activated = pyqtSignal(str)
    artist_clicked = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_artist: Optional[str] = None
        self._row_artists: list[str] = []
        self._row_track_paths: list[str] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 10, 28, 24)
        root.setSpacing(18)

        heading = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        self.page_title = QLabel("История прослушивания")
        self.page_title.setObjectName("PageTitle")
        title_box.addWidget(self.page_title)
        self.subtitle = QLabel("Исполнители отсортированы по последнему прослушиванию")
        self.subtitle.setObjectName("MutedText")
        title_box.addWidget(self.subtitle)
        heading.addLayout(title_box)
        heading.addStretch()

        self.back_button = QPushButton("← Все исполнители")
        self.back_button.setObjectName("GhostButton")
        self.back_button.setVisible(False)
        self.back_button.clicked.connect(self._back_to_artists)
        heading.addWidget(self.back_button)

        refresh_button = QPushButton("↻  Обновить")
        refresh_button.setObjectName("GhostButton")
        refresh_button.clicked.connect(self.refresh)
        heading.addWidget(refresh_button)
        root.addLayout(heading)

        metrics = QHBoxLayout()
        metrics.setSpacing(12)
        self.total_time = self._metric_card("ВСЕГО ПРОСЛУШАНО", "—")
        self.total_sessions = self._metric_card("СЕССИЙ", "0")
        self.unique_tracks = self._metric_card("РАЗНЫХ ТРЕКОВ", "0")
        metrics.addWidget(self.total_time[0], 1)
        metrics.addWidget(self.total_sessions[0], 1)
        metrics.addWidget(self.unique_tracks[0], 1)
        root.addLayout(metrics)

        self.table = QTableWidget(0, 4)
        self.table.setObjectName("HistoryTable")
        self.table.setHorizontalHeaderLabels(
            ["Исполнитель", "Композиции / сессии", "Всего прослушано", "Последнее прослушивание"]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(54)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setAlternatingRowColors(False)
        self.table.cellDoubleClicked.connect(self._activate_row)
        self.table.cellClicked.connect(self._artist_cell_clicked)
        root.addWidget(self.table, 1)

        self.empty = QLabel("История появится после начала прослушивания")
        self.empty.setObjectName("EmptyState")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setVisible(False)
        root.addWidget(self.empty)

    @staticmethod
    def _metric_card(caption: str, value: str):
        card = QFrame()
        card.setObjectName("HistoryMetricCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 18, 22, 20)
        layout.setSpacing(9)
        label = QLabel(caption)
        label.setObjectName("HistoryMetricCaption")
        metric = QLabel(value)
        metric.setObjectName("HistoryMetricValue")
        layout.addWidget(label)
        layout.addWidget(metric)
        return card, metric

    def _artist_cell_clicked(self, row: int, column: int) -> None:
        if column != 0:
            return
        item = self.table.item(row, 0)
        artist = item.text().strip() if item is not None else ""
        if artist:
            self.artist_clicked.emit(artist)

    def _activate_row(self, row: int, _column: int) -> None:
        if self.current_artist is None:
            if 0 <= row < len(self._row_artists) and self._row_artists[row]:
                self.current_artist = self._row_artists[row]
                self.refresh()
            return

        if 0 <= row < len(self._row_track_paths):
            path = self._row_track_paths[row]
            if path:
                self.track_activated.emit(path)

    def _back_to_artists(self) -> None:
        self.current_artist = None
        self.refresh()

    @staticmethod
    def _time_label(value) -> str:
        if value is None:
            return "—"
        try:
            return datetime.fromtimestamp(float(value)).strftime("%d.%m.%Y  %H:%M")
        except (ValueError, TypeError, OSError, OverflowError):
            return "—"

    def refresh(self, *_args) -> None:
        try:
            summary = fetch_listening_summary()
            rows = (
                fetch_artist_track_history(self.current_artist)
                if self.current_artist is not None
                else fetch_listening_view("Исполнители")
            )
        except Exception as exc:
            self.subtitle.setText(f"Не удалось прочитать статистику: {exc}")
            return

        self.total_time[1].setText(format_listening_ms(summary["listened_ms"]))
        self.total_sessions[1].setText(f'{summary["sessions"]:,}'.replace(",", " "))
        self.unique_tracks[1].setText(f'{summary["tracks"]:,}'.replace(",", " "))

        if self.current_artist is None:
            self.page_title.setText("История прослушивания")
            self.subtitle.setText(
                "Исполнители по дате последнего прослушивания · двойной щелчок открывает композиции"
            )
            self.back_button.setVisible(False)
            self.table.setHorizontalHeaderLabels(
                ["Исполнитель", "Композиции / сессии", "Всего прослушано", "Последнее прослушивание"]
            )
        else:
            self.page_title.setText(self.current_artist)
            self.subtitle.setText(
                "Композиции, которые вы слушали чаще всего · время показано суммарно"
            )
            self.back_button.setVisible(True)
            self.table.setHorizontalHeaderLabels(
                ["Композиция", "Альбом / сессии", "Всего прослушано", "Последнее прослушивание"]
            )

        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(0)
        self._row_artists = []
        self._row_track_paths = []
        for row in rows:
            index = self.table.rowCount()
            title = str(row.get("title") or "—")
            details = str(row.get("album") or "—")
            listened = format_listening_ms(row.get("listened_ms"))
            last_played = self._time_label(row.get("last_played"))

            if self.current_artist is None:
                self._row_artists.append(title)
                self._row_track_paths.append("")
            else:
                sessions = int(row.get("sessions") or 0)
                if sessions > 1:
                    details += f" · {sessions} сессий"
                self._row_artists.append("")
                self._row_track_paths.append(str(row.get("file_path") or ""))

            self.table.insertRow(index)
            values = (title, details, listened, last_played)
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 2:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                    item.setToolTip(f"Всего прослушано: {listened}")
                self.table.setItem(index, column, item)

        self.table.setUpdatesEnabled(True)
        self.empty.setVisible(not rows)
        self.table.setVisible(bool(rows))




class SeekSlider(QSlider):
    """Custom-painted rounded seek bar; no native QSlider frame or sub-page painting."""

    HANDLE_RADIUS = 9.0
    TRACK_HEIGHT = 7.0
    SIDE_PADDING = 11.0

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # Prevent platform/Fusion frame and background painting. The entire
        # visible control is drawn by paintEvent below, independently of QSS.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self.setMinimumHeight(30)

    def _track_bounds(self) -> tuple[float, float]:
        left = self.SIDE_PADDING
        right = max(left + 1.0, float(self.width()) - self.SIDE_PADDING)
        return left, right

    @staticmethod
    def _value_from_x(
        x: float,
        left: float,
        right: float,
        minimum: int,
        maximum: int,
        upside_down: bool = False,
    ) -> int:
        span = max(1, int(round(float(right) - float(left))))
        position = int(round(max(0.0, min(float(span), float(x) - float(left)))))
        return QStyle.sliderValueFromPosition(
            int(minimum), int(maximum), position, span, bool(upside_down)
        )

    def _set_from_mouse_x(self, x: float) -> None:
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        left, right = self._track_bounds()
        self.setSliderPosition(
            self._value_from_x(
                x, left, right, self.minimum(), self.maximum(), option.upsideDown
            )
        )

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)

        left, right = self._track_bounds()
        width = max(1.0, right - left)
        center_y = self.height() / 2.0
        track_top = center_y - self.TRACK_HEIGHT / 2.0
        track_rect = QRectF(left, track_top, width, self.TRACK_HEIGHT)
        track_radius = self.TRACK_HEIGHT / 2.0

        # Draw a single dark capsule as the unplayed region. No border, frame,
        # groove subcontrol or native style element is involved.
        painter.setBrush(QColor("#3b3a40"))
        painter.drawRoundedRect(track_rect, track_radius, track_radius)

        minimum = self.minimum()
        maximum = self.maximum()
        current = self.sliderPosition() if self.isSliderDown() else self.value()
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        if maximum > minimum:
            pixel_position = QStyle.sliderPositionFromValue(
                minimum,
                maximum,
                current,
                int(round(width)),
                option.upsideDown,
            )
            handle_x = left + pixel_position
        else:
            handle_x = right if option.upsideDown else left
        handle_x = max(left, min(right, float(handle_x)))

        if handle_x > left:
            fill_rect = QRectF(
                left, track_top, max(0.1, handle_x - left), self.TRACK_HEIGHT
            )
            gradient = QLinearGradient(left, center_y, right, center_y)
            gradient.setColorAt(0.0, QColor("#e4c900"))
            gradient.setColorAt(1.0, QColor("#ffe45c"))
            painter.setBrush(gradient)
            painter.drawRoundedRect(fill_rect, track_radius, track_radius)

        # Dark outer ring gives the yellow thumb clear contrast without a
        # rectangular focus frame; hover/drag simply adds a lighter inner face.
        outer_radius = self.HANDLE_RADIUS + (1.0 if self.underMouse() else 0.0)
        painter.setBrush(QColor("#19191c"))
        painter.drawEllipse(
            QRectF(
                handle_x - outer_radius,
                center_y - outer_radius,
                outer_radius * 2.0,
                outer_radius * 2.0,
            )
        )
        inner_radius = self.HANDLE_RADIUS - 1.0
        painter.setBrush(
            QColor("#ffe45c") if self.underMouse() or self.isSliderDown()
            else QColor("#ffdf00")
        )
        painter.drawEllipse(
            QRectF(
                handle_x - inner_radius,
                center_y - inner_radius,
                inner_radius * 2.0,
                inner_radius * 2.0,
            )
        )

        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#8a762b"), 1.2))
            painter.drawRoundedRect(
                QRectF(self.rect()).adjusted(1.0, 2.0, -1.0, -2.0),
                8.0,
                8.0,
            )
        painter.end()

    def sliderChange(self, change) -> None:
        super().sliderChange(change)
        self.update()

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(True)
            self._set_from_mouse_x(event.position().x())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self.isSliderDown() and event.buttons() & Qt.MouseButton.LeftButton:
            self._set_from_mouse_x(event.position().x())
            self.sliderMoved.emit(self.sliderPosition())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.isSliderDown():
            self._set_from_mouse_x(event.position().x())
            self.setSliderDown(False)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class QueueComboBox(QComboBox):
    """Dropdown lists tracks; its closed face shows a stable queue summary."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._summary_text = "Очередь"

    def set_summary_text(self, text: str) -> None:
        text = str(text or "Очередь")
        if text != self._summary_text:
            self._summary_text = text
            self.update()

    def paintEvent(self, event) -> None:
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        option.currentText = self._summary_text
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)


class TransportButton(QToolButton):
    """Draw crisp previous/next glyphs with vector geometry, independent of fonts."""

    def __init__(self, direction: str, tooltip: str, parent=None):
        super().__init__(parent)
        if direction not in {"previous", "next"}:
            raise ValueError("direction must be 'previous' or 'next'")
        self.direction = direction
        self.setFixedSize(46, 46)
        self.setObjectName("PlayerTransportButton")
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setToolTip(tooltip)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def paintEvent(self, event) -> None:
        # Let Qt paint the circular hover/pressed surface using the stylesheet.
        super().paintEvent(event)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        color = QColor(ACCENT_HOVER if self.underMouse() else "#d5d5dc")
        if self.isDown():
            color = QColor("#ffffff")
        painter.setBrush(color)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        glyph = QPainterPath()

        if self.direction == "previous":
            glyph.moveTo(cx - 7, cy)
            glyph.lineTo(cx + 3, cy - 9)
            glyph.lineTo(cx + 3, cy + 9)
            bar_x = cx + 6
        else:
            glyph.moveTo(cx + 7, cy)
            glyph.lineTo(cx - 3, cy - 9)
            glyph.lineTo(cx - 3, cy + 9)
            bar_x = cx - 9

        glyph.closeSubpath()
        painter.drawPath(glyph)
        painter.drawRoundedRect(QRectF(bar_x, cy - 9, 3, 18), 1.3, 1.3)
        painter.end()



class PlayerModeButton(QToolButton):
    """Small vector-drawn shuffle/repeat control, independent of symbol fonts."""

    def __init__(self, mode: str, parent=None):
        super().__init__(parent)
        if mode not in {"shuffle", "repeat"}:
            raise ValueError("mode must be 'shuffle' or 'repeat'")
        self.mode = mode
        self.repeat_mode = 0
        self.setFixedSize(40, 40)
        self.setObjectName("ShuffleButton" if mode == "shuffle" else "RepeatButton")
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCheckable(mode == "shuffle")
        self.setToolTip(
            "Случайный порядок" if mode == "shuffle" else "Повтор: выключен"
        )

    def set_repeat_mode(self, mode: int) -> None:
        self.repeat_mode = max(0, min(2, int(mode)))
        self.setToolTip(
            {
                0: "Повтор: выключен",
                1: "Повтор: очередь",
                2: "Повтор: один трек",
            }.get(self.repeat_mode, "Повтор")
        )
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        active = self.isChecked() if self.mode == "shuffle" else self.repeat_mode > 0
        if self.underMouse():
            icon_color = ACCENT_HOVER
        elif active:
            icon_color = ACCENT
        else:
            icon_color = "#c1c1c9"
        color = QColor(icon_color)
        pen = QPen(
            color,
            2.0,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        cx = self.width() / 2.0
        cy = self.height() / 2.0

        if self.mode == "shuffle":
            upper = QPainterPath()
            upper.moveTo(cx - 10, cy - 7)
            upper.cubicTo(cx - 3, cy - 7, cx + 2, cy + 7, cx + 9, cy + 7)
            lower = QPainterPath()
            lower.moveTo(cx - 10, cy + 7)
            lower.cubicTo(cx - 3, cy + 7, cx + 2, cy - 7, cx + 9, cy - 7)
            painter.drawPath(upper)
            painter.drawPath(lower)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            arrow_down = QPainterPath()
            arrow_down.moveTo(cx + 4, cy + 3)
            arrow_down.lineTo(cx + 10, cy + 7)
            arrow_down.lineTo(cx + 4, cy + 11)
            arrow_down.closeSubpath()
            arrow_up = QPainterPath()
            arrow_up.moveTo(cx + 4, cy - 11)
            arrow_up.lineTo(cx + 10, cy - 7)
            arrow_up.lineTo(cx + 4, cy - 3)
            arrow_up.closeSubpath()
            painter.drawPath(arrow_down)
            painter.drawPath(arrow_up)
        else:
            top = QPainterPath()
            top.moveTo(cx - 8, cy - 2)
            top.lineTo(cx - 8, cy - 7)
            top.lineTo(cx + 6, cy - 7)
            top.lineTo(cx + 9, cy - 4)
            bottom = QPainterPath()
            bottom.moveTo(cx + 8, cy + 2)
            bottom.lineTo(cx + 8, cy + 7)
            bottom.lineTo(cx - 6, cy + 7)
            bottom.lineTo(cx - 9, cy + 4)
            painter.drawPath(top)
            painter.drawPath(bottom)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            top_arrow = QPainterPath()
            top_arrow.moveTo(cx + 5, cy - 8)
            top_arrow.lineTo(cx + 10, cy - 4)
            top_arrow.lineTo(cx + 5, cy)
            top_arrow.closeSubpath()
            bottom_arrow = QPainterPath()
            bottom_arrow.moveTo(cx - 5, cy)
            bottom_arrow.lineTo(cx - 10, cy + 4)
            bottom_arrow.lineTo(cx - 5, cy + 8)
            bottom_arrow.closeSubpath()
            painter.drawPath(top_arrow)
            painter.drawPath(bottom_arrow)

            if self.repeat_mode == 2:
                font = QFont("Segoe UI", 8)
                font.setWeight(QFont.Weight.Bold)
                painter.setFont(font)
                painter.drawText(
                    QRectF(cx + 1, cy + 1, 12, 12),
                    int(Qt.AlignmentFlag.AlignCenter),
                    "1",
                )

        painter.end()


class PlayerPlayButton(QToolButton):
    """Circular play/pause button with a crisp, font-independent glyph."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._playing = False
        self.setFixedSize(54, 54)
        self.setObjectName("PlayerPlayButton")
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip("Воспроизведение / пауза")

    def set_playing(self, playing: bool) -> None:
        self._playing = bool(playing)
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#17150c"))
        cx = self.width() / 2.0
        cy = self.height() / 2.0

        if self._playing:
            painter.drawRoundedRect(QRectF(cx - 7, cy - 9, 5, 18), 1.5, 1.5)
            painter.drawRoundedRect(QRectF(cx + 2, cy - 9, 5, 18), 1.5, 1.5)
        else:
            triangle = QPainterPath()
            triangle.moveTo(cx - 5, cy - 10)
            triangle.lineTo(cx + 10, cy)
            triangle.lineTo(cx - 5, cy + 10)
            triangle.closeSubpath()
            painter.drawPath(triangle)
        painter.end()


class PlayerFavoriteButton(QToolButton):
    """Compact heart toggle for the currently playing library track."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(38, 40)
        self.setObjectName("PlayerFavoriteButton")
        self.setCheckable(True)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip("Добавить в избранное")

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        color = QColor(
            ACCENT if self.isChecked()
            else "#e1c94b" if self.underMouse()
            else "#a5a5ae"
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        heart = QPainterPath()
        heart.moveTo(cx, cy + 10)
        heart.cubicTo(cx - 3, cy + 7, cx - 11, cy + 1, cx - 11, cy - 5)
        heart.cubicTo(cx - 11, cy - 12, cx - 3, cy - 13, cx, cy - 7)
        heart.cubicTo(cx + 3, cy - 13, cx + 11, cy - 12, cx + 11, cy - 5)
        heart.cubicTo(cx + 11, cy + 1, cx + 3, cy + 7, cx, cy + 10)
        heart.closeSubpath()
        painter.drawPath(heart)
        painter.end()


class PlayerBarTrackArea(QFrame):
    clicked = pyqtSignal()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class PlayerBar(QFrame):
    open_now_playing = pyqtSignal()
    artist_clicked = pyqtSignal(str)
    album_clicked = pyqtSignal(int, str)
    play_pause = pyqtSignal()
    previous = pyqtSignal()
    next = pyqtSignal()
    shuffle = pyqtSignal(bool)
    repeat = pyqtSignal()
    volume = pyqtSignal(int)
    seek = pyqtSignal(int)
    queue_clicked = pyqtSignal(int)
    favorite_changed = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PlayerBar")
        self.setFixedHeight(BOTTOM_PLAYER_HEIGHT)
        self._seeking = False
        self._queue_block = False
        self.current_track: dict = {}

        root = QHBoxLayout(self)
        root.setContentsMargins(18, 8, 18, 8)
        root.setSpacing(16)

        left = QHBoxLayout()
        left.setSpacing(12)
        self.cover = AsyncCover(68, 14)
        left.addWidget(self.cover)

        info = QVBoxLayout()
        info.setContentsMargins(0, 3, 0, 3)
        info.setSpacing(2)
        self.title = ElidedLabel("Ничего не играет", TEXT)
        f = QFont("Segoe UI", 10)
        f.setWeight(QFont.Weight.DemiBold)
        self.title.setFont(f)
        info.addWidget(self.title)
        self.artist = ClickableElidedLabel("—", MUTED)
        self.artist.setFont(QFont("Segoe UI", 9))
        self.artist.clicked.connect(lambda: self.artist_clicked.emit(self.artist.full_text()))
        info.addWidget(self.artist)
        self.album = ClickableElidedLabel("—", DIM)
        self.album.setFont(QFont("Segoe UI", 8))
        self.album.clicked.connect(lambda: self.album_clicked.emit(int(self.current_track.get("album_id") or 0), self.album.full_text()))
        info.addWidget(self.album)
        left.addLayout(info)
        left_widget = PlayerBarTrackArea()
        left_widget.setLayout(left)
        left_widget.setMinimumWidth(270)
        left_widget.setMaximumWidth(360)
        left_widget.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        left_widget.setToolTip("Открыть экран текущего трека")
        left_widget.clicked.connect(self.open_now_playing.emit)
        for clickable_child in (self.cover, self.title):
            clickable_child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        root.addWidget(left_widget)

        center = QVBoxLayout()
        center.setSpacing(4)

        controls = QHBoxLayout()
        controls.setSpacing(7)
        controls.addStretch()

        self.shuffle_btn = PlayerModeButton("shuffle")
        self.shuffle_btn.toggled.connect(self.shuffle.emit)
        controls.addWidget(self.shuffle_btn)

        self.previous_btn = TransportButton("previous", "Предыдущий трек")
        self.previous_btn.clicked.connect(self.previous.emit)
        controls.addWidget(self.previous_btn)

        self.play_btn = PlayerPlayButton()
        self.play_btn.clicked.connect(self.play_pause.emit)
        controls.addWidget(self.play_btn)

        self.next_btn = TransportButton("next", "Следующий трек")
        self.next_btn.clicked.connect(self.next.emit)
        controls.addWidget(self.next_btn)

        self.repeat_btn = PlayerModeButton("repeat")
        self.repeat_btn.clicked.connect(self.repeat.emit)
        controls.addWidget(self.repeat_btn)

        self.favorite_btn = PlayerFavoriteButton()
        self.favorite_btn.toggled.connect(self.favorite_changed.emit)
        self.favorite_btn.setEnabled(False)
        controls.addWidget(self.favorite_btn)
        controls.addStretch()
        center.addLayout(controls)

        progress_row = QHBoxLayout()
        progress_row.setSpacing(8)
        self.time = QLabel("00:00")
        self.time.setObjectName("TinyText")
        self.time.setFixedWidth(50)
        self.time.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        progress_row.addWidget(self.time)

        self.progress = SeekSlider()
        self.progress.setObjectName("ProgressSlider")
        self.progress.setRange(0, 1000)
        self.progress.sliderPressed.connect(lambda: setattr(self, "_seeking", True))
        self.progress.sliderReleased.connect(self._seek_released)
        progress_row.addWidget(self.progress, 1)

        self.duration = QLabel("00:00")
        self.duration.setObjectName("TinyText")
        self.duration.setFixedWidth(50)
        progress_row.addWidget(self.duration)
        center.addLayout(progress_row)
        root.addLayout(center, 1)

        right = QHBoxLayout()
        right.setSpacing(10)
        self.volume_label = QLabel("🔊")
        self.volume_label.setObjectName("VolumeIcon")
        right.addWidget(self.volume_label)
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setObjectName("VolumeSlider")
        self.volume_slider.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(70)
        self.volume_slider.setFixedWidth(112)
        self.volume_slider.valueChanged.connect(self._volume_changed)
        right.addWidget(self.volume_slider)

        self.queue = QueueComboBox()
        self.queue.setObjectName("QueueCombo")
        self.queue.setMinimumWidth(168)
        self.queue.setFixedHeight(40)
        self.queue.setToolTip("Открыть очередь воспроизведения")
        self.queue.currentIndexChanged.connect(self._queue_changed)
        right.addWidget(self.queue)
        root.addLayout(right)

    def _volume_changed(self, value: int) -> None:
        self.volume.emit(value)

    def _seek_released(self) -> None:
        self._seeking = False
        self.seek.emit(self.progress.value())

    def _queue_changed(self, index: int) -> None:
        if not self._queue_block and index >= 0:
            self.queue_clicked.emit(index)

    def set_track(self, track: Optional[dict]) -> None:
        if not track:
            self.current_track = {}
            self.title.setText("Ничего не играет")
            self.artist.setText("—")
            self.album.setText("—")
            self.cover.reset()
            self.favorite_btn.blockSignals(True)
            self.favorite_btn.setChecked(False)
            self.favorite_btn.setEnabled(False)
            self.favorite_btn.setToolTip("Добавить в избранное")
            self.favorite_btn.blockSignals(False)
            return
        self.current_track = dict(track)
        self.title.setText(safe_text(track.get("track_name"), "Неизвестный трек"))
        self.artist.setText(safe_text(track.get("track_artist") or track.get("artist"), "Неизвестный исполнитель"))
        self.album.setText(safe_text(track.get("album"), "—"))
        self.favorite_btn.blockSignals(True)
        is_favorite = bool(track.get("favorite"))
        self.favorite_btn.setChecked(is_favorite)
        self.favorite_btn.setEnabled(bool(track.get("id")))
        self.favorite_btn.setToolTip(
            "Убрать из избранного" if is_favorite else "Добавить в избранное"
        )
        self.favorite_btn.blockSignals(False)
        cover = track.get("cover_path") or ""
        fallback = cover if is_valid_cover_file(cover) else ""
        audio_path = str(track.get("file_path") or "")
        if audio_path and Path(audio_path).is_file():
            self.cover.load_track(audio_path, fallback)
        else:
            self.cover.load(fallback)

    def set_playing(self, playing: bool) -> None:
        self.play_btn.set_playing(playing)

    def set_shuffle(self, enabled: bool) -> None:
        self.shuffle_btn.blockSignals(True)
        self.shuffle_btn.setChecked(enabled)
        self.shuffle_btn.blockSignals(False)
        self.shuffle_btn.update()

    def set_repeat(self, mode: int) -> None:
        self.repeat_btn.set_repeat_mode(mode)
        self.repeat_btn.setProperty("repeatActive", mode != 0)
        self.repeat_btn.setProperty("repeatOne", mode == 2)
        self.repeat_btn.style().unpolish(self.repeat_btn)
        self.repeat_btn.style().polish(self.repeat_btn)

    def set_progress(self, current_ms: int, total_ms: int) -> None:
        total_ms = max(0, int(total_ms or 0))
        current_ms = max(0, int(current_ms or 0))
        if not self._seeking:
            value = int(current_ms * 1000 / total_ms) if total_ms > 0 else 0
            self.progress.blockSignals(True)
            self.progress.setValue(max(0, min(1000, value)))
            self.progress.blockSignals(False)
        self.time.setText(format_ms(current_ms))
        self.duration.setText(format_ms(total_ms))

    def set_queue(self, queue: list[dict], current_index: int) -> None:
        self._queue_block = True
        self.queue.clear()
        for index, track in enumerate(queue):
            prefix = "▶  " if index == current_index else ""
            text = f"{prefix}{safe_text(track.get('track_name'), 'Трек')}  —  {safe_text(track.get('artist'), 'Исполнитель')}"
            self.queue.addItem(text)
        if 0 <= current_index < self.queue.count():
            self.queue.setCurrentIndex(current_index)
        self.queue.set_summary_text(f"Очередь · {len(queue)}" if queue else "Очередь")
        self._queue_block = False


class FavoritesPage(QWidget):
    track_clicked = pyqtSignal(int)
    play_all = pyqtSignal()
    shuffle_all = pyqtSignal()

    def __init__(self, music_folder: Path, parent=None):
        super().__init__(parent)
        self.music_folder = music_folder
        self.results: list[dict] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 12, 28, 24)
        root.setSpacing(14)
        heading = QHBoxLayout()
        titles = QVBoxLayout()
        self.title = QLabel("Любимые треки")
        self.title.setObjectName("PageTitle")
        titles.addWidget(self.title)
        self.count = QLabel("0 треков")
        self.count.setObjectName("MutedText")
        titles.addWidget(self.count)
        heading.addLayout(titles)
        heading.addStretch()
        shuffle = PlayerModeButton("shuffle")
        shuffle.setCheckable(False)
        shuffle.setToolTip("Перемешать любимые треки")
        shuffle.clicked.connect(self.shuffle_all.emit)
        heading.addWidget(shuffle)
        play = QPushButton("▶  Слушать всё")
        play.setObjectName("AccentButton")
        play.clicked.connect(self.play_all.emit)
        heading.addWidget(play)
        root.addLayout(heading)
        self.empty = QLabel("Здесь появятся треки, которым ты поставишь лайк")
        self.empty.setObjectName("EmptyState")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.empty)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("ScrollArea")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.track_list = TrackList(self.music_folder)
        self.track_list.track_clicked.connect(self.track_clicked.emit)
        self.scroll.setWidget(self.track_list)
        root.addWidget(self.scroll, 1)
        self.scroll.verticalScrollBar().valueChanged.connect(self._on_scroll)

    def refresh(self) -> None:
        try:
            self.results = fetch_favorite_tracks(self.music_folder)
        except Exception as exc:
            self.results = []
            self.count.setToolTip(str(exc))
        self.count.setText(f"{len(self.results)} треков")
        self.empty.setVisible(not self.results)
        self.scroll.setVisible(bool(self.results))
        self.track_list.set_tracks(self.results)
        QTimer.singleShot(0, lambda: self.track_list.load_visible_covers(0, self.scroll.viewport().height()))

    def set_playing(self, path: str) -> None:
        self.track_list.set_playing_path(path)

    def _on_scroll(self, value: int) -> None:
        bar = self.scroll.verticalScrollBar()
        self.track_list.maybe_load_more(value, bar.maximum())
        self.track_list.load_visible_covers(value, self.scroll.viewport().height())


class NowPlayingPage(QWidget):
    back_requested = pyqtSignal()
    artist_clicked = pyqtSignal(str)
    play_pause = pyqtSignal()
    previous = pyqtSignal()
    next = pyqtSignal()
    favorite_changed = pyqtSignal(bool)
    seek = pyqtSignal(int)
    open_album = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._seeking = False
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 16, 28, 20)
        root.setSpacing(16)
        top = QHBoxLayout()
        back = QPushButton("←  Назад")
        back.setObjectName("GhostButton")
        back.clicked.connect(self.back_requested.emit)
        top.addWidget(back)
        top.addStretch()
        root.addLayout(top)
        content = QHBoxLayout()
        content.setSpacing(32)
        self.cover = AsyncCover(340, 24)
        self.cover.setFixedSize(340, 340)
        content.addWidget(self.cover, alignment=Qt.AlignmentFlag.AlignVCenter)
        details = QVBoxLayout()
        details.setSpacing(12)
        caption = QLabel("СЕЙЧАС ИГРАЕТ")
        caption.setObjectName("AccentCaption")
        details.addWidget(caption)
        self.title = QLabel("Ничего не играет")
        self.title.setObjectName("PageTitleLarge")
        self.title.setWordWrap(True)
        details.addWidget(self.title)
        self.artist = ClickableElidedLabel("—", "#f0f0f3")
        self.artist.setObjectName("HeroArtist")
        self.artist.clicked.connect(lambda: self.artist_clicked.emit(self.artist.full_text()))
        details.addWidget(self.artist)
        self.album = ClickableElidedLabel("Альбом: —", "#b1b1b5")
        self.album.setObjectName("HeroMeta")
        self.album.clicked.connect(self.open_album.emit)
        details.addWidget(self.album)
        self.meta = QLabel("—")
        self.meta.setObjectName("HeroMetaSecondary")
        details.addWidget(self.meta)
        details.addSpacing(18)
        progress = QHBoxLayout()
        self.elapsed = QLabel("00:00")
        self.elapsed.setObjectName("TinyText")
        self.elapsed.setFixedWidth(52)
        progress.addWidget(self.elapsed)
        self.slider = SeekSlider()
        self.slider.setObjectName("ProgressSlider")
        self.slider.setRange(0, 1000)
        self.slider.sliderPressed.connect(lambda: setattr(self, "_seeking", True))
        self.slider.sliderReleased.connect(self._seek_released)
        progress.addWidget(self.slider, 1)
        self.total = QLabel("00:00")
        self.total.setObjectName("TinyText")
        self.total.setFixedWidth(52)
        progress.addWidget(self.total)
        details.addLayout(progress)
        controls = QHBoxLayout()
        controls.setSpacing(10)
        prev = TransportButton("previous", "Предыдущий трек")
        prev.clicked.connect(self.previous.emit)
        controls.addWidget(prev)
        self.play_button = PlayerPlayButton()
        self.play_button.setFixedSize(60, 60)
        self.play_button.clicked.connect(self.play_pause.emit)
        controls.addWidget(self.play_button)
        nxt = TransportButton("next", "Следующий трек")
        nxt.clicked.connect(self.next.emit)
        controls.addWidget(nxt)
        self.favorite = PlayerFavoriteButton()
        self.favorite.toggled.connect(self.favorite_changed.emit)
        controls.addWidget(self.favorite)
        album_btn = QPushButton("Открыть альбом")
        album_btn.setObjectName("GhostButton")
        album_btn.clicked.connect(self.open_album.emit)
        controls.addWidget(album_btn)
        controls.addStretch()
        details.addLayout(controls)
        details.addStretch()
        content.addLayout(details, 1)
        root.addLayout(content, 1)

    def _seek_released(self) -> None:
        self._seeking = False
        self.seek.emit(self.slider.value())

    def set_track(self, track: Optional[dict], position: int = 0, elapsed: str = "00:00",
                  total: str = "00:00", playing: bool = False) -> None:
        if not track:
            self.title.setText("Ничего не играет")
            self.artist.setText("—")
            self.album.setText("Альбом: —")
            self.meta.setText("—")
            self.cover.reset()
            self.set_favorite(False, enabled=False)
            self.set_progress(0, 0, False)
            return
        self.title.setText(safe_text(track.get("track_name"), "Неизвестный трек"))
        self.artist.setText(safe_text(track.get("track_artist") or track.get("artist"), "Неизвестный исполнитель"))
        self.album.setText(f"Альбом: {safe_text(track.get('album'), '—')}")
        self.meta.setText(f"{safe_text(track.get('genre'), 'Разное')} · {track.get('year') or '—'} · {format_ms(track.get('duration_ms'))}")
        cover_path = track.get("cover_path") or ""
        self.cover.load_track(str(track.get("file_path") or ""), cover_path if is_valid_cover_file(cover_path) else "")
        self.set_favorite(bool(track.get("favorite")), enabled=bool(track.get("id")))
        self.set_playing(playing)
        self.elapsed.setText(elapsed)
        self.total.setText(total)
        self.slider.setValue(max(0, min(1000, int(position))))

    def set_favorite(self, value: bool, enabled: bool = True) -> None:
        self.favorite.blockSignals(True)
        self.favorite.setChecked(bool(value))
        self.favorite.setEnabled(enabled)
        self.favorite.setToolTip("Убрать из избранного" if value else "Добавить в избранное")
        self.favorite.blockSignals(False)

    def set_playing(self, playing: bool) -> None:
        self.play_button.set_playing(playing)

    def set_progress(self, current: int, total: int, playing: bool) -> None:
        if not self._seeking:
            value = int(current * 1000 / total) if total > 0 else 0
            self.slider.blockSignals(True)
            self.slider.setValue(max(0, min(1000, value)))
            self.slider.blockSignals(False)
        self.elapsed.setText(format_ms(current))
        self.total.setText(format_ms(total))
        self.set_playing(playing)


# ============================================================================
# ГЛАВНОЕ ОКНО
# ============================================================================


class WaveBackground(QWidget):
    """One organic golden surface with fluid contour and soft moving light."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self._ambient_phase = 0.0
        self._ambient_timer = QTimer(self)
        self._ambient_timer.setInterval(50)
        self._ambient_timer.timeout.connect(self._advance_ambient)

    def set_ambient_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled and not self._ambient_timer.isActive():
            self._ambient_timer.start()
        elif not enabled and self._ambient_timer.isActive():
            self._ambient_timer.stop()

    def _advance_ambient(self) -> None:
        # A full cycle is slow and seamless (~52 seconds), independent of
        # timer jitter. Keep repaint cadence modest for low CPU usage.
        self._ambient_phase = (self._ambient_phase + 0.006) % (2.0 * math.pi)
        self.update()

    @staticmethod
    def _contour_y(x_ratio: float, phase: float, height: float) -> float:
        # Two low-frequency travelling components create natural, non-uniform
        # movement without looking like a repeated sine-wave wallpaper.
        flow = x_ratio * 2.0 * math.pi
        wave = (
            0.62 * math.sin(flow * 0.88 - phase)
            + 0.27 * math.sin(flow * 0.52 + phase * 0.72 + 1.1)
            + 0.11 * math.sin(flow * 0.31 - phase * 1.18 + 2.0)
        )
        return height * (0.66 + 0.105 * wave)

    @staticmethod
    def _make_contour(width: float, height: float, phase: float) -> QPainterPath:
        # Catmull-Rom interpolation converted to cubic Bezier segments for a
        # smooth silhouette; only one path is filled, not stacked wave bands.
        count = 8
        points = [
            (width * i / count, WaveBackground._contour_y(i / count, phase, height))
            for i in range(count + 1)
        ]
        path = QPainterPath()
        path.moveTo(points[0][0], points[0][1])
        for i in range(count):
            p0 = points[max(0, i - 1)]
            p1 = points[i]
            p2 = points[i + 1]
            p3 = points[min(count, i + 2)]
            dx = (p2[0] - p0[0]) / 6.0
            dy = (p2[1] - p0[1]) / 6.0
            ex = (p3[0] - p1[0]) / 6.0
            ey = (p3[1] - p1[1]) / 6.0
            path.cubicTo(p1[0] + dx, p1[1] + dy,
                         p2[0] - ex, p2[1] - ey,
                         p2[0], p2[1])
        path.lineTo(width, height)
        path.lineTo(0, height)
        path.closeSubpath()
        return path

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        width = max(1, self.width())
        height = max(1, self.height())

        base = QLinearGradient(0, 0, width, height)
        base.setColorAt(0.0, QColor("#1b1b20"))
        base.setColorAt(0.48, QColor("#17171c"))
        base.setColorAt(1.0, QColor("#19191d"))
        painter.fillRect(self.rect(), base)

        active = self._ambient_timer.isActive()
        phase = self._ambient_phase if active else 0.0
        contour = self._make_contour(width, height, phase)
        painter.save()
        painter.setClipPath(contour)

        # Gentle vertical amber depth, with a wide travelling highlight.
        gold = QLinearGradient(0, height * 0.42, 0, height)
        gold.setColorAt(0.0, QColor(255, 220, 0, 2))
        gold.setColorAt(0.24, QColor(225, 185, 0, 18))
        gold.setColorAt(0.58, QColor(196, 151, 0, 35))
        gold.setColorAt(1.0, QColor(155, 119, 0, 45))
        painter.fillRect(self.rect(), gold)

        if active:
            travel = (phase / (2.0 * math.pi)) * width
            shimmer = QLinearGradient(-width * 0.85 + travel, height * 0.32,
                                     width * 0.85 + travel, height * 0.94)
            shimmer.setColorAt(0.0, QColor(255, 221, 0, 0))
            shimmer.setColorAt(0.38, QColor(255, 226, 36, 8))
            shimmer.setColorAt(0.50, QColor(255, 238, 92, 24))
            shimmer.setColorAt(0.62, QColor(255, 224, 18, 9))
            shimmer.setColorAt(1.0, QColor(255, 220, 0, 0))
            painter.fillRect(self.rect(), shimmer)

        painter.restore()
        painter.end()


class VLCInitSignals(QObject):
    finished = pyqtSignal(object, object)


class VLCInitTask(QRunnable):
    """Create the native VLC instance off the UI thread to avoid first-play freezes."""

    def __init__(self):
        super().__init__()
        self.signals = VLCInitSignals()
        self.setAutoDelete(False)

    def run(self) -> None:
        instance = None
        error = None
        try:
            if vlc is None:
                raise RuntimeError(str(VLC_IMPORT_ERROR or "python-vlc unavailable"))
            instance = vlc.Instance("--no-video", "--quiet")
            if instance is None:
                raise RuntimeError("libVLC could not create an instance")
        except Exception as exc:
            error = exc
        self.signals.finished.emit(instance, error)


class AnimatedStackedWidget(QStackedWidget):
    """QStackedWidget with a short, low-key fade-in when the visible page changes."""

    FADE_DURATION_MS = 150
    START_OPACITY = 0.90

    def __init__(self, parent=None):
        super().__init__(parent)
        self._transition_widget = None
        self._transition_effect = None
        self._transition_animation = None

    def setCurrentWidget(self, widget: QWidget) -> None:
        if widget is self.currentWidget():
            return

        self._clear_transition()
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(self.START_OPACITY)
        widget.setGraphicsEffect(effect)
        super().setCurrentWidget(widget)

        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(self.FADE_DURATION_MS)
        animation.setStartValue(self.START_OPACITY)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(self._finish_transition)

        self._transition_widget = widget
        self._transition_effect = effect
        self._transition_animation = animation
        animation.start()

    def _clear_transition(self) -> None:
        animation = self._transition_animation
        widget = self._transition_widget
        effect = self._transition_effect
        self._transition_animation = None
        self._transition_widget = None
        self._transition_effect = None

        if animation is not None:
            animation.stop()
            animation.deleteLater()

        if widget is not None:
            try:
                if widget.graphicsEffect() is effect:
                    widget.setGraphicsEffect(None)
            except RuntimeError:
                pass

    def _finish_transition(self) -> None:
        self._clear_transition()


class YearlyRecapPage(QWidget):
    """Swipe-like annual recap slides backed by real listening-history totals."""

    year_selected = pyqtSignal(int)
    playback_requested = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # The yearly recap is transparent over MainWindow.content_background.
        # It deliberately does not own another wave widget/timer: the same
        # WaveBackground instance and phase stay alive behind every stacked page.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self._data: dict = {}
        self._slides: list[dict] = []
        self._slide_index = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 12, 28, 24)
        root.setSpacing(14)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(3)
        eyebrow = QLabel("LOCAL MUSIC  ·  ЛИЧНАЯ СТАТИСТИКА")
        eyebrow.setObjectName("YearRecapEyebrow")
        titles.addWidget(eyebrow)
        heading = QLabel("Итоги года")
        heading.setObjectName("PageTitle")
        titles.addWidget(heading)
        header.addLayout(titles)
        header.addStretch()

        self.year_combo = QComboBox()
        self.year_combo.setObjectName("Combo")
        self.year_combo.setMinimumWidth(112)
        self.year_combo.setToolTip("Выбрать год")
        self.year_combo.currentTextChanged.connect(self._year_changed)
        header.addWidget(self.year_combo)
        root.addLayout(header)

        self.slide_card = QFrame()
        self.slide_card.setObjectName("YearRecapCard")
        card_layout = QVBoxLayout(self.slide_card)
        card_layout.setContentsMargins(38, 30, 38, 28)
        card_layout.setSpacing(14)
        card_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.slide_kicker = QLabel("ТВОЯ МУЗЫКА")
        self.slide_kicker.setObjectName("YearRecapKicker")
        self.slide_kicker.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(self.slide_kicker)

        self.slide_title = QLabel("Собираем твои итоги…")
        self.slide_title.setObjectName("YearRecapTitle")
        self.slide_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.slide_title.setWordWrap(True)
        card_layout.addWidget(self.slide_title)

        self.slide_value = QLabel("")
        self.slide_value.setObjectName("YearRecapValue")
        self.slide_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.slide_value.setWordWrap(True)
        card_layout.addWidget(self.slide_value)

        self.slide_details = QLabel("")
        self.slide_details.setObjectName("YearRecapDetails")
        self.slide_details.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.slide_details.setWordWrap(True)
        card_layout.addWidget(self.slide_details)

        self.cover = QLabel()
        self.cover.setObjectName("YearRecapCover")
        self.cover.setFixedSize(184, 184)
        self.cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover.hide()
        card_layout.addWidget(self.cover, 0, Qt.AlignmentFlag.AlignCenter)

        self.tracks_frame = QFrame()
        self.tracks_frame.setObjectName("YearRecapTracks")
        self.tracks_layout = QVBoxLayout(self.tracks_frame)
        self.tracks_layout.setContentsMargins(0, 4, 0, 4)
        self.tracks_layout.setSpacing(8)
        self.tracks_frame.hide()
        card_layout.addWidget(self.tracks_frame)

        root.addWidget(self.slide_card, 1)

        controls = QHBoxLayout()
        self.previous_button = QPushButton("← Назад")
        self.previous_button.setObjectName("GhostButton")
        self.previous_button.clicked.connect(self.previous_slide)
        controls.addWidget(self.previous_button)

        controls.addStretch()
        self.progress_label = QLabel("— / —")
        self.progress_label.setObjectName("MutedText")
        controls.addWidget(self.progress_label)
        controls.addStretch()

        self.next_button = QPushButton("Дальше →")
        self.next_button.setObjectName("AccentButton")
        self.next_button.clicked.connect(self.next_slide)
        controls.addWidget(self.next_button)
        root.addLayout(controls)

        self.playback_note = QLabel(
            "Во время просмотра играет подборка твоих самых прослушиваемых треков."
        )
        self.playback_note.setObjectName("DimText")
        self.playback_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.playback_note)

        self._slide_effect = QGraphicsOpacityEffect(self.slide_card)
        self.slide_card.setGraphicsEffect(self._slide_effect)
        self._slide_animation = QPropertyAnimation(self._slide_effect, b"opacity", self)
        self._slide_animation.setDuration(150)
        self._slide_animation.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.setStyleSheet(
            """
            #YearRecapCard {
                /* Semi-transparent dark glass lets the shared live wave show
                   through without competing with the slide text and artwork. */
                background: rgba(17, 15, 10, 104);
                border: 1px solid rgba(112, 91, 34, 178);
                border-radius: 24px;
            }
            #YearRecapEyebrow, #YearRecapKicker {
                color: #e4c64c;
                font-size: 11px;
                font-weight: 800;
                letter-spacing: 2px;
            }
            #YearRecapTitle {
                color: #ffffff;
                font-size: 30px;
                font-weight: 850;
            }
            #YearRecapValue {
                color: #ffdf00;
                font-size: 46px;
                font-weight: 900;
            }
            #YearRecapDetails {
                color: #c1c0c8;
                font-size: 14px;
                font-weight: 550;
            }
            #YearRecapCover {
                background: #101014;
                border: 1px solid #554822;
                border-radius: 14px;
            }
            #YearRecapTracks {
                background: rgba(0, 0, 0, 35);
                border: 1px solid #3c382b;
                border-radius: 14px;
            }
            #YearRecapTrackLine {
                color: #e5e3eb;
                font-size: 13px;
                padding: 5px 10px;
            }
            """
        )
        self.set_loading()

    def _year_changed(self, value: str) -> None:
        try:
            year = int(value)
        except (TypeError, ValueError):
            return
        self.year_selected.emit(year)

    def selected_year(self) -> Optional[int]:
        try:
            return int(self.year_combo.currentText())
        except (TypeError, ValueError):
            return None

    def set_years(self, years: list[int], selected_year: int) -> None:
        values = sorted({int(year) for year in years}, reverse=True)
        if not values:
            values = [int(selected_year)]
        self.year_combo.blockSignals(True)
        self.year_combo.clear()
        for year in values:
            self.year_combo.addItem(str(year), year)
        index = self.year_combo.findData(int(selected_year))
        if index < 0:
            index = 0
        self.year_combo.setCurrentIndex(index)
        self.year_combo.blockSignals(False)

    def set_loading(self) -> None:
        self.slide_kicker.setText("ПОДОЖДИ НЕМНОГО")
        self.slide_title.setText("Собираем твои музыкальные итоги…")
        self.slide_value.clear()
        self.slide_details.setText("Смотрим историю прослушиваний за выбранный год.")
        self.cover.hide()
        self.tracks_frame.hide()
        self.previous_button.setEnabled(False)
        self.next_button.setEnabled(False)
        self.progress_label.setText("…")
        self.playback_note.setText("Подготовка годовой подборки…")

    def set_error(self, message: str) -> None:
        self._slides = [{
            "kicker": "НЕ УДАЛОСЬ ЗАГРУЗИТЬ ИТОГИ",
            "title": "История прослушиваний временно недоступна",
            "value": "",
            "details": str(message or "Попробуй открыть итоги ещё раз."),
        }]
        self._slide_index = 0
        self._render_slide(animate=False)
        self.playback_note.setText("Фоновая подборка не запущена.")

    @staticmethod
    def _duration_label(milliseconds: int) -> str:
        minutes = max(0, int(milliseconds or 0)) // 60_000
        hours, minutes = divmod(minutes, 60)
        if hours:
            return f"{hours} ч {minutes:02d} мин" if minutes else f"{hours} ч"
        return f"{minutes} мин" if minutes else "меньше минуты"

    @staticmethod
    def _format_number(value: int) -> str:
        return f"{int(value or 0):,}".replace(",", " ")

    def _build_slides(self, data: dict) -> list[dict]:
        year = int(data.get("year") or 0)
        if not data.get("has_data"):
            return [{
                "kicker": f"ТВОЙ {year} ГОД",
                "title": "Пока нет итогов прослушивания",
                "value": "",
                "details": "В этом году пока не сохранилось ни одной сессии прослушивания.\n"
                           "Когда музыка будет звучать через Local Music, здесь появятся твои итоги.",
            }]

        summary = data.get("summary") or {}
        total_ms = int(summary.get("listened_ms") or 0)
        total_label = self._duration_label(total_ms)
        intro_details = (
            f"{self._format_number(summary.get('tracks', 0))} треков  ·  "
            f"{self._format_number(summary.get('artists', 0))} исполнителей  ·  "
            f"{self._format_number(summary.get('sessions', 0))} включений"
        )
        slides = [
            {
                "kicker": f"LOCAL MUSIC  ·  {year}",
                "title": "Это был твой год в музыке",
                "value": total_label,
                "details": intro_details,
            },
            {
                "kicker": "СКОЛЬКО МУЗЫКИ БЫЛО В ТВОЁМ ГОДУ",
                "title": "Музыка была рядом",
                "value": total_label,
                "details": (
                    f"За год состоялось {self._format_number(summary.get('sessions', 0))} "
                    f"сессий прослушивания."
                ),
            },
        ]

        top_artist = data.get("top_artist")
        if top_artist:
            slides.append({
                "kicker": "ИСПОЛНИТЕЛЬ ГОДА",
                "title": str(top_artist.get("artist") or "Неизвестный исполнитель"),
                "value": self._duration_label(top_artist.get("listened_ms", 0)),
                "details": (
                    f"{self._format_number(top_artist.get('tracks', 0))} разных треков  ·  "
                    f"{self._format_number(top_artist.get('sessions', 0))} включений"
                ),
            })

        top_track = data.get("top_track")
        if top_track:
            slides.append({
                "kicker": "ТРЕК ГОДА",
                "title": str(top_track.get("track_name") or "Неизвестный трек"),
                "value": self._duration_label(top_track.get("listened_ms", 0)),
                "details": (
                    f"{top_track.get('artist') or 'Неизвестный исполнитель'}  ·  "
                    f"{top_track.get('album') or 'Без названия'}  ·  "
                    f"{self._format_number(top_track.get('sessions', 0))} включений"
                ),
                "cover_path": top_track.get("cover_path", ""),
            })

        top_album = data.get("top_album")
        if top_album:
            slides.append({
                "kicker": "АЛЬБОМ ГОДА",
                "title": str(top_album.get("album") or "Без названия"),
                "value": self._duration_label(top_album.get("listened_ms", 0)),
                "details": (
                    f"{top_album.get('artist') or 'Неизвестный исполнитель'}  ·  "
                    f"{self._format_number(top_album.get('tracks', 0))} разных треков"
                ),
                "cover_path": top_album.get("cover_path", ""),
            })

        top_genres = data.get("top_genres") or []
        if top_genres:
            first_genre = top_genres[0]
            slides.append({
                "kicker": "ТВОЙ ГЛАВНЫЙ ЖАНР",
                "title": str(first_genre.get("genre") or "Разное"),
                "value": self._duration_label(first_genre.get("listened_ms", 0)),
                "details": (
                    f"В этом жанре звучало {self._format_number(first_genre.get('tracks', 0))} "
                    "разных треков."
                ),
            })

        top_day = data.get("top_day")
        if top_day:
            day_label = str(top_day.get("date") or "")
            try:
                day_label = datetime.strptime(day_label, "%Y-%m-%d").strftime("%d.%m.%Y")
            except ValueError:
                pass
            slides.append({
                "kicker": "САМЫЙ МУЗЫКАЛЬНЫЙ ДЕНЬ",
                "title": day_label,
                "value": self._duration_label(top_day.get("listened_ms", 0)),
                "details": (
                    f"{self._format_number(top_day.get('sessions', 0))} сессий за один день."
                ),
            })

        top_artists = data.get("top_artists") or []
        if len(top_artists) > 1:
            slides.append({
                "kicker": "ТВОЯ ПЯТЁРКА ИСПОЛНИТЕЛЕЙ",
                "title": "Кого ты слушал чаще всего",
                "value": "",
                "details": "",
                "tracks": [
                    {
                        "title": item.get("artist", "Неизвестный исполнитель"),
                        "artist": "",
                        "listened_ms": item.get("listened_ms", 0),
                    }
                    for item in top_artists[:5]
                ],
            })

        top_tracks = data.get("top_tracks") or []
        if top_tracks:
            slides.append({
                "kicker": "ТВОЙ САУНДТРЕК ГОДА",
                "title": "Песни, которые звучали чаще всего",
                "value": "",
                "details": "Подборка играет в фоне, пока ты листаешь итоги.",
                "tracks": [
                    {
                        "title": item.get("track_name", "Неизвестный трек"),
                        "artist": item.get("artist", "Неизвестный исполнитель"),
                        "listened_ms": item.get("listened_ms", 0),
                    }
                    for item in top_tracks[:5]
                ],
            })

        slides.append({
            "kicker": f"СПАСИБО ЗА {year} ГОД",
            "title": "До новых музыкальных открытий",
            "value": total_label,
            "details": "Твои итоги останутся в истории Local Music.",
        })
        return slides

    def set_data(self, data: dict) -> None:
        self._data = dict(data or {})
        self._slides = self._build_slides(self._data)
        self._slide_index = 0
        self._render_slide(animate=False)
        self.playback_note.setText(
            "В фоне играет твоя подборка самых прослушиваемых песен."
            if self._data.get("has_data")
            else "Когда появится история прослушиваний, здесь будет музыкальная подборка."
        )
        self.playback_requested.emit(self._data)

    def _clear_tracks(self) -> None:
        while self.tracks_layout.count():
            item = self.tracks_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _render_slide(self, *, animate: bool = True) -> None:
        if not self._slides:
            return
        slide = self._slides[self._slide_index]
        self.slide_kicker.setText(str(slide.get("kicker") or ""))
        self.slide_title.setText(str(slide.get("title") or ""))
        self.slide_value.setText(str(slide.get("value") or ""))
        self.slide_value.setVisible(bool(slide.get("value")))
        self.slide_details.setText(str(slide.get("details") or ""))
        self.slide_details.setVisible(bool(slide.get("details")))

        cover_path = str(slide.get("cover_path") or "")
        pixmap = QPixmap(cover_path) if cover_path and Path(cover_path).is_file() else QPixmap()
        if not pixmap.isNull():
            self.cover.setPixmap(
                pixmap.scaled(
                    184, 184,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            self.cover.show()
        else:
            self.cover.clear()
            self.cover.hide()

        self._clear_tracks()
        tracks = slide.get("tracks") or []
        for index, item in enumerate(tracks, 1):
            title = str(item.get("title") or "Неизвестный трек")
            artist = str(item.get("artist") or "")
            duration = self._duration_label(item.get("listened_ms", 0))
            line = QLabel(
                f"{index:02d}   {title}"
                + (f"  ·  {artist}" if artist else "")
                + f"     —     {duration}"
            )
            line.setObjectName("YearRecapTrackLine")
            line.setWordWrap(True)
            self.tracks_layout.addWidget(line)
        self.tracks_frame.setVisible(bool(tracks))

        total = len(self._slides)
        self.progress_label.setText(f"{self._slide_index + 1:02d} / {total:02d}")
        self.previous_button.setEnabled(self._slide_index > 0)
        self.next_button.setEnabled(self._slide_index < total - 1)
        self.next_button.setText("Завершить →" if self._slide_index == total - 1 else "Дальше →")
        if animate:
            self._slide_animation.stop()
            self._slide_animation.setStartValue(0.78)
            self._slide_animation.setEndValue(1.0)
            self._slide_animation.start()
        else:
            self._slide_effect.setOpacity(1.0)

    def next_slide(self) -> None:
        if self._slide_index < len(self._slides) - 1:
            self._slide_index += 1
            self._render_slide()

    def previous_slide(self) -> None:
        if self._slide_index > 0:
            self._slide_index -= 1
            self._render_slide()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Right:
            self.next_slide()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Left:
            self.previous_slide()
            event.accept()
            return
        super().keyPressEvent(event)


class YearlyRecapTaskSignals(QObject):
    finished = pyqtSignal(int, int, object, object, str)


class YearlyRecapTask(QRunnable):
    def __init__(self, generation: int, requested_year: Optional[int]):
        super().__init__()
        self.generation = int(generation)
        self.requested_year = requested_year
        self.signals = YearlyRecapTaskSignals()

    def run(self) -> None:
        conn = None
        try:
            conn = db_connect()
            years = fetch_available_years(conn)
            if self.requested_year is not None and int(self.requested_year) in years:
                selected_year = int(self.requested_year)
            elif years:
                selected_year = int(years[0])
            else:
                selected_year = int(self.requested_year or datetime.now().year)
            data = fetch_yearly_recap(conn, selected_year)
            self.signals.finished.emit(
                self.generation, selected_year, years, data, ""
            )
        except Exception as exc:
            self.signals.finished.emit(
                self.generation,
                int(self.requested_year or datetime.now().year),
                [],
                {},
                str(exc),
            )
        finally:
            if conn is not None:
                conn.close()


class MainWindow(QMainWindow):
    vlc_init_completed = pyqtSignal(object, object)
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        runtime_icon = _create_runtime_icon()
        if runtime_icon and runtime_icon.is_file():
            self.setWindowIcon(QIcon(str(runtime_icon)))
        self.setMinimumSize(1200, 720)

        self.settings = load_settings()
        configured_folder = configured_music_folder(self.settings)
        self._music_folder_configured = configured_folder is not None
        # Keep a harmless Path placeholder for older UI components; never treat
        # it as a selected library unless the user actually configured a folder.
        self.music_folder = configured_folder or Path()

        # libVLC is initialized lazily at the first playback request so that
        # opening the library does not pay the native engine startup cost.
        ensure_database_schema()
        self.vlc_instance = None
        self.player = None
        self._vlc_init_task = None
        self._vlc_init_pending = False
        self._vlc_init_completed = False
        self._play_after_vlc_init = False
        self.vlc_init_completed.connect(self._on_vlc_init_completed)
        self.current_path = ""
        self._player_media_path = ""
        self.current_track: Optional[dict] = None
        self._resume_position_pending = 0
        self._last_progress_saved_ms = 0
        self.queue: list[dict] = []
        self.queue_index = -1
        self.history: list[int] = []
        self.history_pos = -1
        self.shuffle_enabled = bool(self.settings.get("shuffle", False))
        self.repeat_mode = int(self.settings.get("repeat_mode", 0) or 0)
        self.track_duration = 0
        self._listening_session_id: Optional[int] = None
        self._listening_generation = 0
        self._listening_active = False
        self._session_error_generation: Optional[int] = None
        self._session_writer = ListeningSessionWriter()
        self._session_writer.signals.started.connect(self._on_listening_session_started)
        self._session_writer.signals.error.connect(self._on_listening_session_error)
        self._listening_session_ms = 0
        self._listening_base_ms = 0
        self._listening_last_sample: Optional[float] = None
        self._listening_last_flush_ms = 0
        self.scan_running = False
        self.scan_silent = False
        self.scan_overlay = None
        self.scan_progress = None
        self.scan_detail = None
        self._scan_task = None
        self._cover_repair_task = None
        self._online_cover_repair_task = None
        self._yearly_recap_generation = 0
        self._yearly_recap_task = None

        self._settings_timer = QTimer(self)
        self._settings_timer.setSingleShot(True)
        self._settings_timer.setInterval(450)
        self._settings_timer.timeout.connect(lambda: save_settings(self.settings))

        self._build_ui()
        self._apply_stylesheet()
        self._load_saved_view_state()
        self.player_bar.volume_slider.setValue(int(self.settings.get("volume", 70)))
        self.player_bar.set_shuffle(self.shuffle_enabled)
        self.player_bar.set_repeat(self.repeat_mode)

        self.playback_timer = QTimer(self)
        self.playback_timer.setInterval(220)
        self.playback_timer.timeout.connect(self._tick)
        self.playback_timer.start()

        QTimer.singleShot(0, self._post_start)

    # ------------------------------------------------------------------ UI
    def _update_ambient_background(self, _index: int = 0) -> None:
        # The ambient wave is a permanent background animation, not a page effect.
        # Keep it active while switching between Home, Albums, History, Favorites,
        # Now Playing, Search, and every other page in the stack.
        background = getattr(self, "content_background", None)
        if background is not None:
            background.set_ambient_enabled(True)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar = Sidebar()
        self.sidebar.home_clicked.connect(self.show_home)
        self.sidebar.collection_clicked.connect(self.show_albums)
        self.sidebar.history_clicked.connect(self.show_history)
        self.sidebar.yearly_recap_clicked.connect(self.show_yearly_recap)
        self.sidebar.search_clicked.connect(self.show_search)
        self.sidebar.favorites_clicked.connect(self.show_favorites)
        self.sidebar.folder_clicked.connect(self.choose_music_folder)
        root.addWidget(self.sidebar)

        # A single animated wave canvas sits behind the entire page stack.
        # YearlyRecapPage remains transparent and reveals this exact live phase.
        content = WaveBackground()
        self.content_background = content
        content.setObjectName("Content")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        root.addWidget(content, 1)

        self.search_header = SearchHeader()
        self.search_header.submitted.connect(self.search_now)
        content_layout.addWidget(self.search_header)

        self.stack = AnimatedStackedWidget()
        self.home = HomePage()
        self.home.album_selected.connect(self.show_album)
        self.home.artist_selected.connect(self.search_now)
        self.home.album_play_requested.connect(self.play_album_from_zero)
        self.home.now.open_album_requested.connect(self._open_current_album)
        self.home.now.open_folder_requested.connect(self._open_current_folder)
        self.home.play_all.connect(self.play_all)
        self.home.shuffle_all.connect(self.shuffle_all)
        self.home.sort_changed.connect(self.home_sort_changed)
        self.home.online_cover_search_requested.connect(self.start_online_cover_repair)

        self.album_page = AlbumPage(self.music_folder)
        self.album_page.back.connect(self.show_albums)
        self.album_page.artist_clicked.connect(self.search_now)
        self.album_page.play_from.connect(self.play_album_index)
        self.album_page.track_list.artist_clicked.connect(self.search_now)
        self.album_page.track_list.album_clicked.connect(self._open_album_from_link)

        self.library = LibraryPage(self.music_folder)
        self.library.track_clicked.connect(self.play_library_index)
        self.library.track_list.favorite_changed.connect(self._track_favorite_changed)
        self.library.track_list.artist_clicked.connect(self.search_now)
        self.library.track_list.album_clicked.connect(self._open_album_from_link)
        self.library.play_all.connect(self.play_library_all)
        self.library.shuffle_all.connect(self.shuffle_library)

        self.history_page = ListeningHistoryPage()
        self.history_page.track_activated.connect(self.play_history_path)
        self.history_page.artist_clicked.connect(self.search_now)
        self.yearly_recap_page = YearlyRecapPage()
        self.yearly_recap_page.year_selected.connect(self.load_yearly_recap)
        self.yearly_recap_page.playback_requested.connect(self._start_yearly_recap_playback)
        self.favorites_page = FavoritesPage(self.music_folder)
        self.favorites_page.track_clicked.connect(self.play_favorite_index)
        self.favorites_page.track_list.favorite_changed.connect(self._track_favorite_changed)
        self.favorites_page.track_list.artist_clicked.connect(self.search_now)
        self.favorites_page.track_list.album_clicked.connect(self._open_album_from_link)
        self.favorites_page.play_all.connect(self.play_favorites_all)
        self.favorites_page.shuffle_all.connect(self.shuffle_favorites)
        self.now_playing_page = NowPlayingPage()
        self.now_playing_page.back_requested.connect(self.back_from_now_playing)
        self.now_playing_page.play_pause.connect(self.toggle_play_pause)
        self.now_playing_page.previous.connect(self.play_previous)
        self.now_playing_page.next.connect(self.play_next)
        self.now_playing_page.favorite_changed.connect(self._current_favorite_changed)
        self.now_playing_page.seek.connect(self.seek_to)
        self.now_playing_page.open_album.connect(self._open_current_album)
        self.now_playing_page.artist_clicked.connect(self.search_now)
        self.home.now.artist_clicked.connect(self.search_now)

        self.stack.addWidget(self.library)
        self.stack.addWidget(self.home)
        self.stack.addWidget(self.album_page)
        self.stack.addWidget(self.history_page)
        self.stack.addWidget(self.yearly_recap_page)
        self.stack.addWidget(self.favorites_page)
        self.stack.addWidget(self.now_playing_page)
        content_layout.addWidget(self.stack, 1)
        self.stack.currentChanged.connect(self._update_ambient_background)
        self._update_ambient_background(self.stack.currentIndex())

        self.player_bar = PlayerBar()
        self.player_bar.open_now_playing.connect(self.show_now_playing)
        self.player_bar.play_pause.connect(self.toggle_play_pause)
        self.player_bar.previous.connect(self.play_previous)
        self.player_bar.next.connect(self.play_next)
        self.player_bar.shuffle.connect(self.toggle_shuffle)
        self.player_bar.repeat.connect(self.cycle_repeat)
        self.player_bar.volume.connect(self.change_volume)
        self.player_bar.seek.connect(self.seek_to)
        self.player_bar.queue_clicked.connect(self.on_queue_clicked)
        self.player_bar.favorite_changed.connect(self._current_favorite_changed)
        self.player_bar.artist_clicked.connect(self.search_now)
        self.player_bar.album_clicked.connect(self._open_album_from_link)
        player_bar_container = QWidget()
        player_bar_container.setObjectName("PlayerBarContainer")
        player_bar_layout = QHBoxLayout(player_bar_container)
        player_bar_layout.setContentsMargins(12, 6, 12, 8)
        player_bar_layout.setSpacing(0)
        player_bar_layout.addWidget(self.player_bar)
        content_layout.addWidget(player_bar_container)

        self.statusBar().setObjectName("StatusBar")
        self.statusBar().showMessage("Готово")

        self.sidebar.set_music_path(
            self.music_folder
            if self._music_folder_configured and self.music_folder.exists() and self.music_folder.is_dir()
            else None
        )
        self.sidebar.set_active(self.sidebar.btn_home)

    def _load_saved_view_state(self) -> None:
        geometry = self.settings.get("geometry")
        try:
            if isinstance(geometry, dict):
                self.setGeometry(
                    int(geometry.get("x", 100)),
                    int(geometry.get("y", 100)),
                    int(geometry.get("w", 1280)),
                    int(geometry.get("h", 800)),
                )
        except Exception:
            pass

    def _post_start(self) -> None:
        create_desktop_shortcut_async()
        self._validate_music_folder()
        # Keep the restored track selected but paused. VLC is initialized only
        # after an explicit Play request, preventing startup from ever autoplaying.

    # ------------------------------------------------------------------ folder
    def _validate_music_folder(self) -> None:
        if (
            self._music_folder_configured
            and self.music_folder.exists()
            and self.music_folder.is_dir()
        ):
            self._load_or_scan_existing()
            return
        self.choose_music_folder(initial=True)

    def choose_music_folder(self, initial: bool = False) -> None:
        start = str(
            self.music_folder
            if self._music_folder_configured
            and self.music_folder.exists()
            and self.music_folder.is_dir()
            else Path.home()
        )
        folder = QFileDialog.getExistingDirectory(self, "Выберите папку с музыкой", start)
        if not folder:
            if initial:
                self.statusBar().showMessage("Папка с музыкой не выбрана")
            return
        self._finish_listening_session(completed=False)
        if self.player is not None:
            try:
                self.player.stop()
            except Exception:
                pass
        self.current_track = None
        self.current_path = ""
        self.track_duration = 0
        self.queue = []
        self.queue_index = -1
        self.history = []
        self.history_pos = -1
        self.player_bar.set_track(None)
        self.player_bar.set_playing(False)
        self.player_bar.set_queue([], -1)
        self._player_media_path = ""
        self.home.set_now_playing(None)
        self.album_page.track_list.set_playing_path(None)
        self.library.set_playing(None)

        self.music_folder = Path(folder).resolve()
        self._music_folder_configured = True
        self.settings["music_folder"] = str(self.music_folder)
        save_settings(self.settings)
        self.sidebar.set_music_path(self.music_folder)
        self.album_page.music_folder = self.music_folder
        self.library.music_folder = self.music_folder
        self._reset_library_views()
        self.start_scan()

    def _reset_library_views(self) -> None:
        self.home._loaded_once = False
        self.library.results = []
        self.library.track_list.set_tracks([])
        self.history_page.refresh()

    def _load_or_scan_existing(self) -> None:
        count = 0
        first_track_path = ""

        try:
            conn = db_connect()
            try:
                # The presence check must be O(1); COUNT(*) would scan the whole
                # tracks table on the UI thread and delay startup on large libraries.
                row = conn.execute("SELECT file_path FROM tracks ORDER BY id LIMIT 1").fetchone()
                if row:
                    count = 1
                    first_track_path = str(row[0] or "")
            finally:
                conn.close()
        except Exception:
            count = 0

        # If the saved database appears to belong to this music folder, show
        # the cached library immediately and refresh it in the background.
        # A database from another root must not be shown as if it were current.
        same_root_hint = bool(
            first_track_path
            and ScanTask._is_inside_root(first_track_path, self.music_folder)
        )

        if count > 0 and same_root_hint:
            self.home.load_albums("Количество треков", True)
            self.library.refresh("")
            self._select_first_track()
            self.statusBar().showMessage("Библиотека загружена; проверяем изменения…")
            self.start_scan(silent=True)
        else:
            # First run, empty database, or a changed music folder: use the
            # visible scan panel so the user understands why the library is empty.
            self.start_scan()

    def _make_cover_repair_task(self) -> CoverRepairTask:
        task = CoverRepairTask(self.music_folder)
        task.signals.finished.connect(self._cover_repair_finished)
        task.signals.error.connect(
            lambda message: self.statusBar().showMessage(f"Обложки: {message}", 5000)
        )
        return task

    def start_scan(self, silent: bool = False) -> None:
        if self.scan_running or not self.music_folder:
            return

        self.scan_running = True
        self.scan_silent = bool(silent)
        self.scan_overlay = None
        self.scan_progress = None
        self.scan_detail = None

        if not self.scan_silent:
            overlay = QFrame(self)
            overlay.setObjectName("ScanOverlay")
            overlay.setGeometry(self.rect())
            outer = QVBoxLayout(overlay)
            outer.setAlignment(Qt.AlignmentFlag.AlignCenter)

            card = QFrame()
            card.setObjectName("ScanCard")
            card.setFixedWidth(590)
            layout = QVBoxLayout(card)
            layout.setContentsMargins(34, 30, 34, 30)
            layout.setSpacing(13)

            title = QLabel("Индексируем музыкальную библиотеку")
            title.setObjectName("ScanTitle")
            layout.addWidget(title)
            folder_label = QLabel(str(self.music_folder))
            folder_label.setObjectName("MutedText")
            folder_label.setWordWrap(True)
            layout.addWidget(folder_label)

            self.scan_progress = QProgressBar()
            self.scan_progress.setRange(0, 100)
            self.scan_progress.setValue(0)
            layout.addWidget(self.scan_progress)
            self.scan_detail = QLabel("Подготовка…")
            self.scan_detail.setObjectName("DimText")
            layout.addWidget(self.scan_detail)

            outer.addWidget(card)
            overlay.show()
            self.scan_overlay = overlay
            self.statusBar().showMessage("Сканирование библиотеки…")
        else:
            self.statusBar().showMessage("Проверяем изменения в медиатеке в фоне…")

        task = ScanTask(self.music_folder)
        self._scan_task = task
        task.signals.progress.connect(self._scan_progress)
        task.signals.finished.connect(self._scan_finished)
        task.signals.error.connect(self._scan_error)
        QThreadPool.globalInstance().start(task)

    def _scan_progress(self, current: int, total: int, title: str) -> None:
        if self.scan_silent:
            self.statusBar().showMessage(
                f"Проверяем медиатеку: {current:,} / {total:,} • {title}".replace(",", " ")
            )
        elif self.scan_progress is not None and self.scan_detail is not None:
            self.scan_progress.setValue(int(current * 100 / total) if total else 0)
            self.scan_detail.setText(f"{current:,} / {total:,}   •   {title}".replace(",", " "))

    def _dispose_scan_overlay(self) -> None:
        overlay = self.scan_overlay
        self.scan_overlay = None
        self.scan_progress = None
        self.scan_detail = None
        if overlay is not None:
            overlay.hide()
            overlay.deleteLater()

    def _scan_finished(self, success: int, failed: int) -> None:
        was_silent = self.scan_silent
        self.scan_running = False
        self.scan_silent = False
        self._dispose_scan_overlay()
        self._scan_task = None

        current_page = self.stack.currentWidget()
        if current_page is self.home:
            mode, reverse = self.home.sort.current()
            self.home.load_albums(mode, reverse)
        else:
            # Avoid constructing a potentially huge album grid while it is hidden.
            self.home._loaded_once = False

        query = self.search_header.edit.text().strip() if self.sidebar.btn_search.isChecked() else ""
        self.library.refresh(query)
        self.library.set_playing(self.current_path)
        self.favorites_page.refresh()
        self.favorites_page.set_playing(self.current_path)
        if current_page is self.album_page and self.album_page.album_id is not None:
            self.album_page.load(self.album_page.album_id)
            self.album_page.track_list.set_playing_path(self.current_path)
        if current_page is self.history_page:
            self.history_page.refresh()
        if not self.current_track or not self.current_path or not Path(self.current_path).is_file():
            self._select_first_track()

        self._cover_repair_task = self._make_cover_repair_task()
        QThreadPool.globalInstance().start(self._cover_repair_task, -2)

        summary = f"Библиотека готова: {success:,} треков".replace(",", " ")
        if failed:
            summary += f" • пропущено: {failed:,}".replace(",", " ")
        if was_silent:
            summary = "Медиатека проверена · " + summary
        self.statusBar().showMessage(summary, 7000)

    def _scan_error(self, message: str) -> None:
        was_silent = self.scan_silent
        self.scan_running = False
        self.scan_silent = False
        self._dispose_scan_overlay()
        self._scan_task = None

        if was_silent:
            # Cached tracks remain visible; a later manual scan can retry.
            self.statusBar().showMessage(
                f"Не удалось проверить медиатеку: {message}",
                12000,
            )
        else:
            QMessageBox.critical(self, "Ошибка сканирования", message)

    def _cover_repair_finished(self, repaired: int) -> None:
        self._cover_repair_task = None
        if repaired:
            COVER_CACHE.clear()
            current_page = self.stack.currentWidget()
            if current_page is self.home:
                mode, reverse = self.home.sort.current()
                self.home.load_albums(mode, reverse)
            else:
                self.home._loaded_once = False
            # Re-query all views whose album-level cover paths may have changed.
            query = (
                self.search_header.edit.text().strip()
                if self.sidebar.btn_search.isChecked() else ""
            )
            self.library.refresh(query)
            self.library.set_playing(self.current_path)
            if current_page is self.album_page and self.album_page.album_id is not None:
                self.album_page.load(self.album_page.album_id)
                self.album_page.track_list.set_playing_path(self.current_path)
            if self.current_track:
                album_info = fetch_album_info(int(self.current_track.get("album_id") or 0))
                self.current_track["cover_path"] = album_info.get("cover_path", "") if album_info else ""
                for queued_track in self.queue:
                    if (
                        queued_track.get("artist") == self.current_track.get("artist")
                        and queued_track.get("album") == self.current_track.get("album")
                    ):
                        queued_track["cover_path"] = self.current_track["cover_path"]
                self.player_bar.set_track(self.current_track)
                self.home.set_now_playing(self.current_track)
            self.statusBar().showMessage(
                f"Обложки восстановлены из метаданных: {repaired} альбомов", 7000
            )
        else:
            self.statusBar().showMessage(
                "Проверка обложек завершена: встроенные изображения не обнаружены.", 7000
            )

    def start_online_cover_repair(self) -> None:
        if self._online_cover_repair_task is not None:
            self._online_cover_repair_task.cancel()
            self.home.online_covers_button.setEnabled(False)
            self.home.online_covers_button.setText("Останавливаем…")
            return
        button = self.home.online_covers_button
        button.setEnabled(True)
        button.setText("Остановить поиск")
        self.statusBar().showMessage("Ищем недостающие обложки в MusicBrainz / Cover Art Archive…")
        task = OnlineCoverRepairTask()
        self._online_cover_repair_task = task
        task.signals.progress.connect(self._online_cover_progress)
        task.signals.finished.connect(self._online_cover_finished)
        task.signals.error.connect(self._online_cover_error)
        QThreadPool.globalInstance().start(task, -2)

    def _online_cover_progress(self, current: int, total: int, album_label: str) -> None:
        self.statusBar().showMessage(
            f"Поиск обложек: {current:,}/{total:,} · {album_label}".replace(",", " ")
        )

    def _online_cover_finished(self, found: int, misses: int, total: int, cancelled: bool) -> None:
        self._online_cover_repair_task = None
        button = self.home.online_covers_button
        button.setEnabled(True)
        button.setText("Обложки онлайн")
        if found:
            COVER_CACHE.clear()
            mode, reverse = self.home.sort.current()
            self.home.load_albums(mode, reverse)
            self.library.refresh(
                self.search_header.edit.text().strip()
                if self.sidebar.btn_search.isChecked() else ""
            )
            self.library.set_playing(self.current_path)
            if self.album_page.album_id is not None and self.stack.currentWidget() is self.album_page:
                self.album_page.load(self.album_page.album_id)
                self.album_page.track_list.set_playing_path(self.current_path)
            if self.current_track:
                conn = db_connect()
                try:
                    cover_row = conn.execute(
                        "SELECT cover_path FROM albums WHERE artist=? AND album_name=?",
                        (self.current_track.get("artist"), self.current_track.get("album")),
                    ).fetchone()
                finally:
                    conn.close()
                self.current_track["cover_path"] = cover_row[0] if cover_row and cover_row[0] else ""
                for queued_track in self.queue:
                    if (
                        queued_track.get("artist") == self.current_track.get("artist")
                        and queued_track.get("album") == self.current_track.get("album")
                    ):
                        queued_track["cover_path"] = self.current_track["cover_path"]
                self.home.set_now_playing(self.current_track)
                self.player_bar.set_track(self.current_track)
        if total == 0:
            message = "Все альбомы уже с обложками или недавно проверялись онлайн."
        elif cancelled:
            message = f"Поиск остановлен: найдено {found}, не найдено {misses}, обработано {total}."
        else:
            message = f"Поиск обложек завершён: найдено {found}, не найдено {misses} (проверено {total})."
        self.statusBar().showMessage(message, 10000)

    def _online_cover_error(self, message: str) -> None:
        self._online_cover_repair_task = None
        button = self.home.online_covers_button
        button.setEnabled(True)
        button.setText("Обложки онлайн")
        self.statusBar().showMessage(f"Не удалось выполнить поиск обложек: {message}", 10000)

    # ---------------------------------------------------------------- navigation
    def show_home(self) -> None:
        self.stack.setCurrentWidget(self.library)
        self.sidebar.set_active(self.sidebar.btn_home)
        self.search_header._timer.stop()
        self.search_header.edit.blockSignals(True)
        self.search_header.edit.clear()
        self.search_header.edit.blockSignals(False)
        self.library.refresh("")
        self.library.set_playing(self.current_path)
        self.home.set_now_playing(self.current_track)

    def show_library(self) -> None:
        # Backwards-compatible alias for the primary tracks page.
        self.show_home()

    def show_albums(self) -> None:
        self.stack.setCurrentWidget(self.home)
        self.sidebar.set_active(self.sidebar.btn_collection)
        self.home.set_now_playing(self.current_track)
        if not self.home._loaded_once:
            mode, reverse = self.home.sort.current()
            self.home.load_albums(mode, reverse)

    def show_history(self) -> None:
        self.stack.setCurrentWidget(self.history_page)
        self.sidebar.set_active(self.sidebar.btn_history)
        self.history_page.refresh()

    def show_yearly_recap(self) -> None:
        self.stack.setCurrentWidget(self.yearly_recap_page)
        self.sidebar.set_active(self.sidebar.btn_yearly)
        self.load_yearly_recap(self.yearly_recap_page.selected_year())

    def load_yearly_recap(self, year: Optional[int] = None) -> None:
        self._yearly_recap_generation += 1
        generation = self._yearly_recap_generation
        self.yearly_recap_page.set_loading()
        task = YearlyRecapTask(generation, year)
        self._yearly_recap_task = task
        task.signals.finished.connect(self._yearly_recap_loaded)
        QThreadPool.globalInstance().start(task, 1)

    def _yearly_recap_loaded(
        self,
        generation: int,
        year: int,
        years: list,
        data: dict,
        error: str,
    ) -> None:
        if generation != self._yearly_recap_generation:
            return
        self._yearly_recap_task = None
        if error:
            self.yearly_recap_page.set_error(error)
            self.statusBar().showMessage(f"Не удалось подготовить итоги года: {error}", 7000)
            return
        self.yearly_recap_page.set_years(years, year)
        self.yearly_recap_page.set_data(data)
        if data.get("has_data"):
            self.statusBar().showMessage(f"Итоги прослушиваний за {year} год готовы.", 4000)
        else:
            self.statusBar().showMessage(f"За {year} год пока нет сохранённых прослушиваний.", 5000)

    def _start_yearly_recap_playback(self, data: dict) -> None:
        if not data or not data.get("has_data"):
            return
        if not self._music_folder_configured or not self.music_folder.exists():
            self.yearly_recap_page.playback_note.setText(
                "Выбери доступную папку с музыкой, чтобы включить песни из итогов."
            )
            return

        playable = []
        root = self.music_folder.resolve()
        for item in data.get("top_tracks") or []:
            track = dict(item)
            raw_path = str(track.get("file_path") or "")
            if not raw_path:
                continue
            try:
                path = Path(raw_path).resolve()
                if not path.is_file():
                    continue
                relative = path.relative_to(root)
            except (OSError, ValueError):
                continue
            track["file_path"] = str(path)
            track["relative_path"] = relative.as_posix()
            track["track_name"] = track.get("track_name") or "Неизвестный трек"
            track["track_artist"] = track.get("track_artist") or track.get("artist") or "Неизвестный исполнитель"
            track["artist"] = track.get("artist") or track["track_artist"]
            track["album"] = track.get("album") or "Без названия"
            track["cover_path"] = track.get("cover_path") or ""
            playable.append(track)

        if not playable:
            self.yearly_recap_page.playback_note.setText(
                "Итоги готовы, но файлы из годовой подборки не найдены в выбранной папке."
            )
            self.statusBar().showMessage(
                "Не удалось запустить фоновую подборку: локальные файлы не найдены.",
                6000,
            )
            return

        self._set_queue(playable, 0, False)
        self.yearly_recap_page.playback_note.setText(
            f"В фоне играет годовая подборка · {len(playable)} треков."
        )
        self.statusBar().showMessage(
            f"Запущена годовая подборка: {len(playable)} самых прослушиваемых треков.",
            5000,
        )

    def show_favorites(self) -> None:
        self.stack.setCurrentWidget(self.favorites_page)
        self.sidebar.set_active(self.sidebar.btn_favorites)
        self.favorites_page.refresh()
        self.favorites_page.set_playing(self.current_path)

    def show_now_playing(self) -> None:
        self._now_playing_return_widget = self.stack.currentWidget()
        self._now_playing_return_button = next(
            (button for button in (
                self.sidebar.btn_home, self.sidebar.btn_collection, self.sidebar.btn_history,
                self.sidebar.btn_yearly, self.sidebar.btn_search, self.sidebar.btn_favorites
            ) if button.isChecked()),
            None
        )
        self.now_playing_page.set_track(
            self.current_track, self.player_bar.progress.value(),
            self.player_bar.time.text(), self.player_bar.duration.text(),
            self.player_bar.play_btn._playing
        )
        self.stack.setCurrentWidget(self.now_playing_page)
        self.sidebar.set_active(None)

    def back_from_now_playing(self) -> None:
        target = getattr(self, "_now_playing_return_widget", None)
        if target is None or target is self.now_playing_page:
            self.show_home()
            return
        self.stack.setCurrentWidget(target)
        self.sidebar.set_active(getattr(self, "_now_playing_return_button", None))

    def play_favorites_all(self) -> None:
        self._set_queue(fetch_favorite_tracks(self.music_folder), 0, False)

    def shuffle_favorites(self) -> None:
        tracks = fetch_favorite_tracks(self.music_folder)
        random.shuffle(tracks)
        self._set_queue(tracks, 0, True)

    def play_favorite_index(self, index: int) -> None:
        if self.favorites_page.results:
            self._set_queue(self.favorites_page.results, index, False)

    def play_history_path(self, path: str) -> None:
        if not path or not Path(path).is_file():
            self.statusBar().showMessage("Файл из истории больше не найден на диске", 5000)
            return
        tracks = fetch_all_tracks(self.music_folder, "Название", False)
        key = os.path.normcase(os.path.abspath(path))
        for index, track in enumerate(tracks):
            if os.path.normcase(os.path.abspath(track.get("file_path", ""))) == key:
                self._set_queue(tracks, index, False)
                return
        self.statusBar().showMessage(
            "Этот трек не входит в текущую библиотеку. Обнови папку музыки или выполни сканирование.",
            7000,
        )

    def show_search(self) -> None:
        self.stack.setCurrentWidget(self.library)
        self.sidebar.set_active(self.sidebar.btn_search)
        self.search_header.edit.setFocus()
        self.library.refresh(self.search_header.edit.text().strip())
        self.library.set_playing(self.current_path)

    def search_now(self, query: str) -> None:
        query = str(query or "").strip()
        self.search_header._timer.stop()
        self.search_header.edit.blockSignals(True)
        if self.search_header.edit.text() != query:
            self.search_header.edit.setText(query)
        self.search_header.edit.blockSignals(False)
        self.stack.setCurrentWidget(self.library)
        self.sidebar.set_active(self.sidebar.btn_search)
        self.library.refresh(query)
        self.library.set_playing(self.current_path)
        self.statusBar().showMessage(f"Поиск: {query}" if query else "Вся библиотека", 2500)

    def home_sort_changed(self, mode: str, reverse: bool) -> None:
        self.home.load_albums(mode, reverse)

    def _open_album_from_link(self, album_id: int, album_name: str = "") -> None:
        if album_id:
            self.show_album(album_id)
        elif album_name:
            self.search_now(album_name)

    def show_album(self, album_id: int) -> None:
        self.album_page.load(album_id)
        self.album_page.track_list.set_playing_path(self.current_path)
        self.stack.setCurrentWidget(self.album_page)
        self.sidebar.set_active(None)

    # ---------------------------------------------------------------- playback
    @staticmethod
    def _normalise_track(track: dict) -> dict:
        result = dict(track)
        defaults = {
            "track_name": "Неизвестный трек",
            "artist": "Неизвестный исполнитель",
            "album": "Без названия",
            "genre": "Разное",
            "year": None,
            "duration_ms": 0,
            "file_size": 0,
            "mtime": 0,
            "cover_path": "",
            "file_path": "",
            "relative_path": "",
            "favorite": False,
            "listened_ms": 0,
        }
        for key, value in defaults.items():
            result.setdefault(key, value)
        return result

    def _set_queue(self, tracks: list[dict], index: int = 0, shuffle: bool = False) -> None:
        tracks = [self._normalise_track(track) for track in tracks]
        if not tracks:
            return
        self._resume_position_pending = 0
        self.settings["last_position_ms"] = 0
        self.queue = tracks
        self.queue_index = max(0, min(index, len(tracks) - 1))
        self.history = [self.queue_index]
        self.history_pos = 0
        self.shuffle_enabled = shuffle
        self.player_bar.set_shuffle(shuffle)
        self._start_current()

    def play_all(self) -> None:
        tracks = fetch_all_tracks(self.music_folder, "Название", False)
        self._set_queue(tracks, 0, False)

    def shuffle_all(self) -> None:
        tracks = fetch_all_tracks(self.music_folder, "Название", False)
        random.shuffle(tracks)
        self._set_queue(tracks, 0, True)

    def play_album_from_zero(self, album_id: int) -> None:
        tracks = fetch_album_tracks(album_id)
        self._set_queue(tracks, 0, False)

    def play_album_index(self, index: int) -> None:
        tracks = list(self.album_page.tracks)
        if tracks:
            self._set_queue(tracks, index, False)

    def play_library_index(self, index: int) -> None:
        results = self.library.results
        if results:
            self._set_queue(results, index, False)

    def play_library_all(self) -> None:
        if self.library.results:
            self._set_queue(list(self.library.results), 0, False)

    def shuffle_library(self) -> None:
        tracks = list(self.library.results)
        random.shuffle(tracks)
        self._set_queue(tracks, 0, True)

    def _ensure_player(self) -> bool:
        if self.player is not None and self.vlc_instance is not None:
            return True
        if self._vlc_init_completed and self.vlc_instance is not None:
            try:
                self.player = self.vlc_instance.media_player_new()
                if self.player is None:
                    raise RuntimeError("libVLC failed to create media player")
                self.player.audio_set_volume(int(self.player_bar.volume_slider.value()))
                return True
            except Exception as exc:
                self.vlc_instance = None
                self._vlc_init_completed = False
                QMessageBox.warning(self, "Не удалось запустить аудиодвижок", str(exc))
                return False
        return False

    def _request_vlc_initialization(self) -> None:
        if self._vlc_init_pending or self._vlc_init_completed:
            return
        self._vlc_init_started_at = time.perf_counter()

        if self._vlc_init_pending:
            self.statusBar().showMessage("Подготавливаю аудиодвижок…", 0)
            return
        self._vlc_init_pending = True
        self.statusBar().showMessage("Первый запуск аудиодвижка — подготовка в фоне…", 0)
        task = VLCInitTask()
        self._vlc_init_task = task
        task.signals.finished.connect(self.vlc_init_completed)
        QThreadPool.globalInstance().start(task, 2)

    def _on_vlc_init_completed(self, instance, error) -> None:
        self._vlc_init_pending = False
        self._vlc_init_task = None
        if error is not None or instance is None:
            self.statusBar().clearMessage()
            QMessageBox.warning(
                self, "Не удалось запустить аудиодвижок",
                f"{error or 'libVLC did not initialize'}\n\n"
                "Проверь, что рядом с программой есть VLC и папка plugins."
            )
            return
        self.vlc_instance = instance
        self._vlc_init_completed = True
        init_ms = (
            (time.perf_counter() - self._vlc_init_started_at) * 1000
            if getattr(self, "_vlc_init_started_at", None) is not None
            else 0.0
        )
        self._log_playback_timing("vlc_engine_initialization", init_ms)
        self.statusBar().showMessage("Аудиодвижок готов.", 2500)
        # Only continue into playback when initialization was requested by an
        # explicit Play action. Startup never initializes VLC or autoplays.
        if self._play_after_vlc_init:
            self._play_after_vlc_init = False
            self._start_current_after_vlc_ready()

    def _start_current(self) -> None:
        if not (0 <= self.queue_index < len(self.queue)):
            return
        track = self.queue[self.queue_index]
        path = resolve_track_path(track, self.music_folder)
        if not path or not Path(path).is_file():
            self.statusBar().showMessage(f"Файл не найден: {path}", 5000)
            self.play_next()
            return
        if self.player is None and not self._vlc_init_completed:
            self._play_after_vlc_init = True
            self._request_vlc_initialization()
            return
        self._start_current_after_vlc_ready()

    def _log_playback_timing(self, stage: str, elapsed_ms: float) -> None:
        try:
            log_dir = APP_DIR / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / "playback.log"
            with log_path.open("a", encoding="utf-8") as log:
                log.write(
                    f"{datetime.now().isoformat(timespec='milliseconds')} "
                    f"{stage}: {elapsed_ms:.1f} ms\n"
                )
        except Exception:
            pass

    def _start_current_after_vlc_ready(self) -> None:
        if not (0 <= self.queue_index < len(self.queue)):
            return
        track = self.queue[self.queue_index]
        path = resolve_track_path(track, self.music_folder)
        if not path or not Path(path).is_file():
            self.statusBar().showMessage(f"Файл не найден: {path}", 5000)
            self.play_next()
            return
        stage = time.perf_counter()
        self._finish_listening_session(completed=False)
        self._log_playback_timing("finish_session", (time.perf_counter() - stage) * 1000)
        stage = time.perf_counter()
        if not self._ensure_player():
            self._log_playback_timing("ensure_player", (time.perf_counter() - stage) * 1000)
            return
        self._log_playback_timing("ensure_player", (time.perf_counter() - stage) * 1000)
        try:
            stage = time.perf_counter()
            self.player.stop()
            self._log_playback_timing("player_stop", (time.perf_counter() - stage) * 1000)
            stage = time.perf_counter()
            media = self.vlc_instance.media_new(path)
            self._log_playback_timing("media_new", (time.perf_counter() - stage) * 1000)
            stage = time.perf_counter()
            self.player.set_media(media)
            self._log_playback_timing("set_media", (time.perf_counter() - stage) * 1000)
            stage = time.perf_counter()
            self.player.audio_set_volume(self.player_bar.volume_slider.value())
            self._log_playback_timing("set_volume", (time.perf_counter() - stage) * 1000)
            stage = time.perf_counter()
            result = self.player.play()
            self._log_playback_timing("play_call", (time.perf_counter() - stage) * 1000)
            if result == -1:
                raise RuntimeError("VLC failed to start playback")
            self._player_media_path = path
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка воспроизведения", str(exc))
            return

        stage = time.perf_counter()
        track["file_path"] = path
        self.current_path = path
        self.current_track = track
        self.track_duration = int(track.get("duration_ms") or 0)
        self.player_bar.set_track(track)
        start_position_ms = self._resume_position_pending
        self.now_playing_page.set_track(
            track, start_position_ms, format_ms(start_position_ms), format_ms(self.track_duration), True
        )
        self.favorites_page.set_playing(path)
        self.player_bar.set_playing(True)
        self.player_bar.set_queue(self.queue, self.queue_index)
        self.player_bar.set_progress(start_position_ms, self.track_duration)
        self._last_progress_saved_ms = start_position_ms
        self.home.set_now_playing(track, playing=True)
        self.album_page.track_list.set_playing_path(path)
        self.library.set_playing(path)
        self._begin_listening_session(track)
        self.settings["last_track_rel"] = track.get("relative_path", "")
        if not self._resume_position_pending:
            self.settings["last_position_ms"] = 0
        self.settings["shuffle"] = self.shuffle_enabled
        self.settings["repeat_mode"] = self.repeat_mode
        self._settings_timer.start()
        self._log_playback_timing("post_playback_ui_and_session", (time.perf_counter() - stage) * 1000)

    def toggle_play_pause(self) -> None:
        if self.queue_index < 0:
            return
        if (
            self.player is None
            or not self.current_path
            or self._player_media_path != self.current_path
        ):
            self._start_current()
            return
        try:
            state = self.player.get_state()
            if state == vlc.State.Playing:
                self.player.pause()
                try:
                    self.settings["last_track_rel"] = (self.current_track or {}).get("relative_path", "")
                    self.settings["last_position_ms"] = max(0, int(self.player.get_time()))
                    self._last_progress_saved_ms = self.settings["last_position_ms"]
                    self._settings_timer.start()
                except Exception:
                    pass
                self.player_bar.set_playing(False)
                self.home.now.set_playing(False)
                self.now_playing_page.set_playing(False)
            else:
                self.player.play()
                self.player_bar.set_playing(True)
                self.home.now.set_playing(True)
                self.now_playing_page.set_playing(True)
        except Exception:
            try:
                self.player.play()
                self.player_bar.set_playing(True)
                self.home.now.set_playing(True)
                self.now_playing_page.set_playing(True)
            except Exception:
                pass

    def play_next(self) -> None:
        if not self.queue:
            return
        if self.repeat_mode == 2:
            # Repeat-one is meaningful only after the selected track is loaded.
            if self.player is None:
                return
            if self._player_media_path != self.current_path:
                self._start_current()
                return
            self.player.set_time(0)
            self.player.play()
            self.player_bar.set_playing(True)
            self.home.now.set_playing(True)
            if not self._listening_active and self.current_track:
                self._begin_listening_session(self.current_track)
            return

        if self.shuffle_enabled and len(self.queue) > 1:
            choices = [index for index in range(len(self.queue)) if index != self.queue_index]
            next_index = random.choice(choices)
        else:
            next_index = self.queue_index + 1

        if next_index >= len(self.queue):
            if self.repeat_mode == 1:
                next_index = 0
            else:
                if self.player is not None:
                    self.player.stop()
                self.player_bar.set_playing(False)
                self.home.now.set_playing(False)
                self.now_playing_page.set_playing(False)
                return

        self.queue_index = next_index
        self.history = self.history[: self.history_pos + 1]
        self.history.append(next_index)
        self.history_pos = len(self.history) - 1
        self._start_current()

    def play_previous(self) -> None:
        if self.history_pos > 0:
            self.history_pos -= 1
            self.queue_index = self.history[self.history_pos]
            self._start_current()
            return
        if not self.shuffle_enabled and self.queue_index > 0:
            self.queue_index -= 1
            self._start_current()

    def toggle_shuffle(self, enabled: bool) -> None:
        self.shuffle_enabled = bool(enabled)
        self.settings["shuffle"] = self.shuffle_enabled
        self._settings_timer.start()
        self.statusBar().showMessage(
            "Случайный порядок: включён" if enabled else "Случайный порядок: выключен",
            2000,
        )

    def cycle_repeat(self) -> None:
        self.repeat_mode = (self.repeat_mode + 1) % 3
        self.player_bar.set_repeat(self.repeat_mode)
        self.settings["repeat_mode"] = self.repeat_mode
        self._settings_timer.start()
        names = {0: "Повтор выключен", 1: "Повтор очереди", 2: "Повтор одного трека"}
        self.statusBar().showMessage(names[self.repeat_mode], 1800)

    def change_volume(self, value: int) -> None:
        if self.player is not None:
            self.player.audio_set_volume(int(value))
        self.settings["volume"] = int(value)
        self._settings_timer.start()

    def seek_to(self, promille: int) -> None:
        try:
            length = self.player.get_length()
            if length > 0:
                self.player.set_time(int(length * max(0, min(1000, promille)) / 1000))
        except Exception:
            pass

    def on_queue_clicked(self, index: int) -> None:
        if 0 <= index < len(self.queue):
            self.queue_index = index
            self.history = [index]
            self.history_pos = 0
            self._start_current()

    def _begin_listening_session(self, track: dict) -> None:
        self._listening_generation += 1
        self._listening_session_id = None
        self._listening_active = True
        self._session_error_generation = None
        self._listening_session_ms = 0
        self._listening_base_ms = int(track.get("listened_ms") or 0)
        self._listening_last_sample = None
        self._listening_last_flush_ms = 0
        self._session_writer.start_session(self._listening_generation, track)

    def _on_listening_session_started(
        self, generation: int, session_id, error: str
    ) -> None:
        if generation != self._listening_generation or not self._listening_active:
            return
        self._listening_session_id = int(session_id) if session_id else None
        if error and self._session_error_generation != generation:
            self._session_error_generation = generation
            self.statusBar().showMessage(
                f"Историю прослушивания не удалось сохранить: {error}", 7000
            )

    def _on_listening_session_error(self, generation: int, message: str) -> None:
        if generation != self._listening_generation or not self._listening_active:
            return
        if self._session_error_generation == generation:
            return
        self._session_error_generation = generation
        self.statusBar().showMessage(
            f"История прослушивания временно задержана: {message}", 7000
        )

    def _finish_listening_session(self, completed: bool = False) -> None:
        if not self._listening_active:
            return
        generation = self._listening_generation
        total_ms = max(0, int(self._listening_session_ms))
        track_path = self.current_path
        track_total_ms = self._listening_base_ms + total_ms
        self._session_writer.finish_session(
            generation, total_ms, completed=completed
        )
        self._listening_session_id = None
        self._listening_active = False
        self._listening_last_sample = None
        if self.current_track and self.current_track.get("file_path") == track_path:
            self.current_track["listened_ms"] = track_total_ms
        for queued in self.queue:
            if queued.get("file_path") == track_path:
                queued["listened_ms"] = track_total_ms
        if self.stack.currentWidget() is self.history_page:
            self.history_page.refresh()

    def _select_first_track(self) -> bool:
        """Select a sensible default track without opening VLC or starting playback."""
        try:
            tracks = fetch_all_tracks(
                self.music_folder,
                "Название",
                False,
            )
        except Exception as exc:
            self.statusBar().showMessage(f"Не удалось выбрать трек: {exc}", 5000)
            return False
        if not tracks:
            return False

        self._finish_listening_session(completed=False)
        if self.player is not None:
            try:
                self.player.stop()
            except Exception:
                pass
        self._player_media_path = ""
        self.queue = [self._normalise_track(track) for track in tracks]
        saved_rel = str(self.settings.get("last_track_rel") or "")
        saved_index = find_saved_track_index(self.queue, saved_rel)
        self.queue_index = saved_index if saved_index >= 0 else 0
        self.history = [self.queue_index]
        self.history_pos = 0
        self.shuffle_enabled = False
        self.player_bar.set_shuffle(False)
        track = self.queue[self.queue_index]
        path = resolve_track_path(track, self.music_folder)
        if not path or not Path(path).is_file():
            return False

        track["file_path"] = path
        self.current_path = path
        self.current_track = track
        self.track_duration = int(track.get("duration_ms") or 0)
        self.player_bar.set_track(track)
        resume_ms = saved_resume_position_ms(
            track.get("relative_path", ""),
            self.settings.get("last_track_rel", ""),
            self.settings.get("last_position_ms", 0),
            self.track_duration,
        )
        self._resume_position_pending = resume_ms
        self._last_progress_saved_ms = resume_ms
        self.now_playing_page.set_track(
            track, resume_ms, format_ms(resume_ms), format_ms(self.track_duration), False
        )
        self.favorites_page.set_playing(path)
        self.player_bar.set_playing(False)
        self.player_bar.set_queue(self.queue, self.queue_index)
        self.player_bar.set_progress(resume_ms, self.track_duration)
        self.home.set_now_playing(track, playing=False)
        self.album_page.track_list.set_playing_path(path)
        self.library.set_playing(path)
        self.settings["last_track_rel"] = track.get("relative_path", "")
        self.settings["last_position_ms"] = resume_ms
        self._settings_timer.start()
        return True

    def _tick(self) -> None:
        if not self.current_path or self.player is None:
            return
        try:
            state = self.player.get_state()
            if state == vlc.State.Ended:
                self._finish_listening_session(completed=True)
                self.play_next()
                return

            current = max(0, self.player.get_time())
            if self._resume_position_pending > 0 and state == vlc.State.Playing:
                resume_at = self._resume_position_pending
                self._resume_position_pending = 0
                try:
                    self.player.set_time(resume_at)
                    current = max(0, self.player.get_time())
                    if current < resume_at - 1000:
                        current = resume_at
                except Exception:
                    current = resume_at
            total = self.player.get_length()
            if total <= 0:
                total = self.track_duration
            self.player_bar.set_progress(current, total)
            is_playing = state == vlc.State.Playing
            relative_path = str((self.current_track or {}).get("relative_path") or "")
            if relative_path and is_playing and not self._resume_position_pending:
                self.settings["last_track_rel"] = relative_path
                self.settings["last_position_ms"] = current
                if abs(current - self._last_progress_saved_ms) >= 1500:
                    self._last_progress_saved_ms = current
                    self._settings_timer.start()
            self.player_bar.set_playing(is_playing)
            self.now_playing_page.set_progress(current, total, is_playing)

            if self._listening_active and is_playing:
                now = time.monotonic()
                if self._listening_last_sample is not None:
                    elapsed_ms = int((now - self._listening_last_sample) * 1000)
                    # Ignore long UI stalls rather than inflating listening time.
                    if 0 < elapsed_ms <= 1500:
                        self._listening_session_ms += elapsed_ms
                self._listening_last_sample = now
                if self._listening_session_ms - self._listening_last_flush_ms >= 5000:
                    # Never let periodic history writes wait on SQLite from the GUI.
                    self._session_writer.update_session(
                        self._listening_generation, self._listening_session_ms
                    )
                    self._listening_last_flush_ms = self._listening_session_ms
                    if self.stack.currentWidget() is self.history_page:
                        self.history_page.refresh()
            else:
                self._listening_last_sample = None
        except Exception:
            pass

    # ---------------------------------------------------------------- favorites
    def on_favorite_changed(self, track_id: int, value: bool) -> bool:
        if not track_id:
            return False
        try:
            set_favorite(track_id, value)
            return True
        except Exception as exc:
            self.statusBar().showMessage(
                f"Не удалось обновить избранное: {exc}", 5000
            )
            return False

    def _track_favorite_changed(self, track_id: int, value: bool) -> None:
        if not track_id or not self.on_favorite_changed(track_id, value):
            return
        for page_list in (self.library.track_list, self.favorites_page.track_list):
            for row in page_list.rows:
                if int(row.track.get("id") or 0) == track_id:
                    row.set_favorite(value)
        for track in self.queue:
            if int(track.get("id") or 0) == track_id:
                track["favorite"] = bool(value)
        if self.current_track and int(self.current_track.get("id") or 0) == track_id:
            self.current_track["favorite"] = bool(value)
            for favorite_button in (self.now_playing_page.favorite, self.player_bar.favorite_btn):
                favorite_button.blockSignals(True)
                favorite_button.setChecked(bool(value))
                favorite_button.setToolTip("Убрать из избранного" if value else "Добавить в избранное")
                favorite_button.blockSignals(False)
        self.favorites_page.refresh()
        self.favorites_page.set_playing(self.current_path)

    def _current_favorite_changed(self, value: bool) -> None:
        if not self.current_track:
            return
        track_id = int(self.current_track.get("id") or 0)
        if not self.on_favorite_changed(track_id, value):
            return
        self.current_track["favorite"] = bool(value)
        self.favorites_page.refresh()
        self.favorites_page.set_playing(self.current_path)
        for favorite_button in (
            self.now_playing_page.favorite,
            self.player_bar.favorite_btn,
        ):
            favorite_button.blockSignals(True)
            favorite_button.setChecked(bool(value))
            favorite_button.setToolTip(
                "Убрать из избранного" if value else "Добавить в избранное"
            )
            favorite_button.blockSignals(False)

    # ---------------------------------------------------------------- utility
    def _open_current_folder(self) -> None:
        if not self.current_path:
            return
        try:
            from PyQt6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self.current_path).parent)))
        except Exception:
            pass

    def _open_current_album(self) -> None:
        if not self.current_track:
            return
        # Находим альбом по совпадению названия + исполнителя.
        conn = db_connect()
        try:
            row = conn.execute(
                "SELECT id FROM albums WHERE artist=? AND album_name=? LIMIT 1",
                (self.current_track.get("artist"), self.current_track.get("album")),
            ).fetchone()
        finally:
            conn.close()
        if row:
            self.show_album(int(row[0]))

    # ---------------------------------------------------------------- keyboard
    def keyPressEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.key() == Qt.Key.Key_K:
                self.search_header.edit.setFocus()
                self.search_header.edit.selectAll()
                return
            if event.key() == Qt.Key.Key_O:
                self.choose_music_folder()
                return
            if event.key() == Qt.Key.Key_R:
                self.start_scan()
                return

        if event.key() == Qt.Key.Key_Space:
            self.toggle_play_pause()
            return
        if event.key() == Qt.Key.Key_Left:
            try:
                current = max(0, self.player.get_time() - 5000)
                self.player.set_time(current)
            except Exception:
                pass
            return
        if event.key() == Qt.Key.Key_Right:
            try:
                current = max(0, self.player.get_time() + 5000)
                self.player.set_time(current)
            except Exception:
                pass
            return
        if event.key() == Qt.Key.Key_Up:
            self.player_bar.volume_slider.setValue(min(100, self.player_bar.volume_slider.value() + 5))
            return
        if event.key() == Qt.Key.Key_Down:
            self.player_bar.volume_slider.setValue(max(0, self.player_bar.volume_slider.value() - 5))
            return
        super().keyPressEvent(event)

    # ---------------------------------------------------------------- close
    def closeEvent(self, event) -> None:
        try:
            self.settings["shuffle"] = self.shuffle_enabled
            self.settings["repeat_mode"] = self.repeat_mode
            if self.current_track:
                self.settings["last_track_rel"] = self.current_track.get("relative_path", "")
                if self.player is not None and self.current_path:
                    try:
                        self.settings["last_position_ms"] = max(0, int(self.player.get_time()))
                    except Exception:
                        pass
            if not self.isMaximized():
                geometry = self.geometry()
                self.settings["geometry"] = {
                    "x": geometry.x(),
                    "y": geometry.y(),
                    "w": geometry.width(),
                    "h": geometry.height(),
                }
            save_settings(self.settings)
            self.playback_timer.stop()
            self._finish_listening_session(completed=False)
            self._session_writer.wait_for_idle(timeout=0.35)
            self._session_writer.shutdown()
            if self.player is not None:
                self.player.stop()
            if self.vlc_instance is not None:
                self.vlc_instance.release()
        except Exception:
            pass
        super().closeEvent(event)

    # ---------------------------------------------------------------- style
    def _apply_stylesheet(self) -> None:
        self.setStyleSheet(
            f"""
            QWidget {{
                background-color: transparent;
                color: {TEXT};
                font-family: "Segoe UI";
                font-size: 13px;
            }}
            QMainWindow {{
                background: {BG};
                color: {TEXT};
                font-family: "Segoe UI";
                font-size: 13px;
            }}
            QLabel {{
                background: transparent;
            }}
            QToolTip {{
                background: #262628;
                color: white;
                border: 1px solid #3a3a3d;
                border-radius: 11px;
                padding: 9px 12px;
                font-size: 13px;
            }}
            #Sidebar {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #111114, stop:1 #0c0c0f);
                border-right: 1px solid #202023;
            }}
            #LogoMark {{
                color: {ACCENT};
                font-size: 32px;
                font-weight: 800;
            }}
            #LogoText {{
                color: white;
                font-weight: 750;
                letter-spacing: 2.5px;
                font-size: 15px;
            }}
            #SidebarSub {{ color: {DIM}; font-size: 11px; }}
            #SidebarCaption {{
                color: #65656a;
                font-size: 10px;
                font-weight: 750;
                letter-spacing: 1.3px;
                padding: 0 10px 5px 10px;
            }}
            #SidebarPath {{
                color: #85858d;
                font-size: 10px;
                padding: 7px 10px 0 42px;
            }}
            #SidebarStatus {{
                color: #83bb50;
                font-size: 11px;
                padding: 0 10px;
            }}
            #SideButton {{
                background: transparent;
                border: 1px solid transparent;
                border-radius: 15px;
                color: #b8b8c1;
                text-align: left;
                padding: 0 15px;
                font-size: 13px;
                font-weight: 550;
                spacing: 12px;
            }}
            #SideButton:hover {{
                background: #1c1c20;
                border-color: #2b2b30;
                color: #f5f5f7;
            }}
            #SideButton:checked {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #302b1c, stop:0.72 #23221e, stop:1 #1d1d20);
                border: 1px solid #49412a;
                color: #ffdf00;
                font-weight: 700;
            }}
            #SideButton:pressed {{
                background: #3a321d;
                border-color: #65562b;
            }}
            #Content {{ background: transparent; }}
            #PlayerBarContainer, #LibraryPage {{ background: transparent; }}
            #SearchIcon {{ color: #b1b1b9; font-size: 28px; }}
            #SearchField {{
                background: #1c1c21;
                border: 1px solid transparent;
                border-radius: 27px;
                color: white;
                padding: 0 22px;
                selection-background-color: #3a3a3d;
                font-size: 15px;
            }}
            #SearchField:hover {{ background: #1b1b1c; }}
            #SearchField:focus {{
                background: #1c1c1f;
                border-color: #4a4429;
            }}
            #HeaderStatus {{ color: #a0a0a9; font-size: 12px; min-width: 82px; }}
            #PageTitle {{ font-size: 32px; font-weight: 850; color: white; }}
            #PageTitleLarge {{ font-size: 34px; font-weight: 850; color: white; }}
            #SectionTitle {{ font-size: 22px; font-weight: 800; color: white; }}
            #MutedText {{ color: #c2c2c9; font-size: 12px; }}
            #DimText {{ color: #a1a1a9; font-size: 12px; }}
            #AccentCaption {{
                color: {ACCENT};
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 1.4px;
            }}
            #HeroTitle {{ font-size: 28px; font-weight: 850; color: white; }}
            #HeroArtist {{ font-size: 15px; font-weight: 700; color: #f0f0f3; }}
            #HeroMeta {{ color: #b1b1b5; font-size: 11px; }}
            #HeroMetaSecondary {{ color: #77777c; font-size: 10px; }}
            #NowPlayingHero {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 #302b1d, stop:0.38 #222124, stop:1 #19191d);
                border: 1px solid #61552b;
                border-radius: 26px;
            }}
            #AlbumHero {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 #2c291e, stop:0.48 #202024, stop:1 #18181c);
                border: 1px solid #51462a;
                border-radius: 26px;
            }}
            #AlbumCard {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #222227, stop:1 #19191e);
                border: 1px solid #51472b;
                border-radius: 24px;
            }}
            #AlbumCard:hover {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #302c1c, stop:1 #222227);
                border-color: #6a5d27;
            }}
            #AlbumCard QLabel {{
                background: transparent;
            }}
            #AlbumPlayButton {{
                background: {ACCENT};
                color: #161616;
                border: none;
                border-radius: 26px;
                font-size: 18px;
                font-weight: 800;
            }}
            #AlbumPlayButton:hover {{ background: {ACCENT_HOVER}; }}
            #AccentButton {{
                background: {ACCENT};
                color: #181818;
                border: none;
                border-radius: 19px;
                padding: 14px 23px;
                font-size: 15px;
                font-weight: 800;
            }}
            #AccentButton:hover {{ background: {ACCENT_HOVER}; }}
            #AccentButton:pressed {{ background: {ACCENT_PRESSED}; }}
            #GhostButton {{
                background: #252528;
                color: #f4f4f5;
                border: 1px solid #393940;
                border-radius: 18px;
                padding: 13px 20px;
                font-size: 14px;
            }}
            #GhostButton:hover {{
                background: #34332b;
                border-color: #4b4323;
                color: {ACCENT_HOVER};
            }}
            #Combo, #QueueCombo {{
                background: #202025;
                color: #ededf0;
                border: 1px solid #34343b;
                border-radius: 18px;
                padding: 8px 14px;
                min-height: 38px;
                font-size: 13px;
            }}
            #Combo:hover, #QueueCombo:hover {{
                background: #25252b;
                border-color: #4a4530;
            }}
            #Combo::drop-down, #QueueCombo::drop-down {{
                border: none;
                width: 28px;
                subcontrol-origin: padding;
                subcontrol-position: top right;
            }}
            #Combo QAbstractItemView, #QueueCombo QAbstractItemView {{
                background: #1b1b1d;
                color: white;
                border: 1px solid #323235;
                selection-background-color: #2b2b2e;
                selection-color: {ACCENT};
            }}
            #IconButton {{
                background: transparent;
                color: #c0c0c8;
                border: 1px solid transparent;
                border-radius: 24px;
            }}
            #IconButton:hover {{ background: #29292f; border-color: #3a3a42; color: white; }}
            #IconButton:checked {{ background: #332e1b; border-color: #665a2a; color: {ACCENT_HOVER}; }}
            #IconButton[repeatActive="true"] {{ color: {ACCENT}; }}
            #IconButton[repeatOne="true"] {{ background: #2a2926; color: {ACCENT}; }}
            QToolButton#TrackFavoriteButton {{ color: #777780; border: 0; border-radius: 28px; padding: 0; }}
            QToolButton#TrackFavoriteButton:hover {{ background: #29292f; color: #f0c94a; }}
            QToolButton#TrackFavoriteButton:checked {{ color: {ACCENT}; }}
            QToolButton#PlayerTransportButton {{
                background: transparent;
                color: #d5d5dc;
                border: 1px solid transparent;
                border-radius: 21px;
                padding: 0;
                font-size: 18px;
                font-weight: 700;
            }}
            QToolButton#PlayerTransportButton:hover {{
                background: #332e1b;
                border-color: #665a2a;
                color: {ACCENT_HOVER};
            }}
            QToolButton#PlayerTransportButton:pressed {{
                background: #453b1e;
                border-color: #8c792e;
                color: white;
            }}
            QToolButton#PlayerPlayButton {{
                background: {ACCENT};
                color: #131313;
                border: 1px solid rgba(255, 240, 120, 180);
                border-radius: 27px;
                padding: 0;
            }}
            QToolButton#PlayerPlayButton:hover {{
                background: {ACCENT_HOVER};
                border-color: #fff3a0;
            }}
            QToolButton#PlayerPlayButton:pressed {{
                background: {ACCENT_PRESSED};
                border-color: #d7be00;
            }}
            #TableHeader {{ color: #77777f; font-size: 10px; text-transform: uppercase; letter-spacing: .8px; }}
            #TrackRow {{
                background: transparent;
                border: 1px solid transparent;
                border-radius: 12px;
            }}
            #TrackRow:hover {{
                background: #222227;
                border-color: #35353b;
            }}
            #TrackRow[playing="true"] {{
                background: #2a271a;
                border-color: #665b27;
            }}
            #TrackRow:focus {{
                border-color: #8a762b;
                background: #25231e;
            }}
            #TrackRow[playing="true"]:focus {{
                border-color: #aa9036;
            }}
            #RowNum {{ color: #85858c; font-size: 11px; }}
            #RowYear {{ color: #85858c; font-size: 10px; }}
            #RowListened {{ color: #a0a0a7; font-size: 11px; }}
            #TrackRow[playing="true"] #RowListened {{ color: {ACCENT}; font-weight: 650; }}
            #RowDuration {{ color: #b0b0b6; font-size: 11px; }}
            #PlayerBar {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #2a281f, stop:0.18 #222126, stop:0.74 #1b1b20, stop:1 #232016);
                border: 1px solid #554b2c;
                border-radius: 25px;
            }}
            #ShuffleButton, #RepeatButton, #PlayerFavoriteButton {{
                background: transparent;
                border: 1px solid transparent;
                border-radius: 20px;
            }}
            #ShuffleButton:hover, #RepeatButton:hover, #PlayerFavoriteButton:hover {{
                background: #302b1d;
                border-color: #514522;
            }}
            #ShuffleButton:checked {{
                background: #40371e;
                border: 1px solid #6b5b28;
            }}
            #RepeatButton[repeatActive="true"] {{
                background: #332e1b;
                border-color: #5d5128;
            }}
            #RepeatButton[repeatOne="true"] {{
                background: #40371e;
                border-color: #74602b;
            }}
            #PlayerFavoriteButton:checked {{
                background: #3a301a;
                border-color: #65562a;
            }}

            #SideButton:focus {{
                border: 1px solid #8a762b;
            }}
            #AlbumCard:focus {{
                border-color: #9a812e;
            }}
            #AlbumPlayButton:pressed {{
                background: {ACCENT_PRESSED};
            }}
            #AlbumPlayButton:focus {{
                border: 2px solid #fff0a0;
            }}
            #AccentButton:focus {{
                border: 2px solid #fff0a0;
            }}
            #GhostButton:pressed {{
                background: #403a29;
                border-color: #77632b;
                color: white;
            }}
            #GhostButton:focus {{
                border-color: #a18a39;
            }}
            #Combo:focus, #QueueCombo:focus {{
                border-color: #8a762b;
            }}
            #IconButton:pressed {{
                background: #40371e;
                border-color: #6b5b28;
            }}
            QToolButton#TrackFavoriteButton:pressed {{
                background: #40371e;
                color: {ACCENT_HOVER};
            }}
            #VolumeSlider:focus::handle:horizontal {{
                border: 2px solid #8a762b;
            }}
            QToolButton#PlayerTransportButton:focus,
            QToolButton#PlayerPlayButton:focus,
            #ShuffleButton:focus,
            #RepeatButton:focus,
            #PlayerFavoriteButton:focus {{
                border: 1px solid #8a762b;
            }}
            #ShuffleButton:pressed, #RepeatButton:pressed,
            #PlayerFavoriteButton:pressed {{
                background: #40371e;
                border-color: #6b5b28;
            }}
            #SideButton:disabled, #AccentButton:disabled,
            #GhostButton:disabled, #AlbumPlayButton:disabled,
            #IconButton:disabled, #Combo:disabled, #QueueCombo:disabled,
            QToolButton#TrackFavoriteButton:disabled,
            QToolButton#PlayerTransportButton:disabled,
            QToolButton#PlayerPlayButton:disabled,
            #ShuffleButton:disabled, #RepeatButton:disabled,
            #PlayerFavoriteButton:disabled {{
                background: #202024;
                border-color: #303036;
                color: #686871;
            }}
            #TinyText {{ color: #b9b9c1; font-size: 11px; font-weight: 650; }}
            #VolumeIcon {{ color: #d0d0d6; font-size: 21px; }}
            /* The seek bar is painted manually by SeekSlider.paintEvent().
               Do not style ::groove / ::sub-page / ::handle: Qt may clip their
               rounded subcontrols to rectangular regions on some styles. */
            #ProgressSlider {{
                min-height: 30px;
                padding: 0;
                margin: 0;
                border: none;
                background: transparent;
            }}
            #VolumeSlider::groove:horizontal {{ background: #45454c; height: 6px; border-radius: 3px; }}
            #VolumeSlider::sub-page:horizontal {{ background: {ACCENT}; height: 6px; border-radius: 3px; }}
            #VolumeSlider::handle:horizontal {{ background: #f5f5f5; border: 2px solid #28251c; width: 14px; height: 14px; margin: -4px 0; border-radius: 7px; }}
            #ScrollArea {{ border: none; background: transparent; }}
            QScrollBar:vertical {{ background: transparent; width: 11px; margin: 4px; }}
            QScrollBar::handle:vertical {{ background: #45454d; border-radius: 6px; min-height: 54px; }}
            QScrollBar::handle:vertical:hover {{ background: #47474b; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            #HistoryMetricCard {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 #302d20, stop:1 #1f1f24);
                border: 1px solid #494126;
                border-radius: 22px;
            }}
            #HistoryMetricCaption {{
                color: #aaaaaf;
                font-size: 11px;
                font-weight: 750;
                letter-spacing: 1.1px;
            }}
            #HistoryMetricValue {{
                color: {ACCENT_HOVER};
                font-size: 30px;
                font-weight: 850;
            }}
            #EmptyState {{
                color: #a0a0a7;
                background: #161619;
                border: 1px dashed #343439;
                border-radius: 20px;
                padding: 30px;
                font-size: 14px;
            }}
            QTableWidget#HistoryTable {{
                background: #19191e;
                alternate-background-color: #202025;
                color: #f4f4f5;
                border: 1px solid #36363e;
                border-radius: 18px;
                padding: 6px;
                font-size: 14px;
                selection-background-color: #4a4123;
                selection-color: #ffffff;
                outline: 0;
            }}
            QTableWidget#HistoryTable::item {{
                padding: 10px 12px;
                border-bottom: 1px solid #2c2c32;
            }}
            QTableWidget#HistoryTable::item:selected {{
                background: #40391f;
                color: #ffffff;
            }}
            QHeaderView::section {{
                background: #242429;
                color: #c1c1c8;
                border: none;
                border-bottom: 1px solid #45454d;
                padding: 13px 12px;
                font-size: 11px;
                font-weight: 750;
            }}
            #StatusBar {{ background: #111114; color: #b5b5bd; border-top: 1px solid #35353c; font-size: 12px; padding: 4px 10px; }}
            #ScanOverlay {{ background: rgba(8, 8, 9, 230); }}
            #ScanCard {{ background: #1d1d21; border: 1px solid #44444c; border-radius: 22px; }}
            #ScanTitle {{ font-size: 21px; font-weight: 800; }}
            QProgressBar {{
                background: #29292f;
                border: 1px solid #403e34;
                border-radius: 7px;
                text-align: center;
                height: 14px;
                color: #151515;
                font-size: 11px;
            }}
            QProgressBar::chunk {{ background: {ACCENT}; border-radius: 7px; }}
            QMenu {{
                background: #202024;
                color: white;
                border: 1px solid #45454d;
                border-radius: 15px;
                padding: 8px;
                font-size: 14px;
            }}
            QMenu::item {{ padding: 12px 26px; border-radius: 10px; }}
            QMenu::item:selected {{ background: #2c2c2f; color: {ACCENT}; }}
            """
        )


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    try:
        window = MainWindow()
        window.showMaximized()
        return app.exec()
    except Exception as exc:
        QMessageBox.critical(None, "Ошибка запуска Local Music", str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
