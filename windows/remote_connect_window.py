from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHeaderView, QTableWidgetItem

from data import user_config
from libraries.base_dialog import BaseDialog
from libraries.utils.log_utils import Logger
from libraries.utils.wwise import profiler_utils
from ui.RemoteConnect_ui import Ui_RemoteConnect

WINDOW_SETTINGS_KEY = "remote_connect"


class RemoteConnectWindow(BaseDialog, Ui_RemoteConnect):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setupUi(self)
        self._consoles: list[dict] = []
        self._init_table()
        self._load_saved_settings()
        self.setup_triggers()
        self.refresh_all()

    def _init_table(self):
        header = self.tblConsoles.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)

    def setup_triggers(self):
        self.btnRefresh.clicked.connect(self.refresh_all)
        self.btnConnect.clicked.connect(self._on_connect_clicked)
        self.btnDisconnect.clicked.connect(self._on_disconnect_clicked)
        self.tblConsoles.itemSelectionChanged.connect(self._on_table_selection_changed)
        self.tblConsoles.cellDoubleClicked.connect(self._on_table_double_clicked)

    def _load_saved_settings(self):
        saved = user_config.get_window_settings(WINDOW_SETTINGS_KEY)
        host = saved.get("host", "127.0.0.1")
        port = saved.get("command_port", 0)
        self.iptHost.setText(str(host))
        try:
            self.spbCommandPort.setValue(int(port))
        except (TypeError, ValueError):
            self.spbCommandPort.setValue(0)

    def _save_settings(self):
        user_config.set_window_settings(WINDOW_SETTINGS_KEY, {
            "host": self.iptHost.text().strip(),
            "command_port": self.spbCommandPort.value(),
        })

    def refresh_all(self):
        self._refresh_connection_status()
        self._refresh_consoles()

    def _refresh_connection_status(self):
        status = profiler_utils.get_remote_connection_status()
        is_connected = bool(status.get("isConnected"))
        if is_connected:
            console = status.get("console") or {}
            name = console.get("name", "")
            host = console.get("host", "")
            platform = console.get("platform", "")
            detail = " / ".join(part for part in (name, platform, host) if part)
            self.lblConnectionStatus.setText(f"已连接：{detail}" if detail else "已连接")
            self.lblConnectionStatus.setStyleSheet("color: #2e7d32; font-weight: bold;")
        else:
            self.lblConnectionStatus.setText("未连接")
            self.lblConnectionStatus.setStyleSheet("")
        self.btnDisconnect.setEnabled(is_connected)

    def _refresh_consoles(self):
        self._consoles = profiler_utils.get_available_consoles()
        self.tblConsoles.setRowCount(len(self._consoles))
        for row, console in enumerate(self._consoles):
            name = str(console.get("name", ""))
            platform = str(console.get("platform", ""))
            host = str(console.get("host", ""))
            cmd_port = str(console.get("commandPort", ""))
            notif_port = str(console.get("notificationPort", ""))
            for col, text in enumerate((name, platform, host, cmd_port, notif_port)):
                item = QTableWidgetItem(text)
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, console)
                self.tblConsoles.setItem(row, col, item)

    def _on_table_selection_changed(self):
        row = self.tblConsoles.currentRow()
        if 0 <= row < len(self._consoles):
            console = self._consoles[row]
            host = console.get("host", "")
            if host:
                self.iptHost.setText(str(host))
            cmd_port = console.get("commandPort")
            if isinstance(cmd_port, int) and cmd_port > 0:
                self.spbCommandPort.setValue(cmd_port)

    def _on_table_double_clicked(self, row: int, _col: int):
        if 0 <= row < len(self._consoles):
            console = self._consoles[row]
            self._connect_to(
                host=str(console.get("host", "")),
                command_port=console.get("commandPort"),
                notification_port=console.get("notificationPort"),
                app_name=console.get("appName"),
            )

    def _on_connect_clicked(self):
        host = self.iptHost.text().strip()
        if not host:
            Logger().warning("请输入目标主机 IP 或主机名")
            return
        port = self.spbCommandPort.value()
        self._connect_to(host=host, command_port=port if port > 0 else None)

    def _connect_to(self, host: str, command_port: int = None,
                    notification_port: int = None, app_name: str = None):
        self._save_settings()
        ok = profiler_utils.connect_remote(
            host=host,
            command_port=command_port,
            notification_port=notification_port,
            app_name=app_name,
        )
        if not ok:
            Logger().error(f"连接远程 Profiler 失败：{host}")
        self._refresh_connection_status()

    def _on_disconnect_clicked(self):
        profiler_utils.disconnect_remote()
        self._refresh_connection_status()

    def closeEvent(self, event):
        self._save_settings()
        super().closeEvent(event)
