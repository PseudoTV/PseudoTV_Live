"""Core constants for PseudoTV Live MEM Edition."""

ADDON_ID = "plugin.video.pseudotv.live"
ADDON_NAME = "PseudoTV Live"
ADDON_VERSION = "0.9.0+mem"
IPTV_SIMPLE_ID = "pvr.iptvsimple"

DEFAULT_PROXY_HOST = "127.0.0.1"
DEFAULT_PROXY_BIND = "0.0.0.0"
DEFAULT_PROXY_PORT = 49152

DB_FILENAME = "pseudotv_mem.db"
DB_SCHEMA_VERSION = 2

# Standard PseudoTV Live feed filenames (served directly from RAM)
M3UFLE = "pseudotv.m3u"
XMLTVFLE = "pseudotv.xml"
GENREFLE = "genres.xml"
TVGROUPFLE = "tv_groups.xml"
RADIOGROUPFLE = "radio_groups.xml"
PROVIDERFLE = "providers.xml"
MANAGERFLE = "manager.html"

# EPG & Scheduling defaults
DEFAULT_MIN_DAYS = 1
DEFAULT_MAX_DAYS = 3
MIN_EPG_DURATION = 10800  # 3 hours minimum guide horizon before top-up
DEFAULT_SEEK_TOLERANCE = 15
DEFAULT_SEEK_THRESHOLD = 85
DEFAULT_PAGE_LIMIT = 250
RADIO_ITEM_LIMIT = 250
CHANNEL_LIMIT = 999
AUTOTUNE_CHANNEL_LIMIT = 25
FLUSH_INTERVAL_SEC = 60

# Programme flags (bitmask stored in uint16)
FLAG_NONE = 0
FLAG_FILLER = 1 << 0
FLAG_LIVE = 1 << 1
FLAG_MOVIE = 1 << 2
FLAG_EPISODE = 1 << 3
FLAG_MUSIC = 1 << 4
FLAG_PREDEFINED = 1 << 5
FLAG_SEASONAL = 1 << 6
FLAG_DVR = 1 << 7
FLAG_RADIO = 1 << 8

# Filler types
FILLER_BUMPER = "bumper"
FILLER_COMMERCIAL = "commercial"
FILLER_TRAILER = "trailer"
FILLER_RATING = "rating"
FILLER_PREROLL = "preroll"
FILLER_POSTROLL = "postroll"

# Channel source / autotune types
SRC_LIBRARY = "library"
SRC_XSP = "xsp"
SRC_PLUGIN = "plugin"
SRC_UPNP = "upnp"
SRC_IPTV = "iptv"
SRC_PREDEFINED = "predefined"
SRC_SEASONAL = "seasonal"
SRC_PLAYLIST = "playlist"

AUTOTUNE_TYPES = [
    "Playlists",
    "TV Networks",
    "TV Shows",
    "TV Genres",
    "Movie Genres",
    "Movie Studios",
    "Mixed Genres",
    "Music Genres",
    "Mixed Video",
    "Mixed Music",
    "Recommended",
    "Seasonal",
]

# IPTV Simple genre mapping (XMLTV standard DVB categories)
GENRE_COLORS = {
    "Movie": 0x10,
    "Drama": 0x10,
    "Detective": 0x11,
    "Thriller": 0x11,
    "Mystery": 0x11,
    "Crime": 0x11,
    "Adventure": 0x12,
    "Western": 0x12,
    "War": 0x12,
    "Action": 0x12,
    "Sci-Fi": 0x13,
    "Science Fiction": 0x13,
    "Fantasy": 0x13,
    "Horror": 0x13,
    "Comedy": 0x14,
    "Sitcom": 0x14,
    "Soap": 0x15,
    "Romance": 0x16,
    "Classic": 0x17,
    "Adult": 0x18,
    "News": 0x20,
    "Documentary": 0x23,
    "History": 0x23,
    "Biography": 0x23,
    "Game Show": 0x30,
    "Reality": 0x31,
    "Talk Show": 0x33,
    "Sports": 0x40,
    "Kids": 0x50,
    "Children": 0x50,
    "Family": 0x50,
    "Animation": 0x55,
    "Anime": 0x55,
    "Music": 0x60,
    "Musical": 0x60,
    "Arts": 0x70,
    "Educational": 0x90,
    "Science": 0x92,
    "Nature": 0x91,
}

# Multiroom discovery
DISCOVERY_PORT = 49153
DISCOVERY_MAGIC = b"PTVL_MEM_PEER_V1"
