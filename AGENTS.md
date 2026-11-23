# AGENTS.md

## Repository Workflow

- This repository is Git-managed. Use Git commands for status and diffs; do not use Perforce commands here unless the user explicitly asks for a Perforce operation.
- Keep IDE/editor metadata out of version control. `.idea/` and `.cursor/` are intentionally ignored.
- Keep changes scoped to the user's request. Do not do broad cleanup or unrelated refactors while touching nearby files.
- Prefer existing project utilities, managers, and naming patterns over introducing new abstractions.

## Python Style

- Use straightforward, typed Python with clear function boundaries and explicit inputs/outputs.
- Prefer `pathlib` for new filesystem code unless the surrounding module already uses `os.path` or strings consistently.
- Use standard library functionality first, then existing project dependencies, before adding packages.
- Keep I/O, parsing, transformation, and reporting separated enough that core logic can be tested without files or network.
- Raise or handle specific exceptions at meaningful boundaries. Avoid broad `except` blocks unless they add context before re-raising or intentionally continue batch processing.
- Avoid hidden global state in utility code. Pass dependencies, paths, clients, and configuration explicitly unless an existing project singleton or runtime container is already the local pattern.
- Put explanatory comments above the code they describe. Keep comments sparse and focused on intent, edge cases, or compatibility constraints.
- Do not use module, class, or function docstrings as routine inline documentation. FastMCP tool descriptions belong in `@mcp.tool(description="...")`.
- Keep `def` signatures on one line when they fit within the project's current line length. When wrapping is needed, prefer balanced lines over one-argument-per-line wrapping.
- Use `Optional[T]` for nullable type annotations in files that already follow that style; avoid switching a file wholesale to `T | None` as an incidental change.
- For FastMCP-facing schemas, prefer plain `dict` where richer generic annotations have caused host schema parsing issues.
- Use `if value:` instead of `if value is not None:` only when falsey values do not have distinct meaning. Preserve explicit `is None` / `is not None` checks when `0`, `False`, `""`, or `[]` are valid values.
- Keep adjacent top-level functions separated by the spacing already used in the file. Do not reformat whole files just to normalize blank lines.

## WAAPI_Tools Architecture

- `libraries/waapi_client.py` is the low-level JSON/dict WAAPI client layer. Its inputs and outputs should remain dicts or primitive values.
- `libraries/utils/wwise/waapi_utils.py` is the Wwise object facade. It converts `WwiseObject` and `WwiseObjectType` to the dict/string values expected by `WAAPIClient`, then wraps dict results back into `WwiseObject`.
- Business code under `libraries/utils/wwise/*_utils.py`, `windows/`, `data/`, and table/UI flows should prefer `from libraries.utils.wwise import waapi_utils` and pass `WwiseObject` / `WwiseObjectType` values.
- Avoid calling `WAAPIClient` directly from business logic when an equivalent `waapi_utils` facade function exists.
- `waapi_mcp/` is allowed to call `WAAPIClient` directly for GUID/dict thin wrappers, or to call existing `libraries/utils/wwise/*_utils.py` functions when exposing higher-level operations.
- `libraries/` code is reused by other tools. Change it conservatively; if a change affects shared behavior, call out the impact and add focused verification.
- `libraries/` 只放跨项目通用能力；包含本工程业务规则、主窗口表格范围、窗口分析流程等逻辑的代码必须放在项目层（如 `windows/`、`table/`、`data/`），不要放进 `libraries/`。

## Wwise and Batch Operations

- For repeated or user-visible Wwise operations over many objects, use `libraries/multi_thread/batch_processor.py` or the existing batch helper pattern instead of running long WAAPI loops directly in UI handlers.
- Keep table/UI code and batch Wwise execution separated. UI code should gather inputs and wire callbacks; utility code should perform the operation.
- 批量处理细节规则见 `.agents/rules/batch-processing.md`：必须用 BatchProcessor 异步执行（带进度条），工作线程不碰 UI，结果在主线程回调里更新，禁止主界面卡死等待。
- When adding Wwise object operations, use project-provided constants, `WwiseObjectType`, generated IDs, and existing config helpers instead of duplicating string lookup logic.
- Preserve existing Wwise version checks through `libraries/utils/wwise/project_utils.py` when behavior differs across Wwise versions.

## UI 窗口开发

- 新增或修改 `windows/*_window.py` 时，界面布局必须先写在 `ui/<Name>.ui` 里，再用 pyuic 生成 `ui/<Name>_ui.py`（`pyside6-uic ui/<Name>.ui -o ui/<Name>_ui.py`），窗口类继承 `Ui_*` 并调用 `setupUi`；不要在窗口逻辑代码中手工添加控件/布局/菜单。调整已有窗口的布局同样只改 `.ui` 并重新生成，不要直接在逻辑代码里改 UI。
- 所有按钮 / action / 控件的信号绑定统一放在 `setup_triggers` 方法中（由 `__init__` 调用），不要在 `__init__` 或其它方法里散落绑定代码。
- 工具窗口不添加“关闭”按钮；关闭统一使用窗口标题栏关闭按钮或 Esc。
- 禁止在窗口内容区放置用于实时日志、进度或临时状态的行内 `QLabel`；固定说明、字段标签和结果汇总不在此限。实时状态统一使用窗口 `QStatusBar`：没有独立 `ProgressBar` 时可以在 StatusBar 显示进度；已有 `ProgressBar` 时不得把同一进度重复写入 StatusBar，临时日志应删除或只写 `Logger`。
- 所有文本筛选统一使用 `libraries/utils/text_filter.py` 的 `TextFilter`：`;` 分隔多个条件，`-` 前缀表示排除，`=` 前缀表示全字匹配；禁止在窗口里自行实现关键词拆分或匹配规则。
- 所有允许用户在界面设置的选项都必须持久化到 `user_config`，以窗口为节点（`window_settings.<window_key>`），开窗读取、关窗/变化时保存；详见 workflow 文件。
- 表格路径列、右键菜单、双击选中与列宽处理必须遵守下方「表格路径列与右键菜单（强制）」。
- 详细流程与约定见 `.agents/rules/ui-window-workflow.md`。
- `.ui` 控件 objectName 使用类型缩写前缀（`act`/`btn`/`cbb`/`cbx`/`lbl`/`rbn`/`ipt`/`pte`/`txe`/`spb`/`tbl`/`grp`/`mnu` 等，完整表见 workflow 文件），如 `btnSave`、`cbxTurboMode`。

## 表格路径列与右键菜单（强制）

所有显示 Wwise 对象路径的表格都必须遵守以下规则；新增或修改窗口时逐项检查，不要各写一套：

- 路径显示统一走 `path_utils.get_display_path`：`QTableWidget` 使用 `libraries/table_view/table_path_item.py` 的 `create_path_item(path)`，模型表格使用 `WwiseTableRowData.get_path_text` / `set_path_cell`。禁止直接 `QTableWidgetItem(obj.path)` 或其它方式显示原始长路径。
- 完整路径必须保留在单元格 Tooltip 和 `Qt.UserRole` 中；「复制路径」只能复制完整路径，不能复制缩写后的显示文本。
- 承载 Wwise 对象的表格行，右键菜单统一调用 `table/wwise_table_context_menu.py` 的 `add_common_object_actions`；双击选中统一用 `connect_double_click_select`。窗口只追加自己的专属动作，不要重复实现通用项。
- 新增只读结果表时，优先声明 `CellCapability` 列规格并通过 `libraries/table_view/table_context_menu.py` 的 `TableContextMenu` / `install_row_object_context` 接入右键与双击，不要在每个窗口重复实现复制、选中、预览、播放等通用动作。
- 同一列右键菜单只能出现一个“复制”项：路径列复制完整路径，名称列复制名称，其它文本列复制显示文本；不得再额外追加“复制名称/复制路径”等同义项。
- 若表格需要按列复制：路径列复制完整路径，名称列复制名称，其它列复制单元格文本。
- 名称列不要用 `ResizeToContents` 让长名称把路径/指标列挤出去；路径列用 `Stretch` 或 `Interactive`，必要时设置合理初始宽度。
- 提交前确认路径单元格、完整路径复制、右键菜单、双击选中、列宽五项均已接入公共实现。

## Logging

- Use `Logger()` from `libraries.utils.log_utils`.
- Use `Logger().info(...)` for user-visible operations, `Logger().debug(...)` for internal detail, and `Logger().error(...)` or existing exception logging for failures.

## Verification

- When tests exist for the touched area, run the focused tests. For broad Python changes, prefer `python -m pytest` if the environment has test dependencies installed.
- When no automated test fits, run the smallest import, syntax, or command-level check that validates the changed path, and report what was and was not verified.

## Codex Guidance Layout

- Durable repository instructions belong in this `AGENTS.md`; Codex reads it automatically at the start of each run or new session.
- Reusable task workflows belong under `.agents/skills/<skill-name>/SKILL.md`; Codex can invoke them explicitly or when the task matches the skill description.
- Additional repository rules live under `.agents/rules/*.md`（如 UI 窗口开发流程）；Codex 应在涉及相关代码时遵循其中约定。
- Do not use `.codex/rules/*.mdc` for coding style. Codex `rules/` files are command approval policy files, not Cursor-style code instruction files.

<!-- codemap:start -->
## Codemap MCP

**[Important!!!] Whether in the parent agent or in a subagent, always use codemap MCP tools instead of Grep/Read tools. Only fall back to Grep/Read when codemap is unavailable.**

### Tools

| Tool | Use case |
|------|----------|
| `search_code` | Fuzzy keyword or concept search (FTS + vector). For exact name lookup, use find_symbol. |
| `find_symbol` | Exact/prefix/suffix name lookup. Use when you know the symbol name. |
| `get_symbol_detail` | Get a symbol's location, signature, docs, and body. |
| `get_call_chain` | Trace upstream callers and/or downstream callees. |
| `get_type_hierarchy` | Class/interface parent and child hierarchy. |
| `get_dependencies` | Find all symbols that reference a given symbol. |
| `get_graph_stats` | Graph statistics: file/symbol/edge counts. |
| `search_knowledge` | Business rules and architecture docs from codeindex. |
| `run_native_query` | Discover engine/schema, then run native SQL (SQLite) or Cypher (LadybugDB). Count/aggregate structural queries: "how many functions in X?", "which class has most methods?", duplicate names, cross-cutting analysis. |


**Name resolution:** Pass `symbol_name` — simple name (`parse_config`) or qualified (`ClassName.method`). No module prefix needed. `ClassName:method` (Lua) and `ClassName::method` (C++/Rust) forms resolve automatically. **Symbol ID:** `filepath:kind:scopedName` (e.g. `player.py:method:Player.attack`, `models.py:class:Outer.Inner`)

**Slash commands:** `/codemap-exploring`, `/codemap-debugging`, `/codemap-impact-analysis`

### Rules

- **After `get_symbol_detail`: edit immediately.** Do NOT re-Read the same file.
- **Use `search_code` first**, not broad `find_symbol` prefix queries.
- **Use batch queries:** `search_code({matches: ["A", "B"]})`, `find_symbol({symbol_name: ["X", "Y"]})`.
- **For obvious single-file bugs: skip codemap.** Error → Read → Edit.
- **Counting or aggregation questions** (how many, which has most, rank by): use `run_native_query`, NOT read/grep. First discover engine and schema with run_native_query action=schema.
- **Framework call gaps:** use `codemap-rule-authoring` for evidenced event/dispatch/routing conventions; validate the rule and inferred calls.
- **If a subagent is needed, use `general`, not `explore`** (`explore` does not support MCP and cannot call codemap tools).

<!-- codemap:end -->
