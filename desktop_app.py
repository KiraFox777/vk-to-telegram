from __future__ import annotations

import os
import subprocess
import sys
import urllib.request
from pathlib import Path

from PySide6.QtCore import QProcess, QTimer, Qt
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMainWindow, QMenu,
    QMessageBox, QPlainTextEdit, QPushButton, QSystemTrayIcon, QTabWidget,
    QVBoxLayout, QWidget,
)

if getattr(sys, "frozen", False):
    _exe_dir = Path(sys.executable).resolve().parent
    BASE_DIR = next((p for p in (_exe_dir, *_exe_dir.parents) if (p / ".venv" / "Scripts" / "python.exe").exists() and (p / "local_server.py").exists()), _exe_dir)
else:
    BASE_DIR = Path(__file__).resolve().parent
PYTHON_EXE = BASE_DIR / ".venv" / "Scripts" / "python.exe"

# Add future local modules here; remote Telegram CAPTCHA support can be
# implemented as a separate module without changing process management.
SERVICES = {
    "server": {
        "title": "Локальный сервер",
        "script": "local_server.py",
        "description": "Принимает локальные запросы на 127.0.0.1:5050",
    },
    "worker": {
        "title": "Avito Worker",
        "script": "avito_worker.py",
        "description": "Обрабатывает задания из очереди Render",
    },
}


def make_icon() -> QIcon:
    """Create the FomBot brand icon for the window and system tray."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)

    # Deep navy tile with a turquoise F monogram.
    painter.setBrush(QColor("#101827"))
    painter.drawRoundedRect(2, 2, 60, 60, 16, 16)
    painter.setBrush(QColor("#0ABAB5"))
    painter.drawRoundedRect(13, 12, 38, 9, 3, 3)
    painter.drawRoundedRect(13, 12, 9, 41, 3, 3)
    painter.drawRoundedRect(13, 28, 28, 8, 3, 3)

    # Small orbit-style accent that remains visible at tray-icon size.
    painter.setBrush(QColor("#FFFFFF"))
    painter.drawEllipse(38, 39, 15, 15)
    painter.setBrush(QColor("#075e63"))
    painter.drawEllipse(42, 43, 7, 7)
    painter.end()
    return QIcon(pixmap)


def external_script_pids(script_name: str) -> list[int]:
    """Find matching Python script processes started outside this GUI."""
    if os.name != "nt":
        return []
    escaped = script_name.replace("'", "''")
    command = (
        "$ErrorActionPreference='SilentlyContinue'; "
        f"Get-CimInstance Win32_Process | Where-Object "
        f"{{ $_.CommandLine -match '(^|[\\\\/ ]){escaped}($| )' }} | "
        "ForEach-Object { $_.ProcessId }"
    )
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", command],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        pids = []
        for line in result.stdout.splitlines():
            line = line.strip()
            if line.isdigit():
                pids.append(int(line))
        return pids
    except Exception:
        # Fail closed: if process inspection fails, don't assume it's safe
        # to start another worker/server.
        return [-1]


class ServiceCard(QFrame):
    def __init__(self, key: str, title: str, description: str, parent=None):
        super().__init__(parent)
        self.service_key = key
        self.setObjectName("serviceCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        header = QHBoxLayout()
        self.title_label = QLabel(title)
        self.title_label.setObjectName("cardTitle")
        self.status_label = QLabel("● Не запущен")
        self.status_label.setObjectName("statusStopped")
        header.addWidget(self.title_label)
        header.addStretch(1)
        header.addWidget(self.status_label)
        layout.addLayout(header)

        self.description_label = QLabel(description)
        self.description_label.setObjectName("muted")
        layout.addWidget(self.description_label)

        self.buttons = QHBoxLayout()
        self.start_button = QPushButton("▶  Запустить")
        self.start_button.setObjectName("primaryButton")
        self.stop_button = QPushButton("■  Остановить")
        self.stop_button.setObjectName("secondaryButton")
        self.stop_button.setEnabled(False)
        self.buttons.addWidget(self.start_button)
        self.buttons.addWidget(self.stop_button)
        self.buttons.addStretch(1)
        layout.addLayout(self.buttons)


class ControlWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("FomBot — Панель управления")
        self.setWindowIcon(make_icon())
        self.resize(900, 650)
        self.processes: dict[str, QProcess] = {}
        self.cards: dict[str, ServiceCard] = {}
        self.shutting_down = False
        self._build_ui()
        self._build_tray()
        self._apply_style()

        QTimer.singleShot(0, lambda: self.run_throne_command("status"))

        self.health_timer = QTimer(self)
        self.health_timer.timeout.connect(self.refresh_health)
        self.health_timer.start(5000)
        self.refresh_health()
        self.log("Панель готова. Существующие скрипты проекта не изменяются.")

    def _build_ui(self):
        root = QWidget()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(26, 22, 26, 22)
        outer.setSpacing(16)

        top = QHBoxLayout()
        brand = QVBoxLayout()
        title = QLabel("FomBot")
        title.setObjectName("mainTitle")
        subtitle = QLabel("ПАНЕЛЬ УПРАВЛЕНИЯ  ·  VK  ·  TELEGRAM  ·  AVITO")
        subtitle.setObjectName("muted")
        brand.addWidget(title)
        brand.addWidget(subtitle)
        top.addLayout(brand)
        top.addStretch(1)
        self.overall = QLabel("●  Панель активна")
        self.overall.setObjectName("overallBadge")
        top.addWidget(self.overall, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(top)

        self.tabs = QTabWidget()
        dashboard = QWidget()
        dash_layout = QVBoxLayout(dashboard)
        dash_layout.setContentsMargins(4, 14, 4, 4)
        dash_layout.setSpacing(14)

        intro = QLabel("Службы проекта")
        intro.setObjectName("sectionTitle")
        dash_layout.addWidget(intro)

        for key, info in SERVICES.items():
            card = ServiceCard(key, info["title"], info["description"])
            card.start_button.clicked.connect(lambda checked=False, k=key: self.start_service(k))
            card.stop_button.clicked.connect(lambda checked=False, k=key: self.stop_service(k))
            self.cards[key] = card
            dash_layout.addWidget(card)

        throne_card = QFrame()
        throne_card.setObjectName("serviceCard")
        throne_layout = QVBoxLayout(throne_card)
        throne_layout.setContentsMargins(18, 16, 18, 16)
        throne_layout.setSpacing(10)

        throne_header = QHBoxLayout()
        throne_title = QLabel("Throne VPN")
        throne_title.setObjectName("cardTitle")
        self.throne_status_label = QLabel("⏳ Статус не проверен")
        self.throne_status_label.setObjectName("muted")
        throne_header.addWidget(throne_title)
        throne_header.addStretch(1)
        throne_header.addWidget(self.throne_status_label)
        throne_layout.addLayout(throne_header)

        throne_description = QLabel(
            "Управляйте подключением Throne через локальный API."
        )
        throne_description.setObjectName("muted")
        throne_layout.addWidget(throne_description)

        throne_buttons = QHBoxLayout()
        self.throne_on_button = QPushButton("🟢 ВКЛ")
        self.throne_on_button.setObjectName("secondaryButton")
        self.throne_off_button = QPushButton("🔴 ВЫКЛ")
        self.throne_off_button.setObjectName("secondaryButton")
        self.throne_status_button = QPushButton("🔄 СТАТУС")
        self.throne_status_button.setObjectName("secondaryButton")
        self.throne_on_button.clicked.connect(
            lambda: self.run_throne_command("connect", "last")
        )
        self.throne_off_button.clicked.connect(
            lambda: self.run_throne_command("disconnect")
        )
        self.throne_status_button.clicked.connect(
            lambda: self.run_throne_command("status")
        )
        throne_buttons.addWidget(self.throne_on_button)
        throne_buttons.addWidget(self.throne_off_button)
        throne_buttons.addWidget(self.throne_status_button)
        throne_layout.addLayout(throne_buttons)
        dash_layout.addWidget(throne_card)

        health_row = QHBoxLayout()
        health_title = QLabel("Проверка локального сервера")
        health_title.setObjectName("cardTitle")
        self.health_label = QLabel("Проверяем…")
        self.health_label.setObjectName("muted")
        health_row.addWidget(health_title)
        health_row.addStretch(1)
        health_row.addWidget(self.health_label)
        dash_layout.addLayout(health_row)
        dash_layout.addStretch(1)
        self.tabs.addTab(dashboard, "Обзор")

        modules = QWidget()
        modules_layout = QVBoxLayout(modules)
        modules_layout.setContentsMargins(4, 14, 4, 4)
        module_card = QFrame()
        module_card.setObjectName("serviceCard")
        module_layout = QVBoxLayout(module_card)
        module_layout.setContentsMargins(20, 20, 20, 20)
        module_title = QLabel("Удалённая капча через Telegram")
        module_title.setObjectName("cardTitle")
        planned = QLabel(
            "Место для будущего модуля.\n\n"
            "Предусмотрим отдельный компонент для запросов на решение капчи, "
            "обмена статусами и уведомлений через Telegram. Он будет подключаться "
            "отдельно от сервера и воркера, чтобы текущая обработка объявлений "
            "оставалась независимой.\n\n"
            "Пока модуль не активен: эта панель ничего не отправляет в Telegram "
            "и не меняет поведение парсера."
        )
        planned.setObjectName("muted")
        planned.setWordWrap(True)
        module_layout.addWidget(module_title)
        module_layout.addWidget(planned)
        modules_layout.addWidget(module_card)
        modules_layout.addStretch(1)
        self.tabs.addTab(modules, "Модули")
        outer.addWidget(self.tabs, 2)

        log_header = QHBoxLayout()
        log_title = QLabel("Журнал событий")
        log_title.setObjectName("sectionTitle")
        clear_button = QPushButton("Очистить")
        clear_button.setObjectName("secondaryButton")
        clear_button.clicked.connect(lambda: self.log_view.clear())
        log_header.addWidget(log_title)
        log_header.addStretch(1)
        log_header.addWidget(clear_button)
        outer.addLayout(log_header)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(600)
        self.log_view.setPlaceholderText("Здесь появятся сообщения сервера и воркера…")
        outer.addWidget(self.log_view, 1)

        self.setCentralWidget(root)

    def _build_tray(self):
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("FomBot — Панель управления")
        menu = QMenu()
        show_action = QAction("Открыть панель", self)
        show_action.triggered.connect(self.show_window)
        menu.addAction(show_action)
        menu.addSeparator()

        for key, info in SERVICES.items():
            start = QAction(f"Запустить: {info['title']}", self)
            start.triggered.connect(lambda checked=False, k=key: self.start_service(k))
            stop = QAction(f"Остановить: {info['title']}", self)
            stop.triggered.connect(lambda checked=False, k=key: self.stop_service(k))
            menu.addAction(start)
            menu.addAction(stop)

        menu.addSeparator()
        exit_action = QAction("Выход (остановить службы)", self)
        exit_action.triggered.connect(self.quit_app)
        menu.addAction(exit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def _apply_style(self):
        self.setStyleSheet("""
            QWidget {
                background: #11131a; color: #edf0f7;
                font-family: "Segoe UI"; font-size: 10pt;
            }
            QLabel#mainTitle { font-size: 28pt; font-weight: 800; color: #ffffff; letter-spacing: 1px; }
            QLabel#sectionTitle { font-size: 13pt; font-weight: 650; color: #f4f5fb; }
            QLabel#cardTitle { font-size: 12pt; font-weight: 650; color: #ffffff; }
            QLabel#muted { color: #9ca3b8; }
            QLabel#overallBadge {
                background: #103b3b; color: #0ABAB5;
                border: 1px solid #0ABAB5; border-radius: 12px;
                padding: 8px 12px; font-weight: 600;
            }
            QLabel#statusStopped { color: #a5a9b8; font-weight: 600; }
            QLabel#statusRunning { color: #0ABAB5; font-weight: 600; }
            QLabel#statusWarning { color: #ffca78; font-weight: 600; }
            QFrame#serviceCard {
                background: #191c26; border: 1px solid #2a2e3b;
                border-radius: 14px;
            }
            QPushButton {
                border-radius: 8px; padding: 9px 14px;
                font-weight: 600; border: 1px solid #34394a;
            }
            QPushButton#primaryButton {
                background: #075e63; border-color: #0ABAB5; color: white;
            }
            QPushButton#primaryButton:hover { background: #087d80; }
            QPushButton#secondaryButton { background: #222633; color: #e5e8f2; }
            QPushButton#secondaryButton:hover { background: #2c3141; }
            QPushButton:disabled { color: #626879; background: #1b1e27; }
            QPlainTextEdit {
                background: #0c0e14; border: 1px solid #2a2e3b;
                border-radius: 10px; padding: 10px;
                color: #cbd3e5; font-family: Consolas; font-size: 9pt;
            }
            QTabWidget::pane {
                border: 1px solid #292d3a; border-radius: 10px; top: -1px;
            }
            QTabBar::tab {
                background: #191c26; color: #aab0c2;
                padding: 10px 18px; margin-right: 5px;
                border-top-left-radius: 7px; border-top-right-radius: 7px;
            }
            QTabBar::tab:selected { background: #075e63; color: #0ABAB5; }
        """)

    def run_throne_command(self, *arguments: str):
        if hasattr(self, "throne_process") and self.throne_process and (
            self.throne_process.state() != QProcess.ProcessState.NotRunning
        ):
            self.log("Подождите: команда Throne уже выполняется.")
            return

        cli = (
            BASE_DIR / "tools" / "thronectl" / "unpacked"
            / "thronectl-v0.2.0-windows-amd64" / "thronectl.exe"
        )
        key_file = Path.home() / "throne-api-key.txt"

        if not cli.is_file():
            self.log(f"Throne: CLI не найден: {cli}")
            return
        if not key_file.is_file():
            self.log(f"Throne: файл ключа API не найден: {key_file}")
            return

        process = QProcess(self)
        process.setWorkingDirectory(str(BASE_DIR))
        env = process.processEnvironment()
        env.insert("THRONE_ADDR", "127.0.0.1:9095")
        env.insert("THRONE_KEY_FILE", str(key_file))
        process.setProcessEnvironment(env)
        process.setProgram(str(cli))
        process.setArguments([
            "--addr", "127.0.0.1:9095",
            "--key-file", str(key_file),
            *arguments,
        ])
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(self._throne_read_output)
        process.finished.connect(self._throne_finished)
        process.errorOccurred.connect(
            lambda error: self.log(f"Throne: ошибка запуска CLI ({error}).")
        )
        self.throne_process = process
        self._throne_output_buffer = ""

        for button in (
            self.throne_on_button,
            self.throne_off_button,
            self.throne_status_button,
        ):
            button.setEnabled(False)

        self.throne_status_label.setText("⏳ Выполняется команда...")
        self.log("Throne: команда " + " ".join(arguments))
        process.start()

    def _throne_read_output(self):
        process = self.throne_process
        if not process:
            return
        data = bytes(process.readAllStandardOutput()).decode(
            "utf-8", errors="replace"
        )
        if not hasattr(self, "_throne_output_buffer"):
            self._throne_output_buffer = ""
        self._throne_output_buffer += data

    def _throne_finished(self, code: int, exit_status):
        self._throne_read_output()
        output = getattr(self, "_throne_output_buffer", "").strip()
        self._throne_output_buffer = ""

        for line in output.splitlines():
            self.log("[Throne] " + line)

        for button in (
            self.throne_on_button,
            self.throne_off_button,
            self.throne_status_button,
        ):
            button.setEnabled(True)

        # CLI prefixes fields with "[Throne]", so normalize before parsing.
        fields = {}
        for line in output.splitlines():
            text = line.strip()
            if "]" in text:
                text = text.split("]", 1)[1].strip()
            if ":" in text:
                key, value = text.split(":", 1)
                fields[key.strip().casefold()] = value.strip().casefold()

        state = fields.get("state", "")
        connected = code == 0 and state == "running"
        disconnected = code == 0 and state == "idle"

        if code != 0:
            self.throne_status_label.setText("\u26a0 \u041e\u0448\u0438\u0431\u043a\u0430 Throne")
            self.throne_status_label.setObjectName("muted")
            self.throne_status_button.setText("\U0001F7E1 \u0421\u0422\u0410\u0422\u0423\u0421")
            self.log(f"Throne: CLI \u0437\u0430\u0432\u0435\u0440\u0448\u0438\u043b\u0441\u044f \u0441 \u043a\u043e\u0434\u043e\u043c {code}.")
            connected = False
            disconnected = False
        elif connected:
            self.throne_status_label.setText("\U0001F7E2 VPN \u043f\u043e\u0434\u043a\u043b\u044e\u0447\u0451\u043d")
            self.throne_status_label.setObjectName("statusRunning")
            self.throne_status_button.setText("\U0001F7E2 \u0421\u0422\u0410\u0422\u0423\u0421")
        elif disconnected:
            self.throne_status_label.setText("\u26aa VPN \u043e\u0442\u043a\u043b\u044e\u0447\u0451\u043d")
            self.throne_status_label.setObjectName("statusStopped")
            self.throne_status_button.setText("\u26aa \u0421\u0422\u0410\u0422\u0423\u0421")
        else:
            self.throne_status_label.setText("\U0001F7E1 \u0421\u0442\u0430\u0442\u0443\u0441 \u043d\u0435 \u043e\u043f\u0440\u0435\u0434\u0435\u043b\u0451\u043d")
            self.throne_status_label.setObjectName("muted")
            self.throne_status_button.setText("\U0001F7E1 \u0421\u0422\u0410\u0422\u0423\u0421")

        self.throne_on_button.setObjectName(
            "primaryButton" if connected else "secondaryButton"
        )
        self.throne_off_button.setObjectName(
            "primaryButton" if disconnected else "secondaryButton"
        )

        for widget in (
            self.throne_status_label,
            self.throne_on_button,
            self.throne_off_button,
            self.throne_status_button,
        ):
            widget.style().unpolish(widget)
            widget.style().polish(widget)
            widget.update()

    def log(self, message: str):
        if hasattr(self, "log_view"):
            self.log_view.appendPlainText(message)

    def start_service(self, key: str):
        if key in self.processes and self.processes[key].state() != QProcess.ProcessState.NotRunning:
            self.log(f"{SERVICES[key]['title']}: уже запущен из этой панели.")
            return

        info = SERVICES[key]
        script_path = BASE_DIR / info["script"]
        if not PYTHON_EXE.exists():
            self.log("ОШИБКА: не найден .venv\\Scripts\\python.exe")
            QMessageBox.warning(self, "Python не найден", f"Не найден файл:\n{PYTHON_EXE}")
            return
        if not script_path.exists():
            self.log(f"ОШИБКА: не найден {info['script']}")
            QMessageBox.warning(self, "Скрипт не найден", str(script_path))
            return
        if key == "worker" and not (BASE_DIR / ".env").exists():
            QMessageBox.warning(self, "Нет настроек", "Файл .env не найден.")
            return

        existing = external_script_pids(info["script"])
        if existing:
            pids = ", ".join(map(str, existing))
            self.log(f"Запуск отменён: {info['script']} уже найден (PID: {pids}).")
            QMessageBox.information(
                self, "Процесс уже найден",
                f"Найден работающий процесс {info['script']} (PID: {pids}).\n"
                "Новый экземпляр не запущен, чтобы избежать дубликата.\n"
                "Если это устаревший результат проверки, проверь процессы вручную."
            )
            return

        process = QProcess(self)
        process.setWorkingDirectory(str(BASE_DIR))
        env = process.processEnvironment()
        env.insert("PYTHONUTF8", "1")
        env.insert("PYTHONIOENCODING", "utf-8:backslashreplace")
        process.setProcessEnvironment(env)
        process.setProgram(str(PYTHON_EXE))
        process.setArguments(["-u", str(script_path)])
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(lambda k=key, p=process: self.read_output(k, p))
        process.started.connect(lambda k=key: self._set_running(k, True))
        process.finished.connect(lambda code, status, k=key: self._process_finished(k, code, status))
        process.errorOccurred.connect(lambda error, k=key: self.log(f"{SERVICES[k]['title']}: ошибка процесса: {error}"))
        self.processes[key] = process
        process.start()
        self.log(f"Запуск: {info['script']}")

    def read_output(self, key: str, process: QProcess):
        raw = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
        for line in raw.splitlines():
            self.log(f"[{SERVICES[key]['title']}] {line}")

    def _set_running(self, key: str, running: bool):
        card = self.cards[key]
        if running:
            card.status_label.setText("\u25cf \u0420\u0430\u0431\u043e\u0442\u0430\u0435\u0442")
            card.status_label.setObjectName("statusRunning")
            card.start_button.setEnabled(True)
            card.stop_button.setEnabled(True)
            card.start_button.setObjectName("secondaryButton")
            card.stop_button.setObjectName("primaryButton")
        else:
            card.status_label.setText("\u25cf \u041d\u0435 \u0437\u0430\u043f\u0443\u0449\u0435\u043d")
            card.status_label.setObjectName("statusStopped")
            card.start_button.setEnabled(True)
            card.stop_button.setEnabled(True)
            card.start_button.setObjectName("primaryButton")
            card.stop_button.setObjectName("secondaryButton")
        card.status_label.style().unpolish(card.status_label)
        card.status_label.style().polish(card.status_label)
        for button in (card.start_button, card.stop_button):
            button.style().unpolish(button)
            button.style().polish(button)
            button.update()

    def stop_service(self, key: str):
        process = self.processes.get(key)
        if not process or process.state() == QProcess.ProcessState.NotRunning:
            self.log(f"{SERVICES[key]['title']}: эта панель не управляет активным процессом.")
            self._set_running(key, False)
            return
        self.log(f"Остановка: {SERVICES[key]['title']}")
        process.terminate()
        QTimer.singleShot(2500, lambda p=process: self._kill_if_running(p))

    def _kill_if_running(self, process: QProcess):
        if process.state() != QProcess.ProcessState.NotRunning:
            process.kill()

    def _process_finished(self, key: str, code: int, status):
        self.read_output(key, self.processes[key])
        self.log(f"{SERVICES[key]['title']}: завершён (код {code}).")
        self._set_running(key, False)

    def refresh_health(self):
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                "http://127.0.0.1:5050/health", timeout=5.0
            ) as response:
                if response.status == 200:
                    self.health_label.setText("● Доступен · 127.0.0.1:5050")
                    self.health_label.setStyleSheet("color: #0ABAB5;")
                    return
        except Exception as e:
            self.log(f"Ошибка проверки локального сервера: {type(e).__name__}: {e}")
        self.health_label.setText("● Недоступен")
        self.health_label.setStyleSheet("color: #ff9c9c;")

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_window()

    def show_window(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        if self.shutting_down:
            event.accept()
            return
        event.ignore()
        self.hide()
        self.tray.showMessage(
            "FomBot",
            "Панель свёрнута в системный трей. Службы продолжают работать.",
            QSystemTrayIcon.MessageIcon.Information,
            2500,
        )

    def quit_app(self):
        if self.shutting_down:
            return
        self.shutting_down = True
        self.health_timer.stop()
        self.tray.hide()
        for key in list(self.processes):
            process = self.processes[key]
            if process.state() != QProcess.ProcessState.NotRunning:
                process.terminate()
        QTimer.singleShot(1800, self._finish_quit)

    def _finish_quit(self):
        for process in self.processes.values():
            if process.state() != QProcess.ProcessState.NotRunning:
                process.kill()
        QApplication.quit()


def main():
    if not PYTHON_EXE.exists():
        print(f"Python virtual environment not found: {PYTHON_EXE}", file=sys.stderr)
        return 1
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("FomBot")
    app.setWindowIcon(make_icon())
    window = ControlWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
