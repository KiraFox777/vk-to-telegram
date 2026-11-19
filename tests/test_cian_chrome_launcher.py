from pathlib import Path


def test_cian_chrome_launcher_uses_dedicated_profile_and_loopback_cdp():
    script = Path(__file__).resolve().parents[1] / "start_cian_chrome.bat"
    contents = script.read_text(encoding="utf-8").lower()

    assert r"d:\бот\cianparserprofile" in contents
    assert "--user-data-dir=%cian_profile%" in contents
    assert "--remote-debugging-address=127.0.0.1" in contents
    assert "--remote-debugging-port=9223" in contents
    assert "--headless" not in contents
    assert "--remote-debugging-address=0.0.0.0" not in contents
    assert r"d:\бот\avitoparserprofile" not in contents
