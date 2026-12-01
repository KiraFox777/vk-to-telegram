from pathlib import Path


def test_cian_chrome_launcher_uses_dedicated_profile_and_loopback_cdp():
    script = Path(__file__).resolve().parents[1] / "start_cian_chrome.bat"
    contents = script.read_text(encoding="utf-8").lower()

    assert contents.isascii()
    assert "([char[]](0x0411,0x041e,0x0422) -join '')" in contents
    assert r"\cianparserprofile" in contents
    assert "--user-data-dir=' + $profile" in contents
    assert "--remote-debugging-address=127.0.0.1" in contents
    assert "--remote-debugging-port=9223" in contents
    assert "--headless" not in contents
    assert "--remote-debugging-address=0.0.0.0" not in contents
    assert "avitoparserprofile" not in contents


def test_cian_chrome_launcher_reports_powershell_start_errors():
    script = Path(__file__).resolve().parents[1] / "start_cian_chrome.bat"
    contents = script.read_text(encoding="utf-8").lower()

    assert "try {" in contents
    assert "catch { write-error $_; exit 1 }" in contents
    assert "start-process -filepath $chrome" in contents
    assert "exit 0" in contents
    assert "$lastexitcode" not in contents



def test_staging_cian_launcher_uses_an_isolated_profile_and_loopback_port():
    script = Path(__file__).resolve().parents[1] / "start_cian_chrome_staging.bat"
    contents = script.read_text(encoding="utf-8").lower()
    assert contents.isascii()
    assert r"d:\kiraf-staging\cianchromeprofile" in contents
    assert "--remote-debugging-address=127.0.0.1" in contents
    assert "--remote-debugging-port=9224" in contents
    assert "get-nettcpconnection -localport $port" in contents
    assert "0.0.0.0" not in contents
    assert "--headless" not in contents



def test_parser_uses_environment_selected_avito_profile_and_cian_cdp_url():
    parser = Path(__file__).resolve().parents[1] / "avito_parser_playwright.py"
    contents = parser.read_text(encoding="utf-8")
    assert "user_data_dir=resolve_avito_chrome_profile()" in contents
    assert 'os.getenv("CIAN_CDP_URL", "http://127.0.0.1:9223")' in contents
