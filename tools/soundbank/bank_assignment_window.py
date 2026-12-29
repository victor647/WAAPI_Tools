from libraries.base_dialog import BaseDialog

from libraries.utils.wwise import waapi_utils
from tools.soundbank import bank_assignment_tool
from PySide6.QtWidgets import QMessageBox, QTableWidgetItem

from ui.BankAssignmentMatrix_ui import Ui_BankAssignmentMatrix


# 资源和Bank矩阵分配
class BankAssignmentMatrix(BaseDialog, Ui_BankAssignmentMatrix):

    def __init__(self, main_window):
        super().__init__()
        self.setupUi(self)
        self.permutations = []
        self.setup_triggers()
        self.__mainWindow = main_window

    def setup_triggers(self):
        self.btnFillWithChildren.clicked.connect(self.get_children_from_selection)
        self.btnAddRow.clicked.connect(lambda: self.tblMatrix.setRowCount(self.tblMatrix.rowCount() + 1))
        self.btnRemoveRow.clicked.connect(lambda: self.tblMatrix.setRowCount(self.tblMatrix.rowCount() - 1))
        self.btnAddColumn.clicked.connect(lambda: self.tblMatrix.setColumnCount(self.tblMatrix.columnCount() + 1))
        self.btnRemoveColumn.clicked.connect(lambda: self.tblMatrix.setColumnCount(self.tblMatrix.columnCount() - 1))
        self.btnCreateBanks.clicked.connect(self.create_banks_by_matrix)
        self.btnAssignMedia.clicked.connect(self.assign_media_to_banks)

    # 从选中对象名称中提取各层级的节点信息填充列表（数据逻辑在 bank_assignment_tool）
    def get_children_from_selection(self):
        result = bank_assignment_tool.matrix_from_selection()
        if result.get('error'):
            QMessageBox.warning(self, 'SoundBank自动分配工具', result['error'])
        matrix = result.get('matrix') or []
        if not matrix:
            return
        self.tblMatrix.setRowCount(0)
        self.tblMatrix.setColumnCount(len(matrix[0]))
        self.tblMatrix.setRowCount(len(matrix))
        for row, values in enumerate(matrix):
            for column, value in enumerate(values):
                if value:
                    self.tblMatrix.setItem(row, column, QTableWidgetItem(value))

    # 把表格里的矩阵读成二维列表（GUI 层只负责界面，矩阵计算走 project_tools）
    def matrix_from_table(self) -> list:
        matrix = []
        for row in range(self.tblMatrix.rowCount()):
            values = []
            for column in range(self.tblMatrix.columnCount()):
                item = self.tblMatrix.item(row, column)
                values.append(item.text() if item is not None else "")
            matrix.append(values)
        return matrix

    # 获取所有Bank名称排列组合
    def get_permutations(self):
        self.permutations = bank_assignment_tool.matrix_permutations(self.matrix_from_table())

    # 根据矩阵内容创建Bank
    def create_banks_by_matrix(self):
        waapi_utils.begin_undo_group('Bank矩阵批处理')
        try:
            bank_assignment_tool.bank_matrix_create_banks(self.matrix_from_table())
        finally:
            waapi_utils.end_undo_group('Bank矩阵批处理')

    # 把所有对象添加到选中的bank中（只含media）
    def assign_media_to_banks(self):
        if hasattr(self.__mainWindow, "get_visible_objects"):
            target_objects = self.__mainWindow.get_visible_objects()
        else:
            target_objects = self.__mainWindow.activeObjects
        waapi_utils.begin_undo_group('Assign Bank Media')
        try:
            bank_assignment_tool.bank_matrix_assign_media(
                [obj.id for obj in target_objects], self.matrix_from_table(), apply=True)
        finally:
            waapi_utils.end_undo_group('Assign Bank Media')
