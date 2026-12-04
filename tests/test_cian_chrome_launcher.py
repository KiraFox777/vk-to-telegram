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



def test_avito_parser_uses_portable_chrome_launch_configuration():
    parser = Path(__file__).resolve().parents[1] / "avito_parser_playwright.py"
    contents = parser.read_text(encoding="utf-8")
    assert "**_avito_chrome_launch_options()" in contents
    assert "AVITO_CHROME_EXECUTABLE_PATH" in contents
    assert 'AVITO_CHROME_CHANNEL", "chrome"' in contents
    assert r"C:\Program Files\Google\Chrome\Application\chrome.exe" not in contents


def test_avito_chrome_launch_options_defaults_to_installed_google_chrome():
    from avito_parser_playwright import _avito_chrome_launch_options

    assert _avito_chrome_launch_options({}) == {"channel": "chrome"}


def test_avito_chrome_launch_options_accepts_explicit_executable_path():
    from avito_parser_playwright import _avito_chrome_launch_options

    assert _avito_chrome_launch_options(
        {"AVITO_CHROME_EXECUTABLE_PATH": "/opt/google/chrome/chrome"}
    ) == {"executable_path": "/opt/google/chrome/chrome"}


def test_avito_chrome_launch_options_supports_another_playwright_channel():
    from avito_parser_playwright import _avito_chrome_launch_options

    assert _avito_chrome_launch_options(
        {"AVITO_CHROME_CHANNEL": "msedge"}
    ) == {"channel": "msedge"}
