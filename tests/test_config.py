import json
import time

import pytest

from src.core.app import AppCoordinator
from src.core.config import ConfigStore, coerce
from src.models.settings import AppSettings, DisplayMode, DisplayStyle


def test_settings_round_trip(tmp_path):
    store = ConfigStore(tmp_path)
    s = AppSettings(display_style=DisplayStyle.REMOLD, position="top-left", font_scale=1.3,
                    auto_theme=False, highlight_color="#12abef", shuffle="line",
                    shuffle_pool=["POP", "REMOLD"], mock_mode=True)
    store.save(s)
    saved = json.loads((tmp_path / "settings.json").read_text())
    assert saved["display_style"] == "REMOLD"
    assert "mock_mode" not in saved                     # runtime-only fields are never written

    loaded = store.load()
    assert loaded.display_style == DisplayStyle.REMOLD
    assert loaded.position == "top-left"
    assert loaded.font_scale == 1.3
    assert loaded.highlight_color == "#12abef"
    assert loaded.shuffle_pool == ["POP", "REMOLD"]
    assert loaded.mock_mode is False


def test_broken_or_unknown_values_keep_defaults(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({
        "display_style": "NOT_A_STYLE", "font_scale": 99, "highlight_color": "pink", "no_such_key": 1,
    }))
    s = ConfigStore(tmp_path).load()
    assert s.display_style == DisplayStyle.LINE
    assert s.font_scale == 1.8                          # clamped to max (1.8), not rejected
    assert s.highlight_color == AppSettings().highlight_color


def test_coerce_validates():
    assert coerce("display_mode", "fullscreen_ambient", DisplayMode.DESKTOP_WALLPAPER) == DisplayMode.FULLSCREEN_AMBIENT
    assert coerce("max_width_pct", 500, 78) == 95
    with pytest.raises(ValueError):
        coerce("position", "middle-ish", "center")
    with pytest.raises(ValueError):
        coerce("shuffle_pool", [], [])


def test_song_offsets_persist(tmp_path):
    store = ConfigStore(tmp_path)
    assert store.set_song_offset("Neon Tide", "Low Harbor", 250) == 250
    assert ConfigStore(tmp_path).get_song_offset("Neon Tide", "Low Harbor") == 250
    store.set_song_offset("Neon Tide", "Low Harbor", 0)
    assert ConfigStore(tmp_path).get_song_offset("Neon Tide", "Low Harbor") == 0


def test_coordinator_set_setting_saves_and_publishes(tmp_path):
    store = ConfigStore(tmp_path)
    c = AppCoordinator(settings=AppSettings(mock_mode=True), config=store)
    payload = c.set_setting("slab_shape", "pill")
    assert payload["settings"]["slab_shape"] == "pill"
    assert c.bridge.get_state()["settings"]["slab_shape"] == "pill"     # the page sees it
    c.set_setting("display_style", "ORBIT")
    store.save(c.settings)                                              # flush the debounced save
    assert ConfigStore(tmp_path).load().display_style == DisplayStyle.ORBIT
    with pytest.raises(ValueError):
        c.set_setting("no_such_setting", 1)


def test_online_lookups_are_off_by_default_and_installer_choice_is_saved(tmp_path, monkeypatch):
    import src.core.config as config_module

    assert AppSettings().online_lookups is False
    monkeypatch.setattr(config_module, "_installed_online_lookup_choice", lambda: True)
    store = ConfigStore(tmp_path)
    assert store.load().online_lookups is True
    assert json.loads((tmp_path / "settings.json").read_text())["online_lookups"] is True

    monkeypatch.setattr(config_module, "_installed_online_lookup_choice", lambda: False)
    assert ConfigStore(tmp_path).load().online_lookups is True


def test_online_lookup_setting_updates_service_and_persists(tmp_path):
    store = ConfigStore(tmp_path)
    c = AppCoordinator(settings=store.load(), config=store)
    assert c.lyrics_service.online_lookup_enabled is False
    c.set_setting("online_lookups", True)
    assert c.lyrics_service.online_lookup_enabled is True
    store.save(c.settings)
    assert ConfigStore(tmp_path).load().online_lookups is True


def test_per_song_offset_follows_the_track(tmp_path):
    import asyncio
    store = ConfigStore(tmp_path)
    c = AppCoordinator(settings=AppSettings(mock_mode=True), config=store)
    asyncio.run(c.tick_media_update())
    assert c.adjust_song_offset(200) == 200
    assert c.bridge.get_state()["settings"]["song_offset_ms"] == 200
    # a fresh coordinator picks the saved offset up again for the same song
    c2 = AppCoordinator(settings=AppSettings(mock_mode=True), config=ConfigStore(tmp_path))
    asyncio.run(c2.tick_media_update())
    assert c2.runtime["song_offset_ms"] == 200


def test_settings_payload_has_what_the_window_needs():
    c = AppCoordinator(settings=AppSettings(mock_mode=True))
    p = c.settings_payload()
    assert {"settings", "runtime", "meta"} <= set(p)
    assert len(p["meta"]["styles"]) == len(DisplayStyle)
    assert p["meta"]["monitors"]


def test_mood_settings_validate_and_persist(tmp_path):
    store = ConfigStore(tmp_path)
    c = AppCoordinator(settings=AppSettings(mock_mode=True), config=store)
    p = c.set_setting("mood_styles", {"NEON": "pop", "BOGUS": "SHIP", "SOFT": ["line", "LINE", "orbit"], "HEAVY": []})
    assert p["settings"]["mood_styles"]["NEON"] == ["POP"]
    assert p["settings"]["mood_styles"]["SOFT"] == ["LINE", "ORBIT"]          # de-duplicated
    assert p["settings"]["mood_styles"]["HEAVY"] == ["STAMP", "SQUEEZE", "SHIP", "CODE"]   # empty -> default pool
    with pytest.raises(ValueError):
        c.set_setting("variety", "chaotic")
    assert c.set_setting("variety", "lively")["settings"]["variety"] == "lively"
    assert "BOGUS" not in p["settings"]["mood_styles"]
    with pytest.raises(ValueError):
        c.set_setting("auto_mood", "sometimes")
    c.set_setting("auto_mood", "beats")
    store.save(c.settings)
    assert ConfigStore(tmp_path).load().auto_mood == "beats"


def test_song_mood_override_is_remembered(tmp_path):
    import asyncio
    store = ConfigStore(tmp_path)
    c = AppCoordinator(settings=AppSettings(mock_mode=True), config=store)
    asyncio.run(c.tick_media_update())
    c.set_song_mood("HEAVY")
    assert c.runtime["mood"] == "HEAVY" and c.runtime["mood_source"] == "you"
    c2 = AppCoordinator(settings=AppSettings(mock_mode=True), config=ConfigStore(tmp_path))
    asyncio.run(c2.tick_media_update())
    assert c2.runtime["mood"] == "HEAVY"
    with pytest.raises(ValueError):
        c.set_song_mood("SPOOKY")


def test_demo_song_gets_a_mood_from_lyrics_alone(tmp_path):
    import asyncio, time as _t
    c = AppCoordinator(settings=AppSettings(mock_mode=True), config=ConfigStore(tmp_path))
    asyncio.run(c.tick_media_update())
    c._mood_started = _t.time() - 5            # pretend a few seconds have passed
    c._mood_tick(c.current_track)
    assert c.runtime["mood"] in ("NEON", "BRIGHT", "HEAVY", "SMOOTH", "SOFT")
    assert c.runtime["mood_source"] == "auto"
    assert c.audio.active is False             # demo mode never listens to the speakers


def test_fullscreen_layout_setting(tmp_path):
    c = AppCoordinator(settings=AppSettings(mock_mode=True), config=ConfigStore(tmp_path))
    assert c.set_setting("fullscreen_layout", "art")["settings"]["fullscreen_layout"] == "art"
    with pytest.raises(ValueError):
        c.set_setting("fullscreen_layout", "cinema")


def test_real_player_controls_are_queued_for_the_media_thread():
    c = AppCoordinator(settings=AppSettings(mock_mode=False))
    c.toggle_playback(); c.next_track(); c.prev_track()
    got = [c._commands.get_nowait() for _ in range(3)]
    assert got == ["play_pause", "next", "previous"]


def test_miniplayer_is_a_display_mode(tmp_path):
    assert coerce("display_mode", "MINIPLAYER", DisplayMode.FULLSCREEN_AMBIENT) == DisplayMode.MINIPLAYER
    store = ConfigStore(tmp_path)
    store.save(AppSettings(display_mode=DisplayMode.MINIPLAYER))
    assert store.load().display_mode == DisplayMode.MINIPLAYER


def test_miniplayer_overlay_and_window_geometry_persist(tmp_path):
    store = ConfigStore(tmp_path)
    store.save(AppSettings(miniplayer_overlay=True, mini_x=120, mini_y=80, mini_w=520, mini_h=220,
                           float_x=300, float_y=200, float_w=900, float_h=480))
    loaded = ConfigStore(tmp_path).load()
    assert loaded.miniplayer_overlay is True
    assert (loaded.mini_x, loaded.mini_y, loaded.mini_w, loaded.mini_h) == (120, 80, 520, 220)
    assert (loaded.float_x, loaded.float_y, loaded.float_w, loaded.float_h) == (300, 200, 900, 480)
    # a size outside the usable range is clamped, not rejected
    assert coerce("mini_w", 10, 440) == 260
    assert coerce("float_h", 99999, 520) == 4000


def test_miniplayer_overlay_hides_while_miniplayer_is_the_mode():
    c = AppCoordinator(settings=AppSettings(mock_mode=True, miniplayer_overlay=True))
    assert c._overlay_wanted() is True
    c.settings.display_mode = DisplayMode.MINIPLAYER
    assert c._overlay_wanted() is False           # the main window *is* the miniplayer then
    c.settings.display_mode = DisplayMode.FULLSCREEN_AMBIENT
    c.settings.miniplayer_overlay = False
    assert c._overlay_wanted() is False


def test_remembered_windows_are_kept_on_screen():
    # far off the top-left with a tiny size: moved back in, raised to the minimum
    x, y, w, h = AppCoordinator._fit_rect((-900, 5000, 10, 10), (0, 0, 1920, 1080), (280, 140))
    assert (w, h) == (280, 140)
    assert 0 - w + 90 <= x <= 1920 - 90
    assert 0 <= y <= 1080 - 48
    # a size larger than the monitor is capped to it
    x, y, w, h = AppCoordinator._fit_rect((0, 0, 9999, 9999), (0, 0, 1920, 1080), (280, 140))
    assert (w, h) == (1920, 1080)

def test_old_spotify_green_default_moves_to_the_neutral_one_but_a_chosen_colour_stays(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"highlight_color": "#1DB954", "settings_version": 2}))
    s = ConfigStore(tmp_path).load()
    assert s.highlight_color == AppSettings().highlight_color != "#1DB954" and s.settings_version == 4
    p.write_text(json.dumps({"highlight_color": "#12abef", "settings_version": 2}))
    assert ConfigStore(tmp_path).load().highlight_color == "#12abef"
    p.write_text(json.dumps({"highlight_color": "#1DB954", "settings_version": 4}))     # chosen after the change: kept
    assert ConfigStore(tmp_path).load().highlight_color.lower() == "#1db954"


def test_update_checks_are_on_by_default(tmp_path):
    from src.core.config import ConfigStore
    from src.models.settings import AppSettings
    assert AppSettings().check_updates is True
    assert ConfigStore(tmp_path).load().check_updates is True
