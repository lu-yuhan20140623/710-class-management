# 变更记录

记录每次代码改动的版本号与内容。

**约定**

- 每次修改代码都必须在本文件追加一条，写清「改了什么」和「当前版本号」。
- 若本次还未制定新的版本号，条目版本写成「最新版本号-buildN」，例如 `4.1.0-build1`、`4.1.0-build2`。
- 版本号与程序内保持一致：[core/version.py](core/version.py) 的 `VERSION`、`update/latest.json` 的 `version`、本文条目三者必须同步。

---

## 引擎 4.1.0 / Kotlin 渲染 4.1.0.1 — 2027-01-02

桌面 Kotlin 端与 Python 端功能对齐（第一阶段全量对齐：核心业务、设置、角色端、插件中心）。引擎版本不变（4.1.0），本次递增 Kotlin 桌面端渲染版本至 4.1.0.1；`core/version.py` 与 `update/latest.json` 的引擎版本不变。

- **主题个性化**：`Theme.kt` 支持浅色/深色双主题与实时切换（切换时遍历已打开窗口做颜色映射）；新增 `Prefs.kt`，`settings.json → personalization` 字段、默认值与非法值钳制与 Python `core/prefs.py` 完全一致（theme.follow_system/mode、schedule.auto_fit/cell_w/cell_h/nav、long_text.mode）；设置页新增「个性化」页签，课表表格按固定宽高/自动适应应用设置；「跟随系统」读取注册表 `AppsUseLightTheme`。
- **密钥管理**：设置页新增「密钥管理」页签——修改密钥（`core.auth.change_password`）、忘记密钥手机验证重置（`core.roles.verify_phone` → `net.lan.submit_approval` 轮询审批 → `core.auth.reset_password_by_phone`），显示默认密钥状态。
- **作业展示**：新增「作业」页签，只读展示手机/网页端布置的作业（`store.homework.today_items/recent_items/items_for`），支持今天/近 7 天/全部筛选与打开作业图片。
- **定时归档/重置**：主窗口后台线程每 30 秒调 `store.roster.run_scheduled_resets`（每天 12:00 卫生归档清空、每周一积分归档清空），状态栏显示 `next_reset_text`；积分明细新增「归档本周积分」（`store.roster.reset_points`，归档失败不清空）。
- **积分报表增强**：低分预警（阈值取 `store.roster.low_score_limit`，低于阈值红色高亮并统计人数）；原因下拉改为「常用理由 + 自定义理由」（`store.roster.custom_reasons`，新理由自动入簿 `add_custom_reason`）；「统计图表」弹窗提供小组积分条形图与原因分布饼图；个性化「长文本换行」模式作用于积分/卫生明细原因列。
- **局域网设备/配对/绑定/云配置**：设置页新增「局域网设备」「云同步」「手机绑定」页签——待配对审批与设备白名单管理（`net.lan.pending_pairs/decide_pair/authorized_devices/remove_device`）、Gitee 中继与官网后端配置编辑（`net.relay.*` / `net.cloud.save_config`）、已绑定手机查看与吊销（`net.cloud.list_phones/revoke_phone/forget_binding`）。
- **系统工具**：设置页新增「系统工具」页签——开机自启（`Autostart.kt`，注册表 HKCU Run，对齐 `core/autostart.py`）、自动更新检查（`update.check/local_versions/clear_pending`，区分引擎与渲染版本）、时间调试（`core.time.set_system_time/restore_beijing_time/get_network_time/time_was_modified`）。
- **角色端入口与插件中心**：「工具」菜单新增值日生任命（`core.roles.duties/add_duty/remove_duty`）、学生端密钥登录（`core.roles.student_verify`）、免密只读查看端窗口（课表/积分/卫生/作业）；新增「插件」页签，展示插件清单与运行状态、启停管理（`plugin.plugin_infos/plugin_summary/set_plugin_enabled`，与 Python 端共用开关；插件 Python 本体仍在 Windows 端运行）。
- 顺便把卫生面板的条形图/饼图抽取为通用 `Charts.kt`，供积分统计复用。
- 验证：`gradlew compileKotlin`、`gradlew jar` 通过；`--selftest` 快照输出正常（版本 4.1.0、重置提示正确）。

---

## 引擎 4.1.0 / 渲染 4.1.0.5 — 2027-01-02

设置新增「个性化」，并修复 Tab 标签文字不居中。

- 新增 `core/prefs.py`：个性化配置持久化到 `settings.json` → `personalization`（主题、主页面课程显示、积分/卫生长文本方式），带默认值与非法值钳制。
- 主题：跟随系统（默认开启）/ 关闭后可选「浅色」「深色」；`ui_tokens.get_theme()` 启动读取该设置，主界面切换主题实时生效，其余窗口重启后统一生效。
- 主页面课程显示：自动适应（默认开启，保持原实现）/ 关闭后可设单个科目固定大小（宽 × 高 px）与超出区域时的「翻页 / 滑动」；翻页支持上一页/下一页，滑动支持滚轮、Shift+滚轮与拖动滚动条。
- 设置页新增实时「预览」画布（含主题与课程显示效果，可交互翻页/滚动）；积分/卫生界面长文本支持「自适应 UI 宽度（默认）」与「文字换行 + 自适应 UI 高度」；`ui_round.RoundedButton` 补齐 `wraplength` 换行与高度自适应。
- 「跟随系统」与「自动适应」改用 iOS 风格开关（圆角轨道 + 圆形滑块，左关右开），轨道与滑块经 PIL 四倍超采样抗锯齿绘制，边缘平滑锐利；开关开启时从属选项灰显不可选，关闭后恢复可选。
- 新增 `ui_round.ChoiceChip` 选中高亮选项控件：设置「个性化」中的「浅色 / 深色」「翻页 / 滑动」「自适应 UI 宽度 / 文字换行」等单选组，以及积分「评价打分」的记录范围单选、`score_groups` 的「选择小组（可多选）」复选行，选中时统一以主色胶囊高亮（多选行带「✔」与白字），未选为浅色胶囊，禁用时灰显。
- 积分卡片选中态提高对比度：选中卡片改为主色蓝底 + 白字（悬停更深），随机点名闪烁也保持白字可读；小组编辑弹窗成员列表选中色同步改为蓝底白字。
- 深色模式全应用实时生效：新增 `ui_theme.apply_theme`，切换主题时同步更新 `ui_theme` 常量、已加载模块中的主题色常量（含积分卡片/报到表等派生色）、ttk 样式与圆角 Tab 贴图，并遍历所有已打开窗口把控件与 Canvas 颜色映射为新主题，之后新建的弹窗也直接使用深色配色；设置页、学生积分、小组管理等窗口无需重启即可随主题实时切换，切换回浅色同样生效。
- 全项目弹窗与表格自适应修复：`ui_theme.center_window` 统一按 DPI 缩放逻辑尺寸（设置页、积分文本/图表窗口、随机点名等已自行缩放的调用改为 `scale=False` 避免二次放大）；积分 `_dialog` 最小尺寸按 DPI 缩放；`fit_tree_columns` 列宽不再小于表头文字宽度并按 DPI 取最小宽度，修复「小组管理」中「小组专项」列被截断；`ui_dialogs` / `score_scoring` / `score_students` / `hygiene` 中固定 `wraplength` 及评价打分名单画布高度统一按 DPI 缩放。
- 修复积分界面「文字换行 + 自适应 UI 高度」：换行模式卡片基础宽度与最小折行宽度现按 DPI 缩放，高分屏下不再被压成每行一两个字的细长条；卡片数少于一行的列数时按实际卡片数均分列宽，消除右侧空列；积分刷新后重新计算换行高度与滚动区域，长组名自动折行并撑高行高。
- 修复 `view/ui_round.py` 中圆角 Tab 的 9-slice 边框参数导致文字被裁切、不居中问题，并让设置窗口按 DPI 与 Tab 总宽度自适应，所有 Tab 文字完整居中；选中 Tab 标签放大加粗显示。
- 顺带修复设置「云同步」页误从 `net.cloud_api` 读取中继配置导致 `KeyError: owner` 的问题（改读 `net.cloud_relay`）。
- 递增 Windows 渲染版本到 4.1.0.5（引擎版本保持 4.1.0），重新打包并发布完整安装包，更新两份使用手册。

---

## C++ 核心接入（引擎 4.1.0 / 渲染 4.1.0.2） — 2027-01-01

Windows、安卓、桌面 Kotlin 三端共用一套 C++ 核心，Python / Kotlin 侧只保留薄壳转发。本次不递增版本号，随 4.1.0 引擎线发布。

### 一、核心层（`native/`，约 1.6 万行 C++）

- 新增目录结构：`include/tt/`（api / capi / crypto / fs / http / json / log）、`src/`、`jni/jni_bridge.cpp`、`CMakeLists.txt`，以及 `build_windows.ps1`、`build_android.ps1` 两套构建脚本。
- 领域逻辑下沉：`store_roster.cpp`（名单与分组）、`store_schedule.cpp`（课表）、`store_score.cpp`（积分与卫生记录）、`store_homework.cpp`（作业）、`net_lan.cpp`（局域网 8765）、`net_cloud.cpp`（云端后端与 Gitee 中继）、`core_auth.cpp`（密钥与登录）、`core_roles.cpp`（角色权限）、`update.cpp`（自动更新与补丁）、`plugin.cpp`（插件动作）、`win_service.cpp`。
- 底层能力自带实现，不再依赖 Python 侧三方库：`crypto.cpp`、`json.cpp`、`fs.cpp`、`http_client.cpp`、`log.cpp`、`router.cpp`、`capi.cpp`。
- 对外统一为「域.动作」路由，入参与返回值均为 JSON 可序列化对象，三端共用同一套动作名。

### 二、Windows 端

- 新增 `core/native.py`：ctypes 加载 `timetable_core.dll`，提供 `call(action, args)` 与 `actions()`，异常统一转 `NativeError`。
- `update/updater.py` 改为转发 `update.apply_patch`（解压、备份、替换、sha256 校验、回滚全部在 C++ 完成，且开发态也能应用补丁）；`core/auth.py`、`core/roles.py`、`core/time_debug.py` 同步精简为薄转发。
- 打包：`build_exe.py` 将 `timetable_core.dll` 与各 exe 一并发布，并纳入文件清单哈希校验。

### 三、安卓端与桌面 Kotlin 端

- 安卓产出 `libtimetable_core.so`（arm64-v8a / armeabi-v7a / x86_64），由 `jni/jni_bridge.cpp` 桥接。
- 桌面 Kotlin 端新增 `NativeCore.kt`，`ScoreService`、`ScheduleService`、`HygieneService`、`LanServer`、`CloudService`、`Approvals`、`SnapshotBuilder` 改为调用本地核心，行为与 Python 端保持一致。

### 效果

- 数据读写、云端与局域网通信、鉴权与更新校验集中到一套 C++ 实现，三端共用，减少三份实现的偏差。
- 代码量结构变化：Python 由约 3.95 万行降到 2.64 万行，C++ 新增 1.55 万行。

---

## 引擎 4.1.0 / 渲染 4.1.0.4 — 2027-01-01

修复后台常驻服务启动崩溃（引擎版本不变，渲染版本 `4.1.0.3 → 4.1.0.4`）。

- `win/backend_service.py`：`ensure_homework()` 只把核心实际使用的 `day` / `disabled` 传给 `win.service.ensure_homework`，不再传含 `datetime.time` / `datetime` 的整个课节信息 dict，修复启动报「Object of type time is not JSON serializable」。
- `core/native.py`：`call()` 的 `json.dumps` 加 `default` 兜底，把 `datetime` / `date` / `time` / `Path` 等转成与核心一致的字符串格式，防止其他调用踩同类问题。
- 递增 Windows 渲染版本到 4.1.0.4，重新打包发布。

---

## 引擎 4.1.0 / 渲染 4.1.0.3 — 2027-01-01

修复 4.1.0.2 安装包启动崩溃（引擎版本不变，渲染版本 `4.1.0.2 → 4.1.0.3`）。

- `setup.iss` 补上 `dist\timetable_core.dll` → `{app}` 的安装条目与卸载清理；4.1.0.2 安装包漏带该 DLL，导致 `core/native.py` 按 exe 目录查找失败并报「未找到 timetable_core.dll」。
- 同步递增 Windows 渲染版本到 4.1.0.3，重新打包并发布完整安装包，更新两份使用手册。

---

## 引擎 4.1.0 / 渲染 4.1.0.2 — 2027-01-01

Windows 端发版（引擎版本不变，渲染版本 `4.1.0.1 → 4.1.0.2`）。其他端渲染版本与引擎版本均不变。

### 一、自动更新同时检测引擎版本与渲染版本

- `native/src/update.cpp`：新增 `update.compare_versions` / `update.local_versions`，本地版本优先读 `version.json` 的 `render_version`（编译期 `TT_RENDER_VERSION` 兜底），云端取 `latest.json` 的 `version`（引擎）与 `site.windows_version`（渲染）；`update.check`、`load_pending` 改为任一版本更高即触发更新，`pending.json` 记录渲染版本。引擎版本改由 `TT_APP_VERSION` 注入，不再硬编码。
- `core/version.py`、`core_misc.cpp`、`build_exe.py`、`native/build_windows.ps1`：同步写入/读取 `render_version`，`version.json` 同时记录两级版本；`functions/download/win.js` 安装包文件名改用 Windows 渲染版本。
- `update/update_checker.py`、`win/main.py`：新增 `compare_versions` / `local_versions` / `remote_render_version`，「发现新版本」弹窗明确区分引擎版本与界面/构建更新。
- `update/latest.json`：新增 Windows 渲染版本 `4.1.0.2`，引擎版本仍为 `4.1.0`。

### 二、自动更新界面优化（沿用上一版改动）

- 更新全过程任务栏与标题栏图标统一使用官网总图标 `assets/app.ico`（不再显示四端身份图标）；`build_exe.py` / `setup.iss` 发布 `app.ico`，`win/main.py` 内嵌精简版兜底兼容 renew 更新，退出更新流程后恢复主界面身份图标。
- 补丁解压与静默安装改为后台线程执行，界面持续显示动态「正在解压更新包…」「正在安装更新…」、滚动进度条与已用时，屏蔽关闭按钮避免误判卡死；下载窗口统一居中定位与总图标。

---

## 自动更新界面优化（不发版，引擎 4.1.0） — 2027-01-01

仅改 Windows 端自动更新界面与打包资源，不涉及 `native/` 与业务流程；本次不递增版本号、不发发行版。

- 自动更新全过程（确认/下载/解压/安装弹窗）的任务栏与标题栏图标统一使用官网总图标 `assets/app.ico`，不再显示 teacher/student/duty/viewer 四个身份图标；`build_exe.py` 与 `setup.iss` 将 `app.ico` 发布到安装目录，`win/main.py` 内嵌精简版兜底以兼容 renew 增量更新，退出更新流程后恢复主界面原有身份图标。
- 补丁解压与静默安装改为后台线程执行，界面持续显示动态「正在解压更新包…」「正在安装更新…」、滚动进度条与已用时，屏蔽关闭按钮，避免长时间无变化被误认为卡死；下载窗口同步改用统一的居中定位与官网总图标。

---

## 官网版本号展示修正（不发版，引擎 4.1.0） — 2027-01-01

仅改官网展示代码，不涉及 `native/`、安装包与业务流程；`core/version.py` 与 `update/latest.json` 的版本号不变，本次不新增构建、不发发行版。

- `官网/index.html` 的版本位从单一 `data-site="version"` 拆为「引擎版本」（3 位，取 `latest.json` 的 `version`，全端一致）与「渲染版本」（4 位，取 `site.<端>_version`），页面文案不再统称「版本号」。
- 新增版本校验：引擎版本必须 3 位、渲染版本必须 4 位且前三位与引擎版本完全相同；不合规或缺失时不猜测构建号，该端退回显示「引擎版本」，只在控制台告警，不把不合规版本当渲染版本展示。
- `functions/site-config.js` 补充下发 `site.windows_version`（Windows 端渲染版本）与 `previous_version`，其余字段与缓存策略不变。

---

## 4.1.0 — 2026-12-30

架构解耦 + 代码目录分层重构。业务逻辑本身未改变，属于结构性版本，**必须用完整安装包更新，不提供 renew 增量补丁**。

### 一、切断反向依赖（架构）

- 数据层、网络层、插件框架不再依赖界面模块 `ui`：`score_*`、`charts`、`hygiene`、`entry`、`plugin_api`、`plugin_center`、`plugin_market`、`overlay_window`、`homework_overlay`、`floating_ball*` 等 14 个文件的主题与几何导入统一改走 `ui_theme` / `ui_tokens`。
- 数据层不再直接调用插件框架：`store/score_records.py` 只向纯事件总线 `core/plugin_events.py` 发 `points_added`，由 `plug/plugin_api.py` 订阅并转发为插件的 `points_added` / `score_changed` 事件，插件收到的行为与旧版一致。
- 模块循环依赖由 41 组降至 5 组（剩余均为函数内延迟导入，导入期不成环）。

### 二、目录分层

原根目录 60 个平铺模块迁入 7 个包（`git mv`，保留提交历史）：

| 包 | 职责 |
| --- | --- |
| `core/` | 无界面公共能力：路径、版本、鉴权、角色、自启、单实例、系统时间、触摸滚动/键盘、内置浏览器、事件总线 |
| `store/` | 纯数据与业务规则：课表、积分数据、积分记录、作业 |
| `view/` | 界面与绘制：主界面、V2 界面、对话框、主题令牌、图表、卫生、积分各面板、插件中心/市场 |
| `net/` | 网络：局域网服务、云端接口、Gitee 中继、悬浮球桥接 |
| `plug/` | 插件框架 |
| `win/` | 进程入口与窗口：主界面入口、身份选择、后端服务、倒计时窗口、作业窗口、悬浮球 |
| `update/` | 版本清单、更新检查、补丁应用 |

### 三、兼容与迁移

- 新增 `core/paths.py`：`app_root()`（数据/插件目录）与 `code_root()`（代码目录）统一出处；21 个模块原先各自用 `__file__` 推算目录的写法全部收口。
- 新增 `compat.py`：把旧模块名（`ui`、`score_records`、`charts`、`plugin_api` 等）注册为别名，插件市场分发的插件与第三方插件无需改代码即可继续运行（实测 13 个插件全部加载成功）。
- 启动入口变化：源码运行方式由 `python main.py` 改为 `python win\main.py`；各入口脚本支持直接以脚本方式运行，无需手动设置 `PYTHONPATH`。
- 开机自启注册表项会自动纠正为 `win\backend_service.py`（旧路径已失效），无需用户手动改。

### 四、打包与更新链路

- `build_exe.py` 改为按包递归发布业务代码，版本清单键改为相对路径（如 `view/ui.py`），整包哈希规则不变。
- `update/version_manager.py`、`update/updater.py` 支持子目录清单：备份/回滚保留目录结构，补丁应用后按新清单校验并清理旧文件。
- `setup.iss` 改为递归安装 `dist\app\*`，保持分层目录。

### 影响

- 安装包体积、依赖与上一版一致，无需新增运行时组件。
- 该版本文件清单结构变化较大，增量 renew 补丁不适用，请使用完整安装包升级。

### 发布情况

- 版本 `4.1.0`，安装包 `ClassSchedule_Setup_4.1.0.exe`（32.2 MB，SHA-256 见 `update/latest.json`）。
- Gitee 发行页投放：安装包 + 两份使用手册（README.html、README_student.html）；GitHub 发行页同样保留一份（含安装包与手册），作为备用下载。
- 官网 `update/latest.json` 的 `setup.url` 与 `release_url` 指向 Gitee，官网下载接口在 Gitee 不可用时自动回退 GitHub。
- 该版本代码已推送至 Gitee `master` 与 GitHub `main`，官网 `update/latest.json` 同步生效。

---

## 历史版本（摘要）

| 版本 | 日期 | 主要内容 |
| --- | --- | --- |
| 4.0.5 | 2026-12-30 | 界面统一为明亮教学风配色；插件市场支持滚轮与拖动滚动；云同步主备服务器自动切换 |
| 4.0.4 | 2026-12-29 | 插件市场详情面板优化；版本号与安装包一致性修复 |
