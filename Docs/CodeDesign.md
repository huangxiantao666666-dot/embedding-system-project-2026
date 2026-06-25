# S800 智能联网时钟系统 — 代码设计详解

本文档详细解释板端固件（main.c）和 PC 上位机（Python 包）的关键代码设计，供学习参考。

---

## 第一部分：板端固件（main.c）

### 1.1 文件结构总览

main.c 约 2140 行，按功能分为以下层次：

| 行号范围 | 内容 |
|----------|------|
| 1-170 | 头文件、宏定义、全局变量、前向声明 |
| 172-270 | 基础驱动层：I2C 读写、按键扫描、数码管扫描 |
| 271-360 | 显示层：LoadTime/LoadDate/LoadDateShort/LoadAlarm/BuildDisplay/LED_Write |
| 361-430 | 蜂鸣器驱动、时间计算（闰年/进位）、编辑状态机 |
| 431-650 | 业务逻辑：TimeTick、编辑 Enter/Save/Shift/Add、BuildDisplay |
| 651-780 | 串口通信：UART_Tx、NormalizeCmd、AbbrevMatch、SendImmediateDisp |
| 781-1150 | 命令处理主入口 + 天气短显 + LED 独立事件 + 实时同步 |
| 1151-2000 | 硬件初始化 + 各模式处理 + 主循环 |
| 2001-2140 | 中断服务例程 + main() 主循环 |

### 1.2 核心数据结构

```c
// 日期时间结构体（行 ~85）
typedef struct {
    int year, month, date;   // 年(Y≥2020) 月(1-12) 日(1-31)
    int hour, minute, second; // 时(0-23) 分(0-59) 秒(0-59)
} DateTime;

// 系统状态枚举（行 ~92）
typedef enum {
    SYS_NORMAL,    // 正常时钟显示
    SYS_EDIT_DATE, // 编辑日期（年/月/日 循环高亮）
    SYS_EDIT_TIME, // 编辑时间（时/分/秒 循环高亮）
    SYS_EDIT_ALARM,// 编辑闹钟
    SYS_SCROLL     // 流水显示中
} SysState;
```

**设计要点**: DateTime 结构体和 SysState 枚举构成整个状态机的核心。所有显示、编辑、闹钟逻辑都围绕这两个类型展开。

### 1.3 7 段数码管字模表

```c
// 行 ~98-106，与 PC 端 CHAR_MAP 完全一致
// Bit 0=A(顶横), 1=B(右上竖), 2=C(右下竖), 3=D(底横),
//     4=E(左下竖), 5=F(左上竖), 6=G(中横), 7=DP(小数点)
static const uint8_t Seg7Font[36] = {
    0x3F, // 0
    0x06, // 1
    0x5B, // 2
    // ... 共 36 个字符
};
```

**为何不用 0x00 表示空格？** 空格和 '_' 都映射到 0x00（全灭），但字符映射逻辑不同：空格字符直接全灭，'_' 作为占位符也表示空位。NIGHT 模式下未显示的 4 位被设置为空格。

### 1.4 I2C 数码管扫描（Show 函数，行 246）

```c
static void Show(uint8_t* buf) {
    uint8_t p2 = 0x01;  // 位选从 bit0 开始
    for(int i = 0; i < 8; i++) {
        I2C_Write(0x22, 0x06, 0x00);     // Port2 = 0（关全部位选，消隐）
        I2C_Write(0x22, 0x02, Seg7Font[*buf - '0']); // Port1 = 段码
        I2C_Write(0x22, 0x06, p2);       // Port2 = 当前位选（点亮一位）
        Delay(1200);                       // 延时 ~1.2ms（视觉暂留）
        buf++;
        p2 <<= 1;                          // 位选左移到下一位
    }
}
```

**原理**: 动态扫描（multiplexing）。人眼视觉暂留约 16ms，8 位 × 1.2ms = 9.6ms 完成一轮扫描，远低于 16ms，看起来连续稳定。先关位选→换段码→开位选的三步操作防止"鬼影"。

### 1.5 显示构建（BuildDisplay 函数，行 487）

这是整个固件最核心的函数，负责根据当前状态构建 8 位显示缓冲区。

```
BuildDisplay() 逻辑:
├── 如果是 SYS_SCROLL 流水模式
│   ├── 计算当前显示窗口 scroll_pos
│   ├── 从消息文本取 8 个字符填入 buf
│   └── dp 位跟随方向（LEFT=本位，RIGHT=下一位）
├── 如果是 SYS_NORMAL 正常模式
│   ├── 根据 g_disp_mode 调用 LoadTime/LoadDate/LoadAlarm/LoadYear
│   └── NIGHT 模式下仅保留前 4 位 HH.MM
├── 如果是 SYS_EDIT_* 编辑模式
│   ├── 先 Load 对应数据
│   └── 对当前高亮字段做 250ms 周期闪烁（blink 状态翻转为空格）
└── 调用 Show(buf) 刷新硬件
```

**FORMAT RIGHT 下的逆序处理**（LoadTime 行 257, LoadDate 行 276）：

```c
static void LoadTime(uint8_t* buf, DateTime* t) {
    if(g_reverse) {
        // RIGHT: 显示为 SS.MM.HH
        buf[0] = '0' + (t->second / 10);
        buf[1] = '0' + (t->second % 10);
        buf[2] = '.';  // 小数点在本位
        buf[3] = '0' + (t->minute / 10);
        buf[4] = '0' + (t->minute % 10);
        buf[5] = '.';  // 小数点在本位
        buf[6] = '0' + (t->hour / 10);
        buf[7] = '0' + (t->hour % 10);
    } else {
        // LEFT: 正常 HH.MM.SS
        // ...
    }
}
```

**小数点跟随规则**: §5.4 要求 FORMAT RIGHT 时小数点位置跟随，即 SS.MM.HH 而非 S.S.M.M.H.H。代码通过在对应位置直接写入 `'.'` 字符实现。

### 1.5.1 YY.MM.DD 短日期模式（LoadDateShort, 行 ~295）

```c
static void LoadDateShort(uint8_t* buf, DateTime* t) {
    if(!g_reverse) {
        buf[0] = (uint8_t)((t->year / 10) % 10);  // year 十位
        buf[1] = (uint8_t)(t->year % 10);          // year 个位 + DP
        buf[2] = t->month / 10;                    // month 十位
        buf[3] = t->month % 10;                     // month 个位 + DP
        buf[4] = t->day / 10;                       // day 十位
        buf[5] = t->day % 10;                       // day 个位
        buf[6] = 36;                                // blank
        buf[7] = 36;                                // blank
        buf[1] += 37;  // DP (37 = Seg7Font index offset for DP)
        buf[3] += 37;
    } else {
        // RIGHT: reversed layout DD.MM.YY
        buf[7] = (uint8_t)((t->year / 10) % 10);
        buf[6] = (uint8_t)(t->year % 10);
        // ... mirrored layout ...
        buf[2] += 37;
        buf[4] += 37;
    }
}
```

**DP 编码原理**: Seg7Font 数组的前 37 个元素（0-36）是标准字模，index 36 = 空格（全灭）。给基础 index 加上 37（即 `Seg7Font[index+37]`）就会点亮该位的 DP（小数点）同时保持原有段码。这是一种紧凑的编码技巧，避免了额外的 dp 位数组。

**DISP 模式循环**（5 种）：
```
MODE_TIME → MODE_DATE_SHORT → MODE_DATE → MODE_ALARM → MODE_YEAR → MODE_TIME...
```

### 1.6 编辑状态机（行 355-466）

```
状态转换图:
  SYS_NORMAL ──FUNC短按──→ SYS_EDIT_DATE
  SYS_EDIT_DATE ──FUNC短按──→ SYS_EDIT_TIME
  SYS_EDIT_TIME ──FUNC短按──→ SYS_EDIT_ALARM
  SYS_EDIT_ALARM ──FUNC短按──→ SYS_NORMAL（退出）

特殊规则:
  - 闹钟响铃中：FUNC 优先停止闹钟，不进入编辑
  - SAVE/长按FUNC：保存并退出
  - 5 秒超时：自动退出不保存
  - SHIFT：在年↔月↔日 或 时↔分↔秒 间循环高亮
  - ADD：当前字段 +1（含进位和范围钳制）
```

**闪烁实现**（行 487 BuildDisplay 内）：
```c
if(g_sys_state >= SYS_EDIT_DATE && g_sys_state <= SYS_EDIT_ALARM) {
    // 250ms 周期闪烁：g_edit_blink = (g_tick_ms / 250) % 2
    uint8_t blink = (g_tick_ms / 250) % 2;
    if(blink == 0) {
        // 偶数 250ms: 当前编辑字段置为空格（灭）
        for(int k = field_start; k <= field_end; k++)
            buf[k] = ' ';
    }
}
```

### 1.7 闹钟逻辑（行 1407-1430 主循环中）

```c
// 响铃条件：时分秒三者同时相等 且 闹钟已使能
if(memcmp(&g_clock, &g_alarm, 3*sizeof(int)) == 0
   && !g_alarm_ringing && g_alarm_enabled) {
    g_alarm_ringing = true;
    BuzzerOn();
    UART_Tx("*EVT:ALARM\r\n");
}
// 停止条件：超过 10 秒 或 FUNC 键按下
if(g_alarm_ringing) {
    if(elapsed >= 10000 || func_stop) {
        BuzzerOff();
        g_alarm_ringing = false;
        UART_Tx("*EVT:ALARM_OFF\r\n");
    }
}
```

### 1.8 串口命令解析（ProcessCommand 行 712）

命令解析采用**两级架构**：

**第一级 — NormalizeCmd 前解析**（保留空格）：
- `*SET:DATE`、`*SET:TIME`、`*SET:ALARM` — 使用 HasWord + ExtractInts 解析 "关键词=值" 格式
- `*SET:MSG` — 保留消息文本（含空格）
- `*SET:WEATHER` — 天气类型 + 温度

**第二级 — NormalizeCmd 后解析**（去空格、转大写）：
- `*PING`、`*RST`、`*SET:DISPLAY`、`*SET:FORMAT`、`*SET:MODE`、`*SET:KEY`
- `*GET:*` 系列

```c
static void ProcessCommand(char* cmd) {
    // === 第一级：NormalizeCmd 前 ===
    // *SET:DATE / *SET:TIME / *SET:ALARM
    // 使用 HasWord(cmd, "YEAR") 等匹配关键词
    // 使用 ExtractInts(cmd+offset, nums, 3) 提取数值

    // *SET:MSG — 保留空格
    int abn = AbbrevMatch(cmd, "*SET:MSg");
    if(abn > 0) { ... }

    // *SET:WEATHER — 保留空格
    int abn = AbbrevMatch(cmd, "*SET:WEATher");
    if(abn > 0) { ... }

    // === 第二级：NormalizeCmd 后 ===
    NormalizeCmd(buf);  // 去空格 + 转大写

    if(IsAbbrev(buf, "*Ping")) { ... }
    if(IsAbbrev(buf, "*Rst")) { ... }
    // *SET:DISPLAY/FORMAT/MODE/KEY
    // *GET:TIME/DATE/ALARM/DISPLAY/FORMAT
}
```

### 1.9 缩写匹配算法（AbbrevMatch 行 616, IsAbbrev 行 637）

这是 §5.1 容错规则 3 的核心实现——"大写字母必输，小写字母可省略"。

```c
static int AbbrevMatch(const char* input, const char* template) {
    // template 中大写字母 = 必须在 input 中匹配到
    // template 中小写字母 = 可以被跳过
    // 返回匹配长度（成功）或 0（失败）
    int i = 0, t = 0;
    while(template[t]) {
        if(isupper(template[t])) {
            // 大写字母：必须匹配
            if(toupper(input[i]) != template[t]) return 0;
            i++;
        } else {
            // 小写字母：如果 input 还有字符就尝试匹配
            if(toupper(input[i]) == toupper(template[t])) i++;
            // 否则跳过（可省略）
        }
        t++;
    }
    return (input[i] == '\0' || input[i] == ' ') ? i : 0;
}

static bool IsAbbrev(const char* input, const char* template) {
    return AbbrevMatch(input, template) > 0;
}
```

**示例**：
| 输入 | 模板 | 结果 |
|------|------|------|
| `*SET:FOR` | `*SET:FORmat` | 匹配（mat 省略） |
| `*SET:FORMAT` | `*SET:FORmat` | 匹配（全写） |
| `*SET:F` | `*SET:FORmat` | 不匹配（O 和 R 是大写，必输） |
| `*P` | `*Ping` | 匹配（ing 省略） |
| `*PI` | `*Ping` | 不匹配（I 不在模板中） |

### 1.10 实时同步机制（SendImmediateDisp 行 680）

```c
static void SendImmediateDisp(void) {
    uint8_t buf[12];
    BuildDisplay();  // 刷新内部缓冲区
    // 格式化为 8 字符 + 空格 + 2 位 hex dp
    // 发送 *EVT:DISP <8chars> <dpHex>\r\n
    // 设置 g_tx_cooldown = 150ms，抑制下一秒的 1Hz 心跳
}
```

**调用时机**：
1. 编辑闪烁每次翻转时（250ms 周期）
2. 流水每次步进时（200/400ms 周期）
3. PING 响应后（连接同步）
4. *SET 命令处理后（状态变更即时推送）
5. *RST 复位后

**g_tx_cooldown 机制**: 在 SendImmediateDisp 后设置 150ms 冷却，主循环中的 1Hz 心跳检测到冷却未结束时跳过本轮上报，避免重复发送。这样 PC 端接收到的 *EVT:DISP 频率保持合理。

### 1.11 系统时基链 + 实时同步

```
20MHz 系统时钟 (PLL)
    ↓
SysTick 1ms 中断 (SysTickIntHandler)
    ↓ g_tick_ms++
主循环每秒检测 g_tick_ms - g_last_tick >= 1000
    ↓
TimeTick() → 秒+1 → 链式进位（分/时/日/月/年）
    ↓
SendImmediateDisp() → 立即推送 *EVT:DISP（消除 PC 端 1s 同步延迟）
    ↓
BuildDisplay() → Show() → 更新数码管
    ↓
独立的 250ms 定时器 → 发送 *EVT:LED（4Hz，见 §1.12）
```

**TimeTick 后立即推送**：原本 *EVT:DISP 在 1Hz 心跳块末尾发送，而 TimeTick 在块顶部执行时间进位，导致 PC 端显示滞后板端最多 1 秒。修复后 TimeTick 调用后立即 SendImmediateDisp()（带 150ms TX 冷却检查），消除同步延迟。

### 1.12 LED 事件独立上报（4Hz）

```c
// DISP 事件：1Hz 心跳
if((g_tick_ms - last1s) >= 1000) {
    last1s = g_tick_ms;
    TimeTick();
    if((int32_t)(g_tick_ms - g_tx_cooldown) >= 0) {
        SendImmediateDisp();
    }
}

// LED 事件：独立 250ms 定时器（4Hz）
if((g_tick_ms - lastLedEvt) >= 250) {
    lastLedEvt = g_tick_ms;
    // 构建 LED 状态字节并发送 *EVT:LED
    uint8_t led = g_led_state;
    // ...
    UART_Tx("*EVT:LED %02X\r\n", led);
}
```

**为什么 LED 需要 4Hz？** 心跳 LED（LED0）以 1Hz 翻转（500ms 亮/灭），如果按 1Hz 采样会导致奈奎斯特混叠——采样频率等于信号频率，恰好采到同一状态。4Hz 采样（周期 250ms）远高于 2Hz 的奈奎斯特下限，准确捕获心跳翻转。

---

## 第二部分：PC 上位机（Python 包）

### 2.1 包结构设计

```
PC_DigitalTwin/
├── main.py              # 入口 + MainWindow 主窗口
├── core/                # 核心逻辑（非 GUI）
│   ├── constants.py     # 常量、字模表
│   ├── protocol.py      # 协议解析
│   ├── serial_worker.py # 串口 I/O 线程
│   ├── voice_engine.py  # TTS 语音
│   └── stats_logger.py  # SQLite 持久化
└── ui/                  # GUI 组件
    ├── seven_seg.py     # 7 段数码管
    ├── led_array.py     # LED 阵列
    ├── button_panel.py  # 虚拟按键
    ├── mirror_panel.py  # 数字孪生面板
    ├── control_panel.py # 控制面板
    └── log_widget.py    # 日志组件
```

**设计原则**: 核心逻辑与 UI 分离。`core/` 中的模块不 import PyQt5 Widget 类，可独立测试。`ui/` 中的组件负责渲染和交互，通过 `pyqtSignal` 与 MainWindow 通信。

### 2.2 串口 I/O 架构（SerialWorker, core/serial_worker.py）

```python
class SerialWorker(QThread):
    line_received = pyqtSignal(str)     # 收到完整行 → MainWindow
    error_occurred = pyqtSignal(str)    # 错误 → MainWindow
    connected_changed = pyqtSignal(bool, str)  # 连接状态变化
```

**设计要点**：
- 继承 `QThread`，在独立线程中运行 `run()` 方法
- 3ms 轮询循环（`msleep(3)`）：读串口缓冲区 → 按行分割 → emit 信号
- 发送队列 `queue.Queue`：主线程 `enqueue()` 入队，工作线程循环中出队发送
- `threading.Lock` 保护 `_serial` 对象，防止主线程 disconnect 时竞争

**为什么用轮询而不是 QSerialPort？** pyserial 是纯 Python 实现，在 Windows 上兼容性好。QSerialPort 需要额外安装 Qt 的串口模块且在虚拟串口场景下偶有驱动兼容问题。

### 2.3 协议解析（ProtocolParser, core/protocol.py）

```python
class ProtocolParser:
    @staticmethod
    def parse(line):
        # 返回 {'type': 'event'|'response'|'pong'|'error'|'unknown',
        #        'category': str, 'data': any, 'raw': str}
```

**解析优先级**：
1. `*EVT:` 前缀 → event 类型 → 按子类型（DISP/LED/KEY/MODE/EDIT/ALARM）解析 data
2. `*PONG ` 前缀 → pong 类型
3. `ERROR` 前缀 → error 类型
4. `OK` 前缀 → response 类型
5. 裸 `ON`/`OFF` → *GET:DISPLAY 响应（无 OK 前缀！）
6. 裸 `LEFT`/`RIGHT` → *GET:FORMAT 响应（无 OK 前缀！）

**注意**: `ON`/`OFF`/`LEFT`/`RIGHT` 四个裸响应容易被忽略。它们来自板端的 *GET:DISPLAY 和 *GET:FORMAT 命令应答，不带 "OK" 前缀。

### 2.4 7 段数码管渲染（SevenSegDisplay, ui/seven_seg.py）

```python
class SevenSegDisplay(QWidget):
    def paintEvent(self, event):
        # 用 QPainter 绘制多边形组成 7 段数码管
        # 每段是一个 4 顶点 QPolygonF
        # 根据 CHAR_MAP[char] 的 bit 位决定亮/灭颜色
```

**段几何定义**: A(顶横), B(右上竖), C(右下竖), D(底横), E(左下竖), F(左上竖), G(中横) — 7 个多边形通过相对坐标计算，自动适配窗口大小。

**NIGHT 模式**: `num_digits = 4`，仅渲染前 4 位，其余空间留空。LED 阵列同步抑制（仅保留 LED0 心跳）。

### 2.5 数字孪生同步流程

```
板端按键 → *EVT:KEY FUNC → SerialWorker → ProtocolParser
    → MainWindow._on_serial_line → log_widget.append_recv

PC 虚拟按键 → MirrorPanel.key_pressed → MainWindow._on_virtual_key
    → *SET:KEY FUNC → SerialWorker.enqueue → 串口 → 板端 ProcessCommand
```

**双向同步保证**：
1. **增量上报**: *SET 处理、编辑闪烁、流水步进后立即 SendImmediateDisp()
2. **1Hz 全量心跳**: 主循环每秒发送 *EVT:DISP + *EVT:LED，覆盖丢失事件
3. **连接同步**: 建立连接 400ms 后发送 *PING、*GET:DISPLAY、*GET:FORMAT

PC 端无需额外重传机制，1Hz 心跳自动覆盖任何丢包。

### 2.6 控制面板（ControlPanel, ui/control_panel.py）

5 个标签页通过 `QTabWidget` 组织：

| 标签 | 包含的控件组 |
|------|-------------|
| Time/Date | *SET:DATE 下拉+手动、*SET:TIME 下拉+手动、*SET:ALARM 下拉+手动、*GET 按钮 |
| Display | DISPLAY ON/OFF、FORMAT LEFT/RIGHT、MODE DAY/NIGHT、MSG 输入 |
| System | PING/RST、NTP Sync、Voice Test、Auto Day/Night 复选框、Weather Fetch、*SET:KEY 虚拟按键 |
| Abbrev | 自由输入缩写命令、大小写混合演示按钮 |
| Stats | 刷新统计按钮、导出 CSV、Matplotlib 柱状图、事件日志表格 |

**信号连接**: `command_request`、`ntp_sync_requested`、`auto_dn_toggled`、`voice_test_requested`、`weather_requested` 五个信号发射到 MainWindow 统一处理。

### 2.7 NTP 对时（E1, main.py _ntp_sync 方法）

```python
def _ntp_sync(self, server="ntp.aliyun.com"):
    # 1. 构建回退链列表（用户选择 → aliyun → cn.pool → pool.ntp → windows）
    # 2. 后台线程依次尝试，每个 2 秒超时
    # 3. 成功 → 发送 *SET:DATE + *SET:TIME
    # 4. 失败 → 尝试下一个服务器
    # 5. 全部失败 → 状态栏显示 "NTP: failed"
```

**回退链策略**: 对中国大陆用户，阿里云 NTP 服务器响应最快（<50ms），`cn.pool.ntp.org` 次之。Windows 的 `time.windows.com` 有时被墙，放在最后。

### 2.8 语音引擎（§4.3, core/voice_engine.py）

```python
class VoiceEngine(QThread):
    def speak(self, text):
        # 构建 PowerShell 命令: Add-Type + SpeechSynthesizer
        # subprocess.Popen 异步启动，不阻塞 GUI
        # 每个 speak() 调用是独立的 PowerShell 进程
```

**为什么用 PowerShell 而不是 pyttsx3？**
- pyttsx3 在 QThread 中有 COM 线程模型冲突（Windows COM 对象不能在非创建线程中调用）
- PowerShell 调用 Windows 原生 SAPI5，零依赖安装
- 子进程隔离：即使 TTS 崩溃也不影响主程序

**触发场景**：
1. 整点报时：`_on_serial_line` 中检测 DISP 数据的 mm=00, ss=00
2. 闹钟播报：检测 *EVT:ALARM 事件
3. 测试按钮：朗读 "语音测试，S800智能联网时钟系统"

### 2.9 数据统计（E4, core/stats_logger.py）

```sql
-- 事件表结构
CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,        -- 时间戳 "2026-06-06 12:30:45"
    type TEXT NOT NULL,      -- alarm/timesync/connection/reset/error/weather
    category TEXT,            -- 子类别
    data TEXT                -- 附加数据
);
```

**统计查询**：
- `get_counts()`: 按 type 分组计数 → 摘要行
- `get_alarm_hours()`: 按小时统计闹钟次数 → Matplotlib 柱状图
- `get_recent(50)`: 最近 50 条 → 日志表格
- `export_csv(path)`: 全量导出 CSV

### 2.10 Agent 工具设计（core/agent.py）

S800Agent 使用 LangGraph 的 `create_react_agent` 构建 ReAct (Reasoning + Acting) 循环：

```python
class S800Agent:
    def __init__(self, send_command, trigger_ntp=None, trigger_weather=None):
        # 从 .env 读取 DeepSeek API 配置
        # 创建 ChatOpenAI LLM（指向 DeepSeek API）
        # 创建 12 个 @tool 工具函数（闭包注入回调）
        # create_react_agent(llm, tools, prompt=SYSTEM_PROMPT)
```

**工具函数闭包模式**（`_make_tools`）：
```python
def _make_tools(send_command, trigger_ntp, trigger_weather):
    @tool
    def set_time(hour: int, minute: int, second: int = 0) -> str:
        """Set the S800 clock time. hour: 0-23, minute: 0-59, second: 0-59."""
        # 参数验证 → *SET:TIME 命令 → 通过 send_command 闭包发送
        cmd = f"*SET:TIME HOUR MIN SEC {hour:02d} {minute:02d} {second:02d}\r\n"
        send_command(cmd)
        return f"Time set to {hour:02d}:{minute:02d}:{second:02d}"
    # ... 其余 11 个工具函数 ...
    return [set_time, set_date, ..., beep]
```

**fetch_weather 工具**（同步 HTTP，在 Agent 线程中执行）：
```python
@tool
def fetch_weather() -> str:
    resp = requests.get("https://wttr.in/Shanghai?format=%C+%t",
                         headers={"User-Agent": "S800-Clock/1.0"}, timeout=5)
    # 解析天气类型 → SUN/CLD/RAI/SNO/FOG/OVC
    # 提取温度数值
    send_command(f"*SET:WEA {temp} {wtype}\r\n")
    return f"Shanghai weather: {wtype} {temp}°C (raw: {raw})"
```

**beep 工具**（控制蜂鸣器时长）：
```python
@tool
def beep(duration_ms: int = 200) -> str:
    if not (10 <= duration_ms <= 5000):
        return "Error: duration must be 10-5000 ms"
    send_command(f"*SET:BEEP {duration_ms}\r\n")
    return f"Buzzer sounded for {duration_ms}ms"
```

**query_with_trace 方法**：运行完整 ReAct 循环，返回结构化 trace 列表供 UI 渲染：
```python
def query_with_trace(self, text: str):
    result = self._agent.invoke(
        {"messages": [{"role": "user", "content": text}]})
    # 遍历 messages：提取 thinking / tool_call / tool_result / response
    trace = []
    for msg in result["messages"]:
        if msg.type == "ai":
            if msg.tool_calls:
                trace.append(("thinking", msg.content))
                for tc in msg.tool_calls:
                    trace.append(("tool_call", (tc["name"], tc["args"])))
            elif msg.content:
                final_text = msg.content
        elif msg.type == "tool":
            trace.append(("tool_result", (msg.name, str(msg.content))))
    trace.append(("response", final_text))
    return trace
```

### 2.11 Agent 聊天面板（ui/agent_panel.py）

聊天式 UI 组件，包含消息区域（QScrollArea）和输入区域（QLineEdit + Send 按钮）。

**_WrapLabel 类**：自定义 QLabel，覆写 `sizeHint()` 和 `minimumSizeHint()` 返回 `QSize(0, height)`，强制布局引擎使用可用宽度计算 word-wrap 高度。解决了 QScrollArea 中 QLabel 不自动换行的经典 PyQt5 问题。

**消息气泡类型**：
| 类型 | 颜色 | 用途 |
|------|------|------|
| 系统消息 | 灰色 #F0F0F0 | 连接状态、使用提示 |
| 用户消息 | 蓝色 #0078D7 | 用户输入的命令文本 |
| Agent 回复 | 绿色 #E8F5E9 | LLM 最终文本回复 |
| 错误消息 | 红色 #FFEBEE | API 错误、网络异常 |
| 思考过程 | 黄色 #FFF8E1 | LLM 推理过程（thinking trace） |
| 工具调用 | 蓝色 #E3F2FD | 执行的工具名 + 参数 |
| 工具结果 | 灰色 #F3F3F3 | 工具返回值（缩进显示） |

**_AgentThread**：继承 QThread，在后台线程运行 `query_with_trace()`，完成后通过 `result_ready` 信号返回结构化 trace，UI 线程逐条渲染消息气泡。Send 按钮和输入框在线程运行期间禁用（防止并发请求）。

### 2.12 天气获取（E2, main.py _weather_fetch 方法）

```
wttr.in API (https://wttr.in/Shanghai?format=%C+%t)
    ↓ 返回 "Sunny +25°C"
    ↓ 解析: 天气状况 + 温度
    ↓ 映射: Sunny→SUNNY, Cloudy→CLOUD, Rain→RAINY, Snow→SNOW, Wind→WINDY
    ↓ 发送: *SET:WEATHER SUNNY 25
    ↓ 板端: g_weather_type=0, g_weather_temp=25, g_wx_received=true
    ↓ LED:  LED5=天气已接收, LED6=雨/雪, LED7=高温(>30°C)
    ↓ USER2: 数码管滚动显示天气单词
```

---

## 第三部分：关键算法补充

### 3.1 闰年判断（MonthDays 行 338）

```c
static int MonthDays(int year, int month) {
    // 非闰年各月天数
    if(month != 2) return days[month];
    // 2月: 400 年闰, 4 年闰, 100 年不闰
    if(year % 400 == 0) return 29;
    if(year % 100 == 0) return 28;
    if(year % 4 == 0) return 29;
    return 28;
}
```

### 3.2 链式时间进位（TimeTick 行 355）

```
秒+1 → if(秒>=60) {秒=0; 分+1}
    → if(分>=60) {分=0; 时+1}
        → if(时>=24) {时=0; 日+1}
            → if(日 > MonthDays(年,月)) {日=1; 月+1}
                → if(月>12) {月=1; 年+1}
```

### 3.3 ExtractInts 算法（行 650）

```c
// 从字符串中提取最多 maxN 个整数（跳过非数字字符）
// "*SET:DATE YEAR MONTH DATE 2026 06 01" → nums=[2026,6,1], 返回 3
static int ExtractInts(const char* s, int* nums, int maxN) {
    int n = 0;
    while(*s && n < maxN) {
        // 跳过非数字
        while(*s && !isdigit(*s) && !(*s == '-' && isdigit(*(s+1)))) s++;
        if(!*s) break;
        // 提取数字（支持负数）
        nums[n++] = atoi(s);
        // 跳过已解析的数字
        while(*s && (isdigit(*s) || *s == '-')) s++;
    }
    return n;
}
```

### 3.4 NormalizeCmd 算法（行 590）

```c
// 规范化：去空格/Tab + 转大写
// "*set:  format   left " → "*SET:FORMATLEFT"
static void NormalizeCmd(char* buf) {
    char* w = buf;
    for(char* r = buf; *r; r++) {
        if(*r == ' ' || *r == '\t') continue;  // 跳过空格/Tab
        *w++ = toupper(*r);                      // 转大写
    }
    *w = '\0';
}
```

---

## 第四部分：常见问题与调试技巧

### 4.1 串口不工作

1. 检查 `startup_rvmdk.S` 中向量表是否 `EXTERN UART0IntHandler` + `DCD UART0IntHandler`
2. 检查 Keil 链接器 map 文件，确认 `UART0IntHandler` 未被移除
3. 确认 PC 端波特率 = 115200，板端 UARTInit 设置一致
4. 确认行结束符为 `\r\n`（不是单独的 `\n`）

### 4.2 数码管闪烁/亮度不均

- Show() 函数中 Delay(1200) 循环次数影响亮度。值太小 → 亮度不足；值太大 → 闪烁
- 检查 I2C 通信是否稳定（400kHz 模式下偶尔有噪声）

### 4.3 PC 镜像不同步

- 确认发送了 `*PING` 后收到 `*PONG`（验证串口双向通信）
- 查看日志窗口中的 EVNT:DISP 是否每秒出现（1Hz 心跳）
- 检查 SendImmediateDisp 是否在预期路径被调用

### 4.4 语音不发声

- 确认 Windows 音频输出设备正常
- 确认 Voice 按钮为 "Voice: ON" 状态
- 检查 PowerShell 执行策略：`Get-ExecutionPolicy`（RemoteSigned 即可）
