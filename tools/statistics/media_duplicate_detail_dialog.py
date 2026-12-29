from libraries.base_dialog import BaseDialog
from dataclasses import dataclass
from pathlib import Path

import clipboard
import soundfile
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QMenu, QMessageBox, QStyle, QTableWidgetItem, QWidget

from libraries.multi_thread import batch_processor
from libraries.table_view.table_path_item import create_path_item, full_path_from_item
from libraries.utils.log_utils import Logger
from libraries.utils.wwise import (
    audio_source_utils, event_utils, transport_utils, waapi_utils, wem_utils,
)
from objects.wwise_object import WwiseObject, WwiseObjectType
from ui.MediaDuplicateDetail_ui import Ui_MediaDuplicateDetail
from windows.audio_preview_dialog import AudioPreviewDialog
from tools.statistics.media_duplicate_detail_tool import (
    POST_EVENT_SOURCE_PLACEHOLDER,
    MediaDuplicateDetailDataMixin,
    ReferenceFixTask,
)


READ_ONLY_FLAGS = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
REFERENCE_UNDO_GROUP = "媒体查重参考处理"




# 同源 wem 明细：打开时才逐个读取 wem 头，避免主分析阶段扫描大量文件
class MediaDuplicateDetailDialog(MediaDuplicateDetailDataMixin, BaseDialog, Ui_MediaDuplicateDetail):

    def __init__(
        self,
        group,
        search_dirs: list[str | Path],
        platform: str = "",
        original_audio_path: str | Path = None,
        cause=None,
        parent: QWidget = None,
    ):
        super().__init__(parent)
        self.setupUi(self)
        self._group = group
        self._search_dirs = [Path(path) for path in search_dirs]
        self._row_event_names: dict[int, list[str]] = {}
        self._row_sources: dict[int, dict] = {}
        self._row_conversions: dict[int, object] = {}
        self._event_source_info: dict[str, list[dict]] = {}
        self._event_post_event: dict[str, bool] = {}
        self._name_objects: dict[str, list] = {}
        self._name_kind: dict[str, str] = {}
        self._cause = cause
        self._trims_loaded = False
        self._transport_id = -1
        self._reference_tasks: list[ReferenceFixTask] = []
        self._reference_failed = False
        self._reference_changed = False
        self.setup_triggers()
        self.configure_cause_columns()
        self.lblTitle.setText(f"原始音频：{group.original_path}")

        event_names = group.event_names
        if waapi_utils.is_connected():
            self._event_source_info = self.load_event_source_info(event_names)
            self._trims_loaded = True

        total_size = 0
        missing_count = 0
        wem_cache: dict[str, tuple] = {}
        for (file_info, event_name, source_name, source_id, source_path, owner_path,
             conversion_name, conversion_object, edit_pairs,
             is_looping) in self.build_detail_rows(event_names):
            info = None
            wem_path = None
            size_text = "-"
            if file_info is not None:
                cache_key = file_info.wem_id.casefold()
                if cache_key not in wem_cache:
                    resolved_path = self.resolve_wem_path(file_info.packed_path)
                    resolved_info = wem_utils.read_wem_info(resolved_path)
                    if resolved_info.size_bytes is None:
                        resolved_size_text = "未找到"
                        missing_count += 1
                    else:
                        resolved_size_text = wem_utils.format_file_size(resolved_info.size_bytes)
                        total_size += resolved_info.size_bytes
                    wem_cache[cache_key] = (resolved_info, resolved_path, resolved_size_text)
                info, wem_path, size_text = wem_cache[cache_key]
            self.append_detail_row(
                file_info, info, wem_path, size_text, event_name,
                source_name, source_id, source_path, owner_path,
                conversion_name, conversion_object, edit_pairs, is_looping,
            )

        original_size_text = self.original_audio_size_text(original_audio_path)
        original_duration_text = self.original_audio_duration_text(original_audio_path)
        summary = (
            f"平台：{platform or '未知'}；同源 wem {len(group.files)} 个；"
            f"引用 Event/SoundBank {len(event_names)} 个；"
            f"原始 wav 大小：{original_size_text}（时长 {original_duration_text}）；"
            f"合计 wem 大小：{wem_utils.format_file_size(total_size)}"
        )
        if missing_count:
            summary += f"；未找到 {missing_count} 个文件"
        if not self._trims_loaded:
            summary += "；Wwise 未连接，Audio Source 属性未读取"
        self.lblSummary.setText(summary)
        self.adjust_columns_and_window()
        Logger().info(
            f"打开媒体查重详情：{group.original_path}，"
            f"{len(group.files)} 个 wem，{len(event_names)} 个 Event/SoundBank"
        )

    def setup_triggers(self):
        self.tblWemDetails.customContextMenuRequested.connect(self.show_context_menu)
        self.tblWemDetails.itemDoubleClicked.connect(self.on_item_double_clicked)

    # 只显示与当前重复原因相关的列；多原因取并集
    def configure_cause_columns(self):
        if self._cause is None:
            return
        parts = set(self._cause.kind.split("+"))
        visible = {
            3: "conversion" in parts,
            4: "conversion" in parts,
            5: "conversion" in parts,
            8: "loop_flag" in parts,
            9: "edit" in parts,
            10: "edit" in parts,
            11: "fade" in parts,
            12: "fade" in parts,
            13: "loop_region" in parts,
            14: "loop_region" in parts,
            15: "loop_override" in parts,
            16: "render" in parts,
        }
        for column, show in visible.items():
            self.tblWemDetails.setColumnHidden(column, not show)

    def set_text_cell(self, row: int, column: int, text: str, tooltip: str = ""):
        item = QTableWidgetItem(text)
        item.setFlags(READ_ONLY_FLAGS)
        item.setToolTip(tooltip)
        self.tblWemDetails.setItem(row, column, item)

    def adjust_columns_and_window(self):
        self.tblWemDetails.horizontalHeader().setStretchLastSection(False)
        metrics = self.tblWemDetails.fontMetrics()
        widths = {}
        for column in range(self.tblWemDetails.columnCount()):
            if self.tblWemDetails.isColumnHidden(column):
                continue
            header_item = self.tblWemDetails.horizontalHeaderItem(column)
            header_text = header_item.text() if header_item else ""
            width = metrics.horizontalAdvance(header_text) + 24
            for row in range(self.tblWemDetails.rowCount()):
                item = self.tblWemDetails.item(row, column)
                if item is None:
                    continue
                for text_line in item.text().splitlines() or [""]:
                    width = max(width, metrics.horizontalAdvance(text_line) + 24)
            widths[column] = width

        for column, width in widths.items():
            self.tblWemDetails.setColumnWidth(column, width)

        margins = self.layout().contentsMargins()
        scrollbar_width = self.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)
        extra_width = (
            self.tblWemDetails.frameWidth() * 2
            + scrollbar_width
            + margins.left()
            + margins.right()
            + 12
        )
        target_width = sum(widths.values()) + extra_width
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            target_width = min(target_width, int(screen.availableGeometry().width() * 0.95))
        self.resize(max(self.minimumWidth(), target_width), self.height())

    def append_detail_row(
        self,
        file_info,
        info: wem_utils.WemInfo | None,
        wem_path: Path | None,
        size_text: str,
        event_name: str | None,
        source_name: str | None,
        source_id: str | None,
        source_path: str | None,
        owner_path: str | None,
        conversion_name: str | None,
        conversion_object,
        edit_pairs: list[tuple],
        is_looping: bool,
    ):
        row = self.tblWemDetails.rowCount()
        self.tblWemDetails.insertRow(row)
        self._row_event_names[row] = [event_name] if event_name else []
        edit = self.resolved_edit(file_info, edit_pairs)
        (
            trim_begin, trim_end, fade_in, fade_out,
            loop_begin, loop_end, override_wav_loop,
        ) = edit if edit else (None, None, None, None, None, None, None)
        if not self._trims_loaded and file_info is not None and self._cause is not None:
            is_looping = self._cause.looping_by_media.get(
                file_info.wem_id.casefold(), is_looping
            )
        render_text = self.resolved_render_text(file_info)
        self._row_sources[row] = {
            "name": source_name,
            "id": source_id,
            "path": source_path,
            "owner_path": owner_path,
            "wem_id": file_info.wem_id if file_info is not None else "",
            "trim_begin": trim_begin,
            "trim_end": trim_end,
            "fade_in": fade_in,
            "fade_out": fade_out,
            "loop_begin": loop_begin,
            "loop_end": loop_end,
            "override_wav_loop": override_wav_loop,
            "is_looping": is_looping,
            "render_text": render_text,
        }
        self._row_conversions[row] = conversion_object
        wem_text = file_info.packed_path if file_info is not None else "-"
        wem_tooltip = str(wem_path) if wem_path is not None else ""
        self.set_text_cell(row, 0, wem_text, wem_tooltip)
        display_event_name = event_name or "-"
        event_tooltip = ""
        if event_name:
            kind = self._name_kind.get(event_name)
            if kind == "soundbank":
                display_event_name = f"{event_name}（SoundBank）"
                event_tooltip = f"Wwise SoundBank：{event_name}"
            elif kind == "event":
                event_tooltip = f"Wwise Event：{event_name}"
            elif kind == "missing":
                event_tooltip = f"Wwise 中未找到：{event_name}"
        self.set_text_cell(row, 1, display_event_name, event_tooltip)
        if owner_path:
            owner_item = create_path_item(owner_path)
            owner_item.setFlags(READ_ONLY_FLAGS)
            self.tblWemDetails.setItem(row, 2, owner_item)
        else:
            self.set_text_cell(row, 2, source_name or "-")
        self.set_text_cell(row, 3, self.resolved_conversion_name(file_info, conversion_name))
        self.set_text_cell(row, 4, info.codec if info is not None else "-")
        sample_rate = f"{info.sample_rate} Hz" if info is not None and info.sample_rate else "-"
        self.set_text_cell(row, 5, sample_rate)
        duration = wem_utils.format_duration(info.duration_seconds) if info is not None else "-"
        self.set_text_cell(row, 6, duration)
        self.set_text_cell(row, 7, size_text, wem_tooltip)
        self.set_text_cell(row, 8, "True" if is_looping else "False")
        loop_tooltip = (
            f"OverrideWavLoop={override_wav_loop}"
            if override_wav_loop is not None else ""
        )
        self.set_text_cell(row, 9, self.format_edit_value(trim_begin))
        self.set_text_cell(row, 10, self.format_edit_value(trim_end))
        self.set_text_cell(row, 11, self.format_edit_value(fade_in))
        self.set_text_cell(row, 12, self.format_edit_value(fade_out))
        self.set_text_cell(row, 13, self.format_edit_value(loop_begin), loop_tooltip)
        self.set_text_cell(row, 14, self.format_edit_value(loop_end), loop_tooltip)
        if override_wav_loop is None:
            override_text = "-"
        else:
            override_text = "True" if override_wav_loop else "False"
        self.set_text_cell(row, 15, override_text, loop_tooltip)
        self.set_text_cell(row, 16, render_text)







        if item is None:
            return
        row = item.row()
        menu = QMenu(self)
        if item.column() == 1:
            event_names = self._row_event_names.get(row, [])
            if event_names:
                menu.addAction("复制", lambda: self.copy_event_names(row))
                menu.addAction("选中", lambda: self.select_events(row))
                if self.row_has_events(row):
                    menu.addAction("WAAPI播放", lambda: self.play_event_in_wwise(row))
                if self._transport_id != -1:
                    menu.addAction("停止", self.stop_event_in_wwise)
        elif item.column() == 2:
            menu.addAction("复制", lambda: self.copy_source_path(row))
            source = self._row_sources.get(row, {})
            if source.get("name") != POST_EVENT_SOURCE_PLACEHOLDER:
                menu.addAction("在Wwise中选中", lambda: self.select_source(row))
                menu.addAction("音频预览", lambda: self.preview_source_audio(row))
        elif item.column() == 3:
            if item.text():
                menu.addAction("复制", lambda: clipboard.copy(item.text()))
            menu.addAction("在Wwise中选中", lambda: self.select_conversion(row))
        elif item.text():
            menu.addAction("复制", lambda: clipboard.copy(item.text()))
        if menu.actions():
            menu.addSeparator()
        reference_action = menu.addAction(
            "以本条为参考处理",
            lambda: self.process_from_reference(row),
        )
        reference_action.setEnabled(self.can_use_reference(row))
        menu.exec(self.tblWemDetails.viewport().mapToGlobal(position))

    def row_has_events(self, row: int) -> bool:
        return any(
            self._name_kind.get(name) == "event"
            for name in self._row_event_names.get(row, [])
        )

    def can_use_reference(self, row: int) -> bool:
        if not waapi_utils.is_connected() or self._cause is None:
            return False
        if not self.has_reference_settings():
            return False
        source = self._row_sources.get(row, {})
        if not source.get("id") or source.get("name") == POST_EVENT_SOURCE_PLACEHOLDER:
            return False
        return self.has_reference_targets(row)

    def has_reference_settings(self) -> bool:
        return any((
            not self.tblWemDetails.isColumnHidden(3),
            not self.tblWemDetails.isColumnHidden(8),
            not self.tblWemDetails.isColumnHidden(9),
            not self.tblWemDetails.isColumnHidden(10),
            not self.tblWemDetails.isColumnHidden(11),
            not self.tblWemDetails.isColumnHidden(12),
            not self.tblWemDetails.isColumnHidden(13),
            not self.tblWemDetails.isColumnHidden(14),
            not self.tblWemDetails.isColumnHidden(15),
            not self.tblWemDetails.isColumnHidden(16),
        ))

    def has_reference_targets(self, row: int) -> bool:
        reference = self._row_sources.get(row, {})
        reference_wem = str(reference.get("wem_id") or "")
        for other_row, other in self._row_sources.items():
            if other_row == row:
                continue
            if not other.get("id") or other.get("name") == POST_EVENT_SOURCE_PLACEHOLDER:
                continue
            if reference_wem and str(other.get("wem_id") or "") == reference_wem:
                continue
            return True
        return False

    def process_from_reference(self, reference_row: int):
        if not waapi_utils.is_connected():
            QMessageBox.warning(self, "参考处理", "Wwise 未连接，无法执行参考处理。")
            return
        if batch_processor.is_busy():
            QMessageBox.warning(self, "参考处理", batch_processor.busy_message("参考处理"))
            return
        reference = self._row_sources.get(reference_row, {})
        if not reference.get("id"):
            QMessageBox.information(self, "参考处理", "当前行没有可用的 Audio Source。")
            return

        settings = {
            "conversion_object": self.resolve_conversion_object(reference_row),
            "conversion_name": self.cell_text(reference_row, 3),
            "trim_begin": reference.get("trim_begin"),
            "trim_end": reference.get("trim_end"),
            "fade_in": reference.get("fade_in"),
            "fade_out": reference.get("fade_out"),
            "loop_begin": reference.get("loop_begin"),
            "loop_end": reference.get("loop_end"),
            "override_wav_loop": reference.get("override_wav_loop"),
            "is_looping": reference.get("is_looping"),
            "render_text": reference.get("render_text") or "-",
            "render_on": bool(
                reference.get("render_text")
                and reference.get("render_text") != "-"
            ),
        }
        copy_conversion = not self.tblWemDetails.isColumnHidden(3)
        copy_edit = (
            not self.tblWemDetails.isColumnHidden(9)
            or not self.tblWemDetails.isColumnHidden(10)
        )
        copy_fade = (
            not self.tblWemDetails.isColumnHidden(11)
            or not self.tblWemDetails.isColumnHidden(12)
        )
        copy_loop_flag = not self.tblWemDetails.isColumnHidden(8)
        copy_loop_region = (
            not self.tblWemDetails.isColumnHidden(13)
            or not self.tblWemDetails.isColumnHidden(14)
        )
        copy_loop_override = not self.tblWemDetails.isColumnHidden(15)
        copy_render = not self.tblWemDetails.isColumnHidden(16)
        if not any((
            copy_conversion, copy_edit, copy_fade,
            copy_loop_flag, copy_loop_region, copy_loop_override,
            copy_render,
        )):
            QMessageBox.information(
                self, "参考处理", "当前重复原因没有可参考复制的设置。"
            )
            return
        setting_labels = []
        if copy_conversion:
            setting_labels.append("压缩设置")
        if copy_edit:
            setting_labels.append("样本剪辑")
        if copy_fade:
            setting_labels.append("淡入淡出")
        if copy_loop_flag:
            setting_labels.append("Sound循环")
        skip_loop_region = (
            copy_loop_override and reference.get("override_wav_loop") is True
        )
        if copy_loop_region and not skip_loop_region:
            setting_labels.append("Loop区间")
        if copy_loop_override:
            setting_labels.append("覆盖WAV循环")
        if copy_render:
            setting_labels.append("效果器渲染")

        tasks = self.build_reference_tasks(
            reference_row, settings,
            copy_conversion, copy_edit, copy_fade,
            copy_loop_flag, copy_loop_region, copy_loop_override,
            copy_render,
        )
        if not tasks:
            QMessageBox.information(
                self, "参考处理",
                "没有其他使用不同 wem 的 Audio Source 可处理。",
            )
            return

        reference_name = str(reference.get("name") or "-")
        reply = QMessageBox.question(
            self,
            "参考处理",
            f"以「{reference_name}」为参考，修改 {len(tasks)} 个其他 Audio Source 的"
            f"{'、'.join(setting_labels)}？\n\n"
            "所有修改会合并为一个撤销组。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._reference_tasks = tasks
        self._reference_failed = False
        self._reference_changed = False
        started = batch_processor.create_async(
            tasks,
            self.process_reference_task,
            "媒体查重参考处理",
            on_finished=self.on_reference_finished,
            on_interrupted=self.on_reference_interrupted,
            on_item_processed=self.on_reference_item_processed,
            progress_text_func=lambda index, task: f"参考处理：{task.source_name}",
            undo_group=REFERENCE_UNDO_GROUP,
        )
        if not started:
            QMessageBox.warning(self, "参考处理", batch_processor.busy_message("参考处理"))
            return
        Logger().info(
            f"开始媒体查重参考处理：{self._group.original_path}，"
            f"参考 {reference_name}，目标 {len(tasks)} 个 Audio Source"
        )

    def cell_text(self, row: int, column: int) -> str:
        item = self.tblWemDetails.item(row, column)
        return item.text() if item is not None else ""




    def on_reference_item_processed(self, payload):
        _index, task = payload
        if not task.success:
            self._reference_failed = True
        if task.changed:
            self._reference_changed = True
        if not task.success:
            return
        for row in task.target_rows:
            self.apply_reference_display(row, task)

    def apply_reference_display(self, row: int, task: ReferenceFixTask):
        source = self._row_sources.get(row, {})
        settings = task.settings
        if task.copy_conversion:
            self._row_conversions[row] = settings.get("conversion_object")
            self.set_text_cell(row, 3, str(settings.get("conversion_name") or "-"))
        if task.copy_edit:
            source["trim_begin"] = settings.get("trim_begin")
            source["trim_end"] = settings.get("trim_end")
            self.set_text_cell(row, 9, self.format_edit_value(settings.get("trim_begin")))
            self.set_text_cell(row, 10, self.format_edit_value(settings.get("trim_end")))
        if task.copy_fade:
            source["fade_in"] = settings.get("fade_in")
            source["fade_out"] = settings.get("fade_out")
            self.set_text_cell(row, 11, self.format_edit_value(settings.get("fade_in")))
            self.set_text_cell(row, 12, self.format_edit_value(settings.get("fade_out")))
        if task.copy_loop_flag:
            source["is_looping"] = settings.get("is_looping")
            self.set_text_cell(
                row, 8, "True" if settings.get("is_looping") else "False"
            )
        skip_loop_region = (
            task.copy_loop_override
            and settings.get("override_wav_loop") is True
        )
        if task.copy_loop_region and not skip_loop_region:
            source["loop_begin"] = settings.get("loop_begin")
            source["loop_end"] = settings.get("loop_end")
            tooltip = f"OverrideWavLoop={settings.get('override_wav_loop')}"
            self.set_text_cell(row, 13, self.format_edit_value(settings.get("loop_begin")), tooltip)
            self.set_text_cell(row, 14, self.format_edit_value(settings.get("loop_end")), tooltip)
        if task.copy_loop_override:
            source["override_wav_loop"] = settings.get("override_wav_loop")
            override_value = settings.get("override_wav_loop")
            override_text = (
                "-" if override_value is None
                else "True" if override_value else "False"
            )
            self.set_text_cell(
                row, 15, override_text,
                f"OverrideWavLoop={settings.get('override_wav_loop')}",
            )
        if task.copy_render:
            source["render_text"] = settings.get("render_text") or "-"
            self.set_text_cell(row, 16, source["render_text"])

    def on_reference_finished(self):
        if self._reference_failed:
            message = "参考处理完成，但有部分对象处理失败，请查看日志。"
            mark = getattr(self.parent(), "mark_group_failed", None)
            if callable(mark):
                mark(self._group.original_path)
        else:
            message = f"参考处理完成，共处理 {len(self._reference_tasks)} 个 Audio Source。"
            if self._reference_changed:
                mark = getattr(self.parent(), "mark_group_processed", None)
                if callable(mark):
                    mark(self._group.original_path)
        message += "\n\nwem 路径、格式和大小等结果可能已变化，请重新打开详情或重新解析刷新。"
        Logger().info(
            f"媒体查重参考处理结束：{self._group.original_path}，"
            f"{len(self._reference_tasks)} 个 Audio Source"
        )
        self._reference_tasks = []
        self._reference_failed = False
        self._reference_changed = False
        QMessageBox.information(self, "参考处理", message)

    def on_reference_interrupted(self):
        mark = getattr(self.parent(), "mark_group_failed", None)
        if callable(mark):
            mark(self._group.original_path)
        self._reference_tasks = []
        self._reference_failed = False
        self._reference_changed = False
        Logger().warning("媒体查重参考处理中断")
        QMessageBox.warning(self, "参考处理", "参考处理中断，部分对象可能已修改。")

    def on_item_double_clicked(self, item: QTableWidgetItem):
        if item.column() == 1:
            self.select_events(item.row())
        elif item.column() == 2:
            self.select_source(item.row())
        elif item.column() == 3:
            self.select_conversion(item.row())

    def copy_source_path(self, row: int):
        item = self.tblWemDetails.item(row, 2)
        path = full_path_from_item(item)
        if not path or path == "-":
            source = self._row_sources.get(row, {})
            path = str(source.get("owner_path") or source.get("name") or "")
        if not path:
            return
        clipboard.copy(path)
        Logger().info(f"已复制 Sound 路径：{path}")

    def select_source(self, row: int):
        if not waapi_utils.is_connected():
            QMessageBox.warning(self, "选中 Audio Source", "Wwise 未连接，无法选中 Audio Source。")
            return
        source = self._row_sources.get(row, {})
        if source.get("name") == POST_EVENT_SOURCE_PLACEHOLDER:
            return
        source_id = source.get("id")
        obj = (
            waapi_utils.get_full_info_from_obj_id(source_id)
            if source_id else None
        )
        if obj is None or not obj.is_valid:
            name = source.get("name")
            obj = (
                waapi_utils.find_object_by_name_and_type(name, WwiseObjectType.AudioSource)
                if name and name != "-" else None
            )
        if obj is None or not obj.is_valid:
            QMessageBox.warning(self, "选中 Audio Source", "在 Wwise 中未找到对应的 Audio Source。")
            return
        if waapi_utils.select_objects_in_wwise([obj]):
            Logger().info(f"已在 Wwise 中选中 Audio Source：{obj.name}")
        else:
            Logger().error(f"在 Wwise 中选中 Audio Source 失败：{obj.name}")

    def select_conversion(self, row: int):
        if not waapi_utils.is_connected():
            QMessageBox.warning(self, "选中 Conversion", "Wwise 未连接，无法选中 Conversion。")
            return
        conversion = self.resolve_conversion_object(row)
        if conversion is None or not conversion.is_valid:
            QMessageBox.warning(self, "选中 Conversion", "在 Wwise 中未找到对应的 Conversion。")
            return
        if waapi_utils.select_objects_in_wwise([conversion]):
            Logger().info(f"已在 Wwise 中选中 Conversion：{conversion.name}")
        else:
            Logger().error(f"在 Wwise 中选中 Conversion 失败：{conversion.name}")

    def resolve_conversion_object(self, row: int):
        value = self._row_conversions.get(row)
        if isinstance(value, WwiseObject):
            return value if value.is_valid else None
        if isinstance(value, list):
            value = value[0] if value else None
        if isinstance(value, dict):
            object_id = value.get("id")
            if object_id:
                obj = waapi_utils.get_full_info_from_obj_id(object_id)
                if obj and obj.is_valid:
                    return obj
            path = value.get("path")
            if path:
                obj = waapi_utils.find_object_by_path(path)
                if obj and obj.is_valid:
                    return obj
            name = value.get("name")
        elif isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("{") and stripped.endswith("}"):
                obj = waapi_utils.get_full_info_from_obj_id(stripped)
                if obj and obj.is_valid:
                    return obj
            name = stripped
        else:
            name = ""
        if not name:
            item = self.tblWemDetails.item(row, 3)
            name = item.text() if item is not None else ""
        if not name or name == "-":
            return None
        return waapi_utils.find_object_by_name_and_type(name, WwiseObjectType.Conversion)

    def preview_source_audio(self, row: int):
        source = self._row_sources.get(row, {})
        if source.get("name") == POST_EVENT_SOURCE_PLACEHOLDER:
            return
        source_path = source.get("path")
        if not source_path or not Path(source_path).is_file():
            QMessageBox.warning(self, "音频预览", f"未找到 Audio Source 文件：\n{source_path or '-'}")
            return
        trim_begin = source.get("trim_begin")
        trim_end = source.get("trim_end")
        AudioPreviewDialog(
            source_path,
            self,
            trim_begin_seconds=trim_begin if trim_begin is not None and trim_begin >= 0 else None,
            trim_end_seconds=trim_end if trim_end is not None and trim_end >= 0 else None,
        ).show()

    def play_event_in_wwise(self, row: int):
        event_names = self._row_event_names.get(row, [])
        if not event_names:
            return
        if not waapi_utils.is_connected():
            QMessageBox.warning(self, "WAAPI 播放", "Wwise 未连接，无法播放。")
            return
        events = self.find_events(event_names)
        if not events:
            QMessageBox.warning(
                self,
                "WAAPI 播放",
                "在 Wwise 中未找到对应的 Event：\n" + "\n".join(event_names),
            )
            return
        self.stop_event_in_wwise()
        event = events[0]
        self._transport_id = transport_utils.play_sound(event)
        if self._transport_id == -1:
            Logger().error(f"Wwise 播放失败：{event.name}")
            return
        Logger().info(f"正在通过 Wwise 播放：{event.name}")

    def stop_event_in_wwise(self):
        if self._transport_id == -1:
            return
        transport_utils.stop_sound(self._transport_id)
        self._transport_id = -1

    def copy_event_names(self, row: int):
        event_names = self._row_event_names.get(row, [])
        if not event_names:
            return
        clipboard.copy("\n".join(event_names))
        Logger().info(f"已复制 Event/SoundBank 名称：{'; '.join(event_names)}")

    def select_events(self, row: int):
        event_names = self._row_event_names.get(row, [])
        if not event_names:
            return
        if not waapi_utils.is_connected():
            QMessageBox.warning(self, "选中 Event/SoundBank", "Wwise 未连接，无法选中 Event 或 SoundBank。")
            return
        objects = self.find_named_objects(event_names)
        if not objects:
            QMessageBox.warning(
                self,
                "选中 Event/SoundBank",
                "在 Wwise 中未找到对应的 Event 或 SoundBank：\n" + "\n".join(event_names),
            )
            return
        if waapi_utils.select_objects_in_wwise(objects):
            Logger().info(f"已在 Wwise 中选中 {len(objects)} 个 Event/SoundBank")
        else:
            Logger().error("在 Wwise 中选中 Event/SoundBank 失败")

    def closeEvent(self, event):
        self.stop_event_in_wwise()
        super().closeEvent(event)
