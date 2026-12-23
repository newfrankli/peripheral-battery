# 外设电量 · Peripheral Battery

一个 Windows 11 桌面小工具，实时显示无线鼠标、耳机、键盘、手柄的电量。

电量以两种方式呈现：右下角的**桌面圆环小组件**，以及一条真正长在任务栏里的**图标 + 百分比电量条**。程序常驻托盘，支持开机自启和崩溃自动拉起，全部用 Python 标准库 + Pillow 实现，没有后台服务，也不安装驱动。

![桌面小组件](docs/widget.png)

## 功能

- **桌面小组件**：四个圆环 + 百分比 + 设备名，贴在壁纸上，没有背景底框
  - 锁定后鼠标穿透、置于桌面底层，不挡桌面图标
  - 支持横排 / 竖排、0.8–1.8× 缩放、隐藏设备名 / 圆环、记忆位置
  - 电量颜色分级：≥60% 白色、40–60% 黄色、20–40% 橙色、<20% 红色、充电绿色、休眠 / 离线灰色
- **任务栏电量条**：白色设备剪影图标 + 百分比，停靠在任务栏左侧空白区
  - 跟随任务栏一起滑出 / 隐藏，自动寻找未被图标占用的空隙
  - 根据任务栏深浅色自动切换图标颜色
- **托盘图标**：左键打开设置，右键弹出菜单（设置 / 桌面组件 / 任务栏 / 立即刷新 / 退出）
- **每台设备独立开关**，改完立即生效
- **休眠 / 离线状态**：显示灰色和上一次读数，不会把缓存值伪装成实时值
- **开机自启**：使用登录触发的计划任务，不写 Run 注册表，避免 Windows 11 的启动项同意弹窗
- **看门狗**：计划任务每 5 分钟检查一次，主程序崩溃后自动拉起；用户主动退出后不再打扰
- **高 DPI 友好**：Pillow 3× 超采样渲染，200% 缩放下圆环依然干净

## 支持的设备

当前版本针对作者的设备做了适配，协议在 `collectors.py` 中实现：

| 设备 | 机型 | 数据来源 |
|---|---|---|
| 鼠标 | 狼蛛 V3 SE | Compx HID 厂商协议（VID `3554` / PID `F5D5`，`0x04` 电量命令） |
| 耳机 | iKF 影刺 Pro | Jieli LinkCodec HID 协议（VID `38B1` / PID `3418`） |
| 键盘 | 罗技 K750（太阳能） | 直接读键盘通过接收器推送的 HID++ 报文（电量、光强 lux、GOOD/低电状态），Solar 日志只在直读未就绪时兜底。光强靠 SetLightMeasure 主动触发测量（90 秒一次），所以接收器认不出 Solar App 也照样能读。**按键盘上的 Check-Light 键会弹出毛玻璃小卡片**：表盘沿用罗技原版的非线性刻度（0/25/50/100/250/500，超过 500 显示 `500+`），光照分五档配色，下方是电池条；5 秒后淡出，悬停暂停，轻点关闭。因此罗技 Solar 服务的开机自启已停用。协议细节见 [docs/K750-适配指南.md](docs/K750-适配指南.md) |
| 手柄 | 墨将 烈风 | BIGBIG WON 厂商协议（VID `413D`，usage page `0xFF7A`），XInput 兜底 |

> 其他型号大概率不能直接用，但结构是通用的：在 `collectors.py` 里照着现有采集器加一个函数，再在 `NAMES` / 设置界面里加一项即可。

## 下载与运行

### 直接使用（推荐）

从 [Releases](https://github.com/newfrankli/peripheral-battery/releases) 下载：

| 文件 | 说明 |
|---|---|
| `PeriphBattery-v1.0.6.exe` | 单文件，双击即用，不需要安装 Python |
| `PeriphBattery-v1.0.6.zip` | exe + 使用说明 |
| `Instructions-zh.txt` | 纯文本使用说明 |

exe 没有数字签名，首次运行时 Windows SmartScreen 可能提示“Windows 已保护你的电脑”，点 **更多信息 → 仍要运行**。

### 从源码运行

需要 Windows 10/11 + Python 3.10+：

```powershell
pip install -r requirements.txt
pythonw app.pyw
```

`pythonw` 不会弹出控制台窗口。调试时也可以用 `python app.pyw` 看日志。

## 使用

第一次运行后：

- 屏幕右下角出现桌面小组件
- 任务栏左侧出现电量条（默认关闭，可在设置里打开）
- 开始菜单生成「外设电量」快捷方式，用于打开设置

操作方式：

- **左键托盘图标** → 打开设置
- **右键托盘图标** → 菜单：打开设置 / 桌面小组件 / 任务栏显示 / 立即刷新 / 退出程序
- **设置窗口**里可以调设备开关、组件显隐与缩放、任务栏条、刷新间隔、开机自启
- 所有选项勾选后立即生效；「保存并应用」只是把当前状态落盘

配置文件位于：

```
%LOCALAPPDATA%\PeriphBattery\config.json
```

可以直接用记事本修改，重启程序生效。常用字段：

```jsonc
{
  "devices": {
    "mouse":    { "enabled": true, "label": "狼蛛 V3 SE" },
    "headset":  { "enabled": true, "label": "iKF 影刺 Pro" },
    "keyboard": { "enabled": true, "label": "罗技 K750" },
    "gamepad":  { "enabled": true, "label": "墨将 烈风" }
  },
  "widget":  { "enabled": true, "locked": true, "scale": 1.4, "orientation": "row" },
  "taskbar": { "enabled": false, "scale": 1.0 },
  "poll_seconds": 30,
  "autostart": false
}
```

想看程序当前采集到的完整状态，可以读 `%LOCALAPPDATA%\PeriphBattery\live.json`（刷新时写入）。

## 从源码打包

```powershell
pip install pyinstaller
python -m PyInstaller --noconfirm --clean periph_battery.spec
```

产物为 `dist\外设电量.exe`，单文件、无控制台。图标和版本信息分别来自 `app.ico` 与 `version_info.txt`。

## 项目结构

| 文件 | 作用 |
|---|---|
| `app.pyw` | 主程序入口：单实例、托盘、采集线程、配置与退出流程 |
| `widget.py` | 圆环渲染、分层窗口、桌面组件、任务栏电量条、托盘与右键菜单 |
| `collectors.py` | 四台设备的协议采集、状态判断与缓存 |
| `lib_hid.py` | 基于 ctypes 的 HID 枚举与读写（无第三方依赖） |
| `config.py` | 配置读写、开机自启计划任务 |
| `settings_ui.py` | Tkinter 设置窗口 |
| `watchdog.py` | 看门狗：主程序崩溃后自动重启 |
| `periph_battery.spec` | PyInstaller 打包配置 |
| `version_info.txt` | exe 版本资源 |
| `app.ico` | 程序 / 托盘图标 |
| `使用说明.txt` | 面向使用者的简要说明 |
| `test_*.py` | 回归测试（设置、锁定、任务栏、托盘、菜单、缓存、键盘数据源、压力） |
| `verify.py` / `shot.py` | 无人值守验收脚本与截图工具 |
| `run_all_tests.bat` | 一键跑全部回归测试 |
| `solar_popup.py` | Check-Light 光强卡片：毛玻璃分层窗口、270° 表盘、五档分级 |
| `docs/验收报告.md` | 开发阶段的验收记录与技术细节 |
| `docs/项目审计报告.md` | 13 项问题的审计结论与逐项修复记录 |
| `docs/K750-适配指南.md` | 给其他想适配 K750 的人的 HID++ 协议与实现说明 |
| `docs/logitech-solar/` | 从罗技 Solar App 提取的刻度、分级、几何参数与对比截图 |

运行时会在 `%LOCALAPPDATA%\PeriphBattery\` 下生成配置、缓存、`live.json`、`error.log` 和若干 `.flag` 控制文件；这些都不在仓库里。

`live.json` 采用临时文件 + `os.replace` 原子替换，外部脚本随时读取都能解析到完整快照；`error.log` 只记录配置保存、缓存加锁、K750 监听等失败，单文件上限 256 KB。

## 实现要点

- **HID 直读**：通过 `setupapi` / `hid.dll` 枚举设备集合，直接发 feature report，不依赖厂商驱动或后台服务。
- **桌面组件**：`UpdateLayeredWindow` 逐像素 alpha 分层窗口。锁定状态 = `HWND_BOTTOM` + `WS_EX_TRANSPARENT`，alpha 为 0 的区域自动穿透。
- **任务栏电量条**：Win11 任务栏是 XAML 合成渲染，GDI 子窗口会被盖住，所以采用"顶层窗口 + 每 60ms 跟随任务栏矩形"的方案；位置通过枚举任务栏子窗口找空白区动态计算。
- **缓存可靠性**：`last_good.json` 使用临时文件 + `os.replace` 原子写，并加 `msvcrt` 文件锁，多个进程同时读写也不会损坏。
- **休眠策略**：设备缺读数时把轮询间隔从 30 秒缩到 10 秒，设备唤醒的瞬间尽快抓到一次读数并缓存。
- **开机自启**：注册登录触发的计划任务 `PeriphBatteryAutostart`，不写 Run 键、不进启动文件夹，规避 Win11 的启动项提示。

## 测试

```powershell
run_all_tests.bat
```

大部分用例会启动 / 操作真实窗口并读取真实设备，需要程序正在运行、设备已连接；没有对应硬件时部分用例会跳过或显示无读数。

`test_audit_fixes.py` 是纯离线的审计回归：不碰真实设备、不注册真实计划任务、不弹出窗口，逐项覆盖 `docs/项目审计报告.md` 的 13 个问题（HID 超时取消、消息队列容错、自启真实状态、K750 测量节奏、缓存时间戳、配置校验、退出等待、`live.json` 原子写、菜单保存次数等）。

无人值守验收：

```powershell
python verify.py          # 单轮，写入 verify_log.md 与 verify_shots/
loop_verify.bat 20 900    # 跑 20 轮，每轮间隔 15 分钟
```

## 已知限制

- **仅支持 Windows**，且大量使用 Win32 / Win11 任务栏行为，Windows 10 上任务栏定位可能不准。
- **协议与机型绑定**：鼠标 / 耳机 / 手柄使用厂商私有 HID 协议，固件更新后可能失效；键盘依赖罗技 Solar 日志与具体日志文件名。
- **休眠设备只能显示上次读数**：硬件休眠后不响应电量查询，这是省电设计，不是程序故障。
- **耳机接收器的 HID 通道可能被 USB 省电挂起**：表现为电脑里耳机照样出声、音频设备状态正常，但电量显示"接收器无响应"，多见于刚开机时。程序会在界面区分"接收器异常"（要拔插）和"耳机未连接"（要开机）两种状态；开机后 90 秒内尚未连上时显示"初始化中"，并且写失败会自动重试，不再一上来就喊拔插。根治办法是用管理员权限运行 `tools/fix_headset_power.ps1`，关闭接收器 HID 接口的 `EnhancedPowerManagementEnabled` / `AllowIdleIrpInD3`，然后拔插一次接收器。
- **手柄关机后**接收器会进入空闲态，界面显示"手柄已关机"和上次读数。
- **任务栏电量条需要任务栏左侧有空白区**；任务栏图标塞满时位置可能不理想，可在配置里手动指定 `taskbar.x` / `taskbar.y`。
- **exe 未签名**，SmartScreen 提示属正常现象。

## 说明

本项目仅用于个人学习和桌面美化。电量数据全部来自本机 HID 设备与本地日志，不联网、不上传任何数据。

更多开发细节（踩坑记录、每个问题的原因与修法）见 [docs/验收报告.md](docs/验收报告.md)。
