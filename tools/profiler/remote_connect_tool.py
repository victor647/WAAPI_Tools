"""远程 Profiler 连接窗口的无 Qt 数据层：控制台列表/连接状态/连接与断开（GUI 窗口与 MCP 共用）。"""
from __future__ import annotations

from data import user_config
from libraries.utils.wwise import profiler_utils

WINDOW_SETTINGS_KEY = "remote_connect"
DEFAULT_HOST = "127.0.0.1"


def load_saved_settings() -> dict:
    saved = user_config.get_window_settings(WINDOW_SETTINGS_KEY)
    host = saved.get("host", DEFAULT_HOST)
    port = saved.get("command_port", 0)
    try:
        port = int(port)
    except (TypeError, ValueError):
        port = 0
    return {"host": str(host), "command_port": port}


def save_settings(host: str, command_port: int) -> None:
    user_config.set_window_settings(WINDOW_SETTINGS_KEY, {
        "host": host, "command_port": command_port,
    })


def get_status() -> dict:
    return profiler_utils.get_remote_connection_status()


def get_consoles() -> list:
    return profiler_utils.get_available_consoles()


def connect(host: str, command_port=None, notification_port=None, app_name=None) -> bool:
    return profiler_utils.connect_remote(
        host=host, command_port=command_port,
        notification_port=notification_port, app_name=app_name)


def disconnect() -> bool:
    return profiler_utils.disconnect_remote()
