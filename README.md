# S800 智能联网时钟系统 — 项目说明

## 项目概述

本项目实现了一台**智能联网时钟系统**，由以下两部分协同工作：

- **S800 板端固件**（TI Tiva TM4C1294，C 语言）— 独立运行的数码管时钟，支持时间/日期显示、闹钟、按键编辑、流水显示
- **PC 上位机软件**（Python + PyQt5）— 数字孪生镜像面板、远程控制、NTP 网络对时、天气获取、语音报时

PC 端通过 USB 虚拟串口与 S800 板通信，实现双向同步：板上任何按键、显示、LED 状态变化即时反映到 PC，PC 上点击虚拟按键也等效于按下板上物理按键。

---

## 目录结构

```
大作业523150910054-黄贤涛/
├── S800_Firmware/
│   ├── main.c              # 板端固件主程序（所有自编代码集中于此）
│   └── startup_rvmdk.S     # 启动文件（含中断向量表，UART0IntHandler 已连接）
│
├── PC_DigitalTwin/
│   ├── main.py             # PC 应用入口
│   ├── requirements.txt    # Python 依赖
│   ├── .env                # DeepSeek API 密钥配置（需自行创建）
│   ├── core/
│   │   ├── constants.py    # 常量、字符映射表、LED 颜色、日出日落时间
│   │   ├── protocol.py     # 串口协议解析器
│   │   ├── serial_worker.py# 后台串口 I/O 线程
│   │   ├── agent.py        # AI Agent（LangGraph + DeepSeek LLM）
│   │   ├── voice_engine.py # TTS 语音引擎（§4.3 自主增加功能）
│   │   └── stats_logger.py # SQLite 事件持久化（E4 扩展功能）
│   └── ui/
│       ├── seven_seg.py    # 7 段数码管渲染组件
│       ├── led_array.py    # 8 位 LED 渲染组件
│       ├── button_panel.py # 虚拟按键面板（K1-K8 + USER1/USER2）
│       ├── mirror_panel.py # 数字孪生镜像面板（组合以上三组件）
│       ├── control_panel.py# 控制面板（命令下发、NTP、天气、统计）
│       ├── agent_panel.py  # AI Agent 聊天面板
│       └── log_widget.py   # 收发日志组件
│
└── Docs/
    ├── README.md           # 本文件
    ├── CodeDesign.md       # 代码设计详解（学习参考）
    └── Design.md           # 设计思路与架构决策
```

---

## 环境要求

### 板端固件

| 项目 | 要求 |
|------|------|
| 开发环境 | Keil MDK-ARM (ARMCC 5.x) |
| 目标芯片 | TI Tiva TM4C1294NCPDT |
| 语言标准 | C90 |
| 烧写工具 | Keil ULINK / ICDI 调试器 |

### PC 上位机

| 项目 | 要求 |
|------|------|
| 操作系统 | Windows 10/11（语音功能依赖 Windows SAPI5） |
| Python | 3.8+ |
| 依赖包 | 见 `requirements.txt` |
| AI Agent | DeepSeek API Key（在 `.env` 文件中配置） |

---

## 快速开始

### 1. 安装 PC 依赖

```bash
cd PC_DigitalTwin
pip install -r requirements.txt
```

`requirements.txt` 内容：
- `PyQt5` — GUI 框架
- `pyserial` — 串口通信
- `ntplib` — NTP 网络对时
- `requests` — HTTP 请求（天气 API）
- `astral` — 日出日落天文计算（自动昼夜模式）
- `matplotlib` — 数据可视化图表
- `langchain` + `langchain-openai` + `langgraph` — AI Agent 框架
- `python-dotenv` — 环境变量管理

### 2. 配置 AI Agent（可选）

在 `submission/.env` 中创建配置文件：
```
DEEPSEEK_API_KEY=sk-your-deepseek-api-key
DEEPSEEK_BASE_URL=https://api.deepseek.com/v1
DEEPSEEK_MODEL=deepseek-chat
```

如不配置，AI Agent 聊天功能不可用，其余功能不受影响。

### 3. 编译烧写板端固件

1. 在 Keil MDK 中打开工程，将 `main.c` 和 `startup_rvmdk.S` 加入工程
2. 编译（Project → Build Target）
3. 通过调试器烧写到 S800 板
4. 板端上电后进入开机动画，完成后显示时钟

### 4. 启动 PC 上位机

```bash
cd PC_DigitalTwin
python main.py
```

### 5. 连接设备

1. 在工具栏 COM 下拉框中选择 S800 板的串口号
2. 点击 **Connect** 按钮
3. 连接成功后，数字孪生面板自动同步板端当前状态
4. 状态栏显示连接状态、FORMAT、MODE、ALARM 等信息

---

## 功能概览

### 板端基础功能（§3）

| 功能 | 说明 |
|------|------|
| 开机动画 | 全亮闪烁 → 学号 → 姓名 → 版本号 |
| 时钟显示 | HH.MM.SS，DISP 切换 5 种模式（时间→YY.MM.DD→YYYY.MM.DD→闹钟→年份），支持 LEFT/RIGHT 逆序 |
| 流水显示 | 8 位以上文本流水滚动，速度/方向可调 |
| 闹钟 | 节奏式响铃，≤10 秒自动停止，FUNC 手动停止 |
| 按键编辑 | FUNC/SHIFT/ADD/SAVE 状态机，5 秒超时 |
| LED 指示 | 心跳(4Hz)/闹钟/编辑/串口收发/FORMAT/速度/天气 |
| 蜂鸣器 | 闹钟节奏响铃 + PC 可控蜂鸣时长(10-5000ms) |

### PC 核心功能（§4.1）

| 功能 | 说明 |
|------|------|
| 串口管理 | 自动扫描 COM、连接/断开、心跳显示 |
| 控制面板 | 全部协议命令可视化下发，含缩写/大小写演示 |
| 数字孪生 | 8SEG + 8LED + 10 按键 1:1 镜像，双向同步 |
| 收发日志 | 时间戳 + 方向 + 颜色编码，可导出 |
| AI Agent | 自然语言控制（DeepSeek LLM + LangGraph ReAct），支持全部串口命令 |

### 扩展功能（§4.2）

| 编号 | 功能 | 说明 |
|------|------|------|
| E1 | NTP 网络对时 | 一键从 NTP 服务器同步时间，自动回退链 |
| E2 | 天气获取 | wttr.in 获取上海天气，下发到板端 LED 指示 + AI Agent 可查询 |
| E3 | 自动昼夜模式 | astral 库精确计算上海日出日落时间，自动切换 DAY/NIGHT |
| E4 | 数据可视化 | SQLite 持久化 + Matplotlib 图表 + CSV 导出 |

### 自主增加功能（§4.3）

**PC 语音整点报时 + 闹钟播报**：使用 Windows SAPI5 TTS 引擎，整点朗读"现在是上海时间X点整"，闹钟触发朗读"闹钟时间到"。PowerShell 子进程实现，无额外依赖。

---

## 串口协议速查

| 方向 | 示例 | 说明 |
|------|------|------|
| PC→板 | `*SET:TIME HOUR MIN SEC 12 30 45\r\n` | 设置时间 |
| PC→板 | `*SET:BEEP 200\r\n` | 控制蜂鸣器（10-5000ms） |
| PC→板 | `*SET:WEA 25 SUN\r\n` | 下发天气数据（温度 + 类型） |
| PC→板 | `*PING\r\n` | 心跳检测 |
| 板→PC | `*EVT:DISP 12.30.45 04` | 显示上报（8 字符 + dp hex） |
| 板→PC | `*EVT:LED 55` | LED 状态上报（hex） |
| 板→PC | `*EVT:KEY USER1` | 按键事件上报 |
| 板→PC | `*EVT:ALARM` | 闹钟触发事件 |
| 板→PC | `*PONG 132` | PING 应答（含 uptime 秒数） |

协议特性：大小写不敏感、空格容错、缩写支持（大写必输、小写可省略）、\r/\n/\r\n 均可。

---

## 学术诚信

本项目为课程大作业提交。所有自编代码：
- 板端集中于 `main.c`（符合作业要求"所有自编代码集中放 main.c"）
- PC 端按功能模块拆分至 `core/` 和 `ui/` 包
