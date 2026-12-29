"""Fixed-gear bike catalog, game data helpers, and transparent-part preview renderer."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageOps

BIKE_ASSET_DIR = Path(__file__).resolve().parent / "assets" / "bikes"
SELL_RETURN_RATE = 0.90

# Initial KRW values are representative new/marketplace-price estimates. The
# per-server developer panel may override them without editing this source.
BIKE_CATALOG: dict[str, list[dict[str, Any]]] = {
    "frame": [
        {"id": "look_t20", "name": "룩 T20", "price": 10_900_000, "score": 99, "asset": "frames/look_t20.png"},
        {"id": "tsunami", "name": "쓰나미 SNM100", "price": 350_000, "score": 72, "asset": "frames/tsunami.png"},
        {"id": "wiawis_txt", "name": "위아위스 TXT SD", "price": 3_400_000, "score": 96, "asset": "frames/wiawis_txt.png"},
        {"id": "engine11_ird", "name": "엔진 11 IRD", "price": 1_800_000, "score": 88, "asset": "frames/engine11_ird.png"},
        {"id": "cinelli", "name": "치넬리 비고렐리", "price": 1_600_000, "score": 87, "asset": "frames/cinelli.png"},
        {"id": "leader_cure", "name": "리더 큐어", "price": 450_000, "score": 80, "asset": "frames/leader_cure.png"},
        {"id": "dosnoventa", "name": "도스노벤타 LA", "price": 1_900_000, "score": 91, "asset": "frames/dosnoventa.png"},
        {"id": "unknown", "name": "언노운", "price": 800_000, "score": 83, "asset": "frames/unknown.png"},
        {"id": "constantine", "name": "콘스탄틴", "price": 700_000, "score": 81, "asset": "frames/constantine.png"},
    ],
    "wheel": [
        {"id": "mavic_disc", "name": "마빅 디스크휠", "price": 4_000_000, "score": 96, "asset": "wheels/mavic_disc.png"},
        {"id": "five_spoke", "name": "마빅 5스포크 림", "price": 6_800_000, "score": 94, "asset": "wheels/five_spoke.png"},
        {"id": "corima_disc", "name": "코리마 디스크 휠", "price": 1_600_000, "score": 91, "asset": "wheels/corima_disc.png"},
        {"id": "jinbike_disc", "name": "진바이크 디스크휠", "price": 1_100_000, "score": 84, "asset": "wheels/jinbike_disc.png"},
        {"id": "unknown_88", "name": "언노운 88림", "price": 350_000, "score": 82, "asset": "wheels/unknown_88.png"},
        {"id": "unknown_60", "name": "언노운 60림", "price": 250_000, "score": 78, "asset": "wheels/unknown_60.png"},
        {"id": "zipp_disc", "name": "짚 디스크휠", "price": 4_200_000, "score": 98, "asset": "wheels/zipp_disc.png"},
    ],
    "handlebar": [
        {"id": "bullhorn", "name": "번치바", "price": 90_000, "score": 86, "asset": "handlebars/bullhorn.png"},
        {"id": "drop", "name": "드롭바", "price": 80_000, "score": 88, "asset": "handlebars/drop.png"},
        {"id": "integrated_drop", "name": "일체형 드롭바", "price": 350_000, "score": 95, "asset": "handlebars/integrated_drop.png"},
        {"id": "riser", "name": "라이저바", "price": 50_000, "score": 80, "asset": "handlebars/riser.png"},
    ],
    # The builder supplies this default saddle for free. It is not sold as a
    # separate market item, matching the requested frame/wheel/bar buy commands.
    "saddle": [
        {"id": "saddle_basic", "name": "기본 안장", "price": 0, "score": 0, "asset": "saddle.png"},
    ],
}

CATEGORY_LABELS = {
    "frame": "프레임",
    "wheel": "휠",
    "handlebar": "핸들바",
    "saddle": "안장",
}
PURCHASABLE_CATEGORIES = ("frame", "wheel", "handlebar")
BUILD_CATEGORIES = ("frame", "wheel", "handlebar", "saddle")
ITEM_BY_ID = {
    item["id"]: (category, item)
    for category, items in BIKE_CATALOG.items()
    for item in items
}


def item_by_id(item_id: str) -> tuple[str, dict[str, Any]] | None:
    return ITEM_BY_ID.get(str(item_id))


def get_price(guild_data: dict, item_id: str) -> int:
    found = item_by_id(item_id)
    if found is None:
        raise KeyError(item_id)
    _, item = found
    overrides = guild_data.setdefault("bike_prices", {})
    try:
        return max(0, int(overrides.get(item_id, item["price"])))
    except (TypeError, ValueError):
        return int(item["price"])


def set_price(guild_data: dict, item_id: str, price: int) -> None:
    found = item_by_id(item_id)
    if found is None or found[0] not in PURCHASABLE_CATEGORIES:
        raise KeyError(item_id)
    guild_data.setdefault("bike_prices", {})[item_id] = int(price)


def ensure_bike_player(guild_data: dict, user_id: int | str) -> dict:
    players = guild_data.setdefault("bike_players", {})
    player = players.setdefault(str(user_id), {"parts": {}, "bikes": []})
    player.setdefault("parts", {})
    player.setdefault("bikes", [])
    return player


def get_owned_qty(bike_player: dict, item_id: str) -> int:
    entry = bike_player.get("parts", {}).get(item_id, {})
    try:
        return max(0, int(entry.get("qty", 0)))
    except (AttributeError, TypeError, ValueError):
        return 0


def bike_market_value(guild_data: dict, bike: dict) -> int:
    parts = bike.get("parts", {})
    total = 0
    for category in PURCHASABLE_CATEGORIES:
        item_id = parts.get(category)
        if item_id in ITEM_BY_ID:
            total += get_price(guild_data, item_id)
    return total


def bike_score(bike: dict) -> int:
    parts = bike.get("parts", {})
    weights = {"frame": 0.45, "wheel": 0.40, "handlebar": 0.15}
    value = 0.0
    for category, weight in weights.items():
        found = item_by_id(parts.get(category, ""))
        if found:
            value += found[1]["score"] * weight
    return max(0, min(100, round(value)))


def bike_title(bike: dict) -> str:
    parts = bike.get("parts", {})
    labels = []
    for category in ("frame", "wheel", "handlebar"):
        found = item_by_id(parts.get(category, ""))
        labels.append(found[1]["name"] if found else "미설정")
    return " · ".join(labels)


def auto_bike_name(bike_player: dict) -> str:
    return f"픽시 #{len(bike_player.get('bikes', [])) + 1}"


def _part_image(item_id: str) -> Image.Image:
    found = item_by_id(item_id)
    if found is None:
        raise KeyError(f"Unknown bike item: {item_id}")
    return Image.open(BIKE_ASSET_DIR / found[1]["asset"]).convert("RGBA")


def _paste_center(canvas: Image.Image, layer: Image.Image, center: tuple[int, int]) -> None:
    x = int(center[0] - layer.width / 2)
    y = int(center[1] - layer.height / 2)
    canvas.alpha_composite(layer, (x, y))


def render_bike_preview(parts: dict[str, str]) -> io.BytesIO:
    """Create a clean side-view build mock-up using the transparent part assets."""
    width, height = 1152, 640
    canvas = Image.new("RGBA", (width, height), (242, 245, 248, 255))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        (24, 24, width - 24, height - 24), radius=28,
        fill=(250, 251, 252, 255), outline=(215, 222, 230, 255), width=2,
    )
    draw.text((54, 43), "FIXIE BUILDER  /  PARTS PREVIEW", fill=(41, 51, 62, 255))
    draw.line((54, 77, width - 54, 77), fill=(224, 229, 234, 255), width=2)

    # Product cutouts have different camera angles, so the main bike is drawn
    # as a consistent side-view geometry. The selected branded frame cutout is
    # also shown in its own thumbnail; wheels, bars and saddle use their actual
    # transparent product images at the corresponding build positions.
    rear, front = (330, 438), (825, 438)
    wheel = ImageOps.contain(_part_image(parts["wheel"]), (286, 286), Image.Resampling.LANCZOS)
    _paste_center(canvas, wheel, rear)
    _paste_center(canvas, wheel.copy(), front)

    # Wheel guides are intentionally behind the frame and have no brake parts.
    bb = (510, 416)
    seat = (476, 226)
    head_top, head_bottom = (670, 226), (690, 310)
    saddle_mount, bar_mount = (474, 154), (688, 195)
    color_map = {
        "look_t20": (31, 39, 48), "tsunami": (32, 42, 50), "wiawis_txt": (26, 29, 33),
        "engine11_ird": (35, 39, 42), "cinelli": (73, 70, 65), "leader_cure": (35, 39, 43),
        "dosnoventa": (232, 91, 58), "unknown": (28, 36, 43), "constantine": (37, 38, 45),
    }
    frame_color = color_map.get(parts["frame"], (32, 42, 50))
    highlight = tuple(min(255, channel + 46) for channel in frame_color)
    tubes = [
        (rear, seat), (seat, bb), (bb, rear),
        (seat, head_top), (bb, head_bottom), (head_top, head_bottom),
        (head_bottom, front), (seat, saddle_mount), (head_top, bar_mount),
    ]
    for start, end in tubes:
        draw.line((start, end), fill=(27, 34, 42, 255), width=25, joint="curve")
        draw.line((start, end), fill=(*frame_color, 255), width=17, joint="curve")
        draw.line((start, end), fill=(*highlight, 255), width=2, joint="curve")

    # A simple crank and chainring detail helps read as a fixed-gear silhouette.
    draw.ellipse((bb[0] - 24, bb[1] - 24, bb[0] + 24, bb[1] + 24),
                 fill=(250, 251, 252, 255), outline=(45, 53, 62, 255), width=7)
    draw.ellipse((bb[0] - 5, bb[1] - 5, bb[0] + 5, bb[1] + 5), fill=(45, 53, 62, 255))
    draw.line((bb, (548, 429)), fill=(56, 63, 70, 255), width=5)
    draw.line(((548, 429), (558, 429)), fill=(56, 63, 70, 255), width=5)

    # Actual selected saddle and handlebar cutouts, resized for the mock frame.
    saddle = _part_image(parts.get("saddle", "saddle_basic"))
    saddle.thumbnail((160, 76), Image.Resampling.LANCZOS)
    _paste_center(canvas, saddle, (saddle_mount[0] + 1, saddle_mount[1] - 10))
    bars = _part_image(parts["handlebar"])
    bars.thumbnail((170, 112), Image.Resampling.LANCZOS)
    _paste_center(canvas, bars, (bar_mount[0] + 18, bar_mount[1] - 17))

    # Show the selected branded frame image as an inset reference without
    # forcing a perspective product shot to distort the bike silhouette.
    card = (922, 105, 1096, 250)
    draw.rounded_rectangle(card, radius=14, fill=(255, 255, 255, 255), outline=(215, 222, 230, 255), width=2)
    frame = ImageOps.contain(_part_image(parts["frame"]), (150, 112), Image.Resampling.LANCZOS)
    _paste_center(canvas, frame, ((card[0] + card[2]) // 2, (card[1] + card[3]) // 2 - 5))
    draw.text((card[0] + 13, card[3] - 22), "SELECTED FRAME", fill=(72, 82, 93, 255))

    # Keep the wheel hubs on top of all the frame tubes.
    for cx, cy in (rear, front):
        draw.ellipse((cx - 6, cy - 6, cx + 6, cy + 6), fill=(43, 52, 62, 255), outline=(240, 243, 246, 255), width=2)

    out = io.BytesIO()
    canvas.convert("RGB").save(out, format="PNG", optimize=True)
    out.seek(0)
    return out
