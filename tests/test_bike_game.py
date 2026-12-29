import unittest

from PIL import Image

from bike_game import (
    BIKE_ASSET_DIR,
    BIKE_CATALOG,
    bike_market_value,
    bike_score,
    ensure_bike_player,
    get_owned_qty,
    get_price,
    render_bike_preview,
    set_price,
)


class BikeGameTests(unittest.TestCase):
    def test_catalog_and_transparent_assets(self):
        self.assertEqual(
            [item["name"] for item in BIKE_CATALOG["frame"]],
            ["룩 T20", "쓰나미 SNM100", "위아위스 TXT SD", "엔진 11 IRD", "치넬리 비고렐리", "리더 큐어", "도스노벤타 LA", "언노운", "콘스탄틴"],
        )
        self.assertEqual(
            [item["name"] for item in BIKE_CATALOG["wheel"]],
            ["마빅 디스크휠", "마빅 5스포크 림", "코리마 디스크 휠", "진바이크 디스크휠", "언노운 88림", "언노운 60림", "짚 디스크휠"],
        )
        self.assertEqual([item["name"] for item in BIKE_CATALOG["handlebar"]], ["번치바", "드롭바", "일체형 드롭바", "라이저바"])
        for items in BIKE_CATALOG.values():
            for item in items:
                path = BIKE_ASSET_DIR / item["asset"]
                self.assertTrue(path.is_file(), path)
                with Image.open(path) as image:
                    self.assertEqual(image.mode, "RGBA", path)
                    self.assertEqual(image.getchannel("A").getextrema(), (0, 255), path)

    def test_server_price_override_and_inventory(self):
        guild = {}
        self.assertEqual(get_price(guild, "tsunami"), 350_000)
        set_price(guild, "tsunami", 400_000)
        self.assertEqual(get_price(guild, "tsunami"), 400_000)

        player = ensure_bike_player(guild, 123)
        player["parts"]["tsunami"] = {"qty": 2, "avg_cost": 350_000}
        self.assertEqual(get_owned_qty(player, "tsunami"), 2)
        self.assertEqual(get_owned_qty(player, "unknown"), 0)

    def test_bike_market_value_and_game_score(self):
        guild = {}
        bike = {
            "parts": {
                "frame": "tsunami",
                "wheel": "unknown_88",
                "handlebar": "bullhorn",
                "saddle": "saddle_basic",
            }
        }
        self.assertEqual(bike_market_value(guild, bike), 350_000 + 350_000 + 90_000)
        self.assertGreaterEqual(bike_score(bike), 0)
        self.assertLessEqual(bike_score(bike), 100)

    def test_preview_is_valid_png(self):
        parts = {
            "frame": "look_t20",
            "wheel": "mavic_disc",
            "handlebar": "bullhorn",
            "saddle": "saddle_basic",
        }
        payload = render_bike_preview(parts)
        self.assertTrue(payload.getvalue().startswith(b"\x89PNG\r\n\x1a\n"))
        payload.seek(0)
        with Image.open(payload) as image:
            self.assertEqual(image.size, (1152, 640))
            self.assertEqual(image.mode, "RGB")


if __name__ == "__main__":
    unittest.main()
