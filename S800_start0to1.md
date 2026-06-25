# S800 智能联网时钟 — 从零开始写 main.c 完全指南

> 写给想独立完成这个大作业的同学。本文假设你已安装 Keil MDK、TI TivaWare/CMSIS Pack，并能编译一个空项目。

---

## 目录

1. [项目概览：你要做什么](#1-项目概览)
2. [推荐实现顺序（关键！）](#2-推荐实现顺序)
3. [Step 0：项目骨架与 startup 文件](#3-step-0项目骨架)
4. [Step 1：系统时钟 + SysTick 时基](#4-step-1系统时钟--systick)
5. [Step 2：I2C 驱动 7 段数码管](#5-step-2i2c-驱动-7-段数码管)
6. [Step 3：按键扫描（I2C + GPIO）](#6-step-3按键扫描)
7. [Step 4：UART 串口通信](#7-step-4uart-串口通信)
8. [Step 5：时钟走时 + 日期管理](#8-step-5时钟走时--日期)
9. [Step 6：开机动画](#9-step-6开机动画)
10. [Step 7：显示模式与编辑状态机](#10-step-7显示模式与编辑状态机)
11. [Step 8：闹钟](#11-step-8闹钟)
12. [Step 9：滚动消息（流水灯）](#12-step-9滚动消息)
13. [Step 10：串口协议解析](#13-step-10串口协议解析)
14. [Step 11：LED 辅助指示](#14-step-11led-辅助指示)
15. [Step 12：扩展功能](#15-step-12扩展功能)
16. [startup_rvmdk.S 的错误与修改](#16-startup_rvmdks-你必须修改的地方)

---

## 1. 项目概览

你要写的是一块 **TI TM4C1294** 开发板（S800 板）的固件。这块板上有：

| 硬件 | 接口 | 用途 |
|------|------|------|
| 8 位 7 段数码管 | I2C0 (TCA6424 @ 0x22) | 显示时间、日期、消息 |
| 8 个 LED | I2C0 (PCA9557 @ 0x18) | 状态指示 |
| 8 个按键 K1-K8 | I2C0 (TCA6424 Port0) | 用户输入 |
| 2 个 GPIO 按键 USER1/USER2 | PJ0, PJ1 | 扩展功能触发 |
| 蜂鸣器 | PK5 (PWM M0PWM7) | 闹钟/提示音 |
| UART0 | PA0(RX), PA1(TX) | PC 通信 (115200 8N1) |

**核心约束：**

- **裸机编程，无 RTOS**。所有代码在一个 `while(1)` 超级循环中运行。
- **SysTick 1ms 中断** 驱动一个全局计数器 `g_tick_ms`，所有定时由此派生。
- **主循环不做 `Delay_ms()` 阻塞**。扫描一次数码管（~16ms）就是自然的循环节拍。

---

## 2. 推荐实现顺序

**这是最重要的建议：不要一上来就写全部代码，按这个顺序逐步验证。**

```
1. SysTick → LED 心跳验证（你能看到板子在跑）
2. I2C 数码管驱动（静态 → 动态扫描）
3. 按键扫描（UART 打印验证按键值）
4. UART 接收中断（回显验证）
5. 时钟走时 + 日期进位
6. 开机动画（复用 1+2 模块）
7. 显示模式切换 + 编辑 FSM
8. 闹钟
9. 滚动消息
10. 完整串口协议解析
11. LED 指示体系
12. 扩展功能（天气/NTP/昼夜）
```

每一步都编译、烧录、验证通过后再做下一步。如果第 3 步出错，问题一定在第 3 步。

---

## 3. Step 0：项目骨架

### 3.1 文件清单

你的 Keil 项目至少需要：

```
S800_Firmware/
  main.c              ← 你写的所有代码放这里
  startup_rvmdk.S     ← 启动文件（需要修改！见 §16）
  uartstdio.c         ← TI 官方 UART 工具函数（可选）
  uart.h              ← UART 宏定义
  driverlib.lib       ← TI DriverLib 库文件
```

### 3.2 main.c 最简框架

```c
#include <stdint.h>
#include <stdbool.h>
#include "inc/hw_memmap.h"
#include "inc/hw_types.h"
#include "driverlib/gpio.h"
#include "driverlib/sysctl.h"
#include "driverlib/systick.h"
#include "driverlib/uart.h"
#include "driverlib/i2c.h"
#include "driverlib/pwm.h"
#include "driverlib/interrupt.h"
#include "driverlib/pin_map.h"

// 全局毫秒计数器 — 整个系统的时基
volatile uint32_t g_tick_ms = 0;

void SysTickIntHandler(void) {
    g_tick_ms++;
}

int main(void) {
    // 配置系统时钟
    SysCtlClockFreqSet((SYSCTL_XTAL_16MHZ | SYSCTL_OSC_INT |
                        SYSCTL_USE_PLL | SYSCTL_CFG_VCO_480), 20000000);

    // 配置 SysTick：1ms 周期
    SysTickPeriodSet(20000000 / 1000);
    SysTickIntEnable();
    SysTickEnable();

    while (1) {
        // 超级循环
    }
}
```

编译通过 → LED 部分再往下走。

---

## 4. Step 1：系统时钟 + SysTick

### 4.1 时钟配置

TM4C1294 使用内部 16 MHz 振荡器 → PLL 倍频到 480 MHz → 24 分频 → **20 MHz**。

```c
static uint32_t g_sysClock;

static void ClockInit(void) {
    g_sysClock = SysCtlClockFreqSet(
        (SYSCTL_XTAL_16MHZ | SYSCTL_OSC_INT |
         SYSCTL_USE_PLL | SYSCTL_CFG_VCO_480), 20000000);
}
```

注意 `SYSCTL_XTAL_16MHZ` 是必须的，即使你用内部振荡器——这设置 PLL 的参考分频比。

### 4.2 SysTick 配置

```c
static void SysTickInit(void) {
    SysTickPeriodSet(g_sysClock / 1000);  // 20000 = 1ms @ 20MHz
    SysTickIntEnable();
    SysTickEnable();
}
```

**中断优先级设置（非常重要）：**

```c
IntPriorityGroupingSet(3);            // 3 位组优先级
IntPrioritySet(INT_UART0, 3);         // UART 优先级 3（中）
IntPrioritySet(FAULT_SYSTICK, 0x0E0); // SysTick 优先级 7（最低）
IntMasterEnable();
```

SysTick 必须是**最低优先级**，否则 UART 收数据时会被延迟导致丢字节。

### 4.3 ISR 写法

```c
void SysTickIntHandler(void) {
    g_tick_ms++;
}
```

**不要**在 ISR 里调用 `printf`、I2C 读写、或任何耗时操作。ISR 只做 `g_tick_ms++`。

### 验收标准

- LED0 以 1Hz 闪烁（亮了说明时基正确）
- 用示波器测 PK5，500ms 高/500ms 低

---

## 5. Step 2：I2C 驱动 7 段数码管

### 5.1 I2C 总线拓扑

```
TM4C1294 (I2C0 Master)
  ├── TCA6424 (0x22) — 24位 IO 扩展器 → 按键 + 数码管
  │     Port0: 输入 (K1-K8 按键, 带上拉)
  │     Port1: 输出 (段选 a-g+dp, 共阴)
  │     Port2: 输出 (位选, 共阳, one-hot)
  └── PCA9557 (0x18) — 8位 IO 扩展器 → LED 灯条
        All 8 pins: 输出 (LED, 灌电流, 0=亮 1=灭)
```

### 5.2 I2C 初始化

```c
static void I2CInit(void) {
    SysCtlPeripheralEnable(SYSCTL_PERIPH_I2C0);
    SysCtlPeripheralEnable(SYSCTL_PERIPH_GPIOB);
    while (!SysCtlPeripheralReady(SYSCTL_PERIPH_I2C0)) {}
    while (!SysCtlPeripheralReady(SYSCTL_PERIPH_GPIOB)) {}

    // PB2=SCL, PB3=SDA
    GPIOPinConfigure(GPIO_PB2_I2C0SCL);
    GPIOPinConfigure(GPIO_PB3_I2C0SDA);
    GPIOPinTypeI2CSCL(GPIO_PORTB_BASE, GPIO_PIN_2);
    GPIOPinTypeI2C(GPIO_PORTB_BASE, GPIO_PIN_3);

    I2CMasterInitExpClk(I2C0_BASE, g_sysClock, true);  // true = 400kHz
    I2CMasterEnable(I2C0_BASE);

    // 配置 TCA6424: Port0=input, Port1=output, Port2=output
    I2C_Write(0x22, 0x0C, 0xFF);  // Port0 全部输入
    I2C_Write(0x22, 0x0D, 0x00);  // Port1 全部输出
    I2C_Write(0x22, 0x0E, 0x00);  // Port2 全部输出

    // 配置 PCA9557: 全部输出, 初始全灭
    I2C_Write(0x18, 0x03, 0x00);  // 全部输出
    I2C_Write(0x18, 0x01, 0xFF);  // 全部 LED 灭
}
```

### 5.3 I2C 读写函数

```c
static uint8_t I2C_Write(uint8_t dev, uint8_t reg, uint8_t data) {
    while (I2CMasterBusy(I2C0_BASE)) {}
    I2CMasterSlaveAddrSet(I2C0_BASE, dev, false);  // false = write
    I2CMasterDataPut(I2C0_BASE, reg);
    I2CMasterControl(I2C0_BASE, I2C_MASTER_CMD_BURST_SEND_START);
    while (I2CMasterBusy(I2C0_BASE)) {}
    I2CMasterErr(I2C0_BASE);  // 读一下清错误标志

    I2CMasterDataPut(I2C0_BASE, data);
    I2CMasterControl(I2C0_BASE, I2C_MASTER_CMD_BURST_SEND_FINISH);
    while (I2CMasterBusy(I2C0_BASE)) {}
    return (uint8_t)I2CMasterErr(I2C0_BASE);
}

static uint8_t I2C_Read(uint8_t dev, uint8_t reg) {
    while (I2CMasterBusy(I2C0_BASE)) {}
    I2CMasterSlaveAddrSet(I2C0_BASE, dev, false);
    I2CMasterDataPut(I2C0_BASE, reg);
    I2CMasterControl(I2C0_BASE, I2C_MASTER_CMD_SINGLE_SEND);
    while (I2CMasterBusy(I2C0_BASE)) {}
    I2CMasterErr(I2C0_BASE);
    Delay(100);

    I2CMasterSlaveAddrSet(I2C0_BASE, dev, true);  // true = read
    I2CMasterControl(I2C0_BASE, I2C_MASTER_CMD_SINGLE_RECEIVE);
    while (I2CMasterBusy(I2C0_BASE)) {}
    uint8_t val = I2CMasterDataGet(I2C0_BASE);
    Delay(100);
    return val;
}
```

**关键点：**
- **写寄存器用 `BURST_SEND_START` + `BURST_SEND_FINISH`**：先发寄存器地址，再发数据，中间不停 STOP。
- **读寄存器用 `SINGLE_SEND`（发地址+STOP）+ `SINGLE_RECEIVE`（换方向读）**。
- **每次 `I2CMasterControl()` 后必须等 `I2CMasterBusy()`**。
- **读操作中间需要 `Delay`** 给总线方向切换留时间。

### 5.4 7 段码表

```c
static const uint8_t Seg7Font[] = {
    0x3F, 0x06, 0x5B, 0x4F, 0x66, 0x6D, 0x7D, 0x07, 0x7F, 0x6F,  // 0-9
    0x77, 0x7C, 0x39, 0x5E, 0x79, 0x71, 0x3D, 0x76, 0x0F, 0x0E,  // A-J
    0x75, 0x38, 0x37, 0x54, 0x5C, 0x73, 0x67, 0x31, 0x49, 0x78,  // K-T
    0x3E, 0x1C, 0x7E, 0x64, 0x6E, 0x59, 0x00,                     // U-Z, blank(36)
    0x3F|0x80, 0x06|0x80, 0x5B|0x80, 0x4F|0x80, 0x66|0x80,       // 0.-4.
    0x6D|0x80, 0x7D|0x80, 0x07|0x80, 0x7F|0x80, 0x6F|0x80        // 5.-9.
};
```

bit7=0 表示不带小数点，bit7=1 表示带小数点。数字 0 = `0x3F`，0 带小数点 = `0x3F | 0x80` = `0xBF`。带小数点的数字用 `base + 37` 索引（37 是第一个带 DP 的条目）。

### 5.5 动态扫描（数码管刷新）

8 位数码管共享同一组段信号线。一次只能亮一位，靠快速轮流点亮来实现"同时亮"的视觉效果。

```c
static void Show(uint8_t* buf) {
    for (int i = 0; i < 8; i++) {
        // 打开第 i 位的共阳开关
        I2C_Write(0x22, 0x06, (uint8_t)(1 << i));   // Port2: 位选 one-hot
        // 发送段码
        I2C_Write(0x22, 0x05, Seg7Font[buf[i]]);     // Port1: 段选
        // 保持 ~2ms
        Delay(10000);
        // 关段 → 防止鬼影（上一位的残影出现在下一位）
        I2C_Write(0x22, 0x05, 0x00);
    }
}
```

**鬼影的产生原因：** 位选切换到下一位时，段选还没来得及更新，上一位的段码会短暂出现在下一位。**解法：先关段 → 换位 → 发新段码。**

### 5.6 装载时间/日期到显示缓冲

```c
static void LoadTime(uint8_t* buf, DateTime* t) {
    if (!g_reverse) {
        buf[0] = t->hour / 10;    buf[1] = t->hour % 10;
        buf[2] = t->minute / 10;  buf[3] = t->minute % 10;
        buf[4] = t->second / 10;  buf[5] = t->second % 10;
        buf[6] = buf[7] = 36;     // blank
        buf[1] += 37;             // hour 和 minute 之间有小数点（HH.MM）
        buf[3] += 37;             // minute 和 second 之间有小数点（MM.SS）
    } else {
        // RIGHT 模式: 数字逆序
        buf[7] = t->hour / 10;    buf[6] = t->hour % 10;
        buf[5] = t->minute / 10;  buf[4] = t->minute % 10;
        buf[3] = t->second / 10;  buf[2] = t->second % 10;
        buf[0] = buf[1] = 36;
        buf[3] += 37;
        buf[5] += 37;
    }
}
```

### 验收标准

- 8 位均匀亮度，无闪烁、无鬼影
- 改变 buf 内容，数码管即时更新
- I2C 通信无报错

---

## 6. Step 3：按键扫描

### 6.1 两路按键

| 来源 | 接口 | 特性 |
|------|------|------|
| K1-K8 (8 个按键) | I2C 读 TCA6424 Port0 | 按下=0，抬起=1，总线上拉 |
| USER1/USER2 | GPIO PJ0/PJ1 | 按下=0，抬起=1，内部上拉 |

### 6.2 读 I2C 按键

```c
static uint8_t ReadKeys(void) {
    return I2C_Read(0x22, 0x00);  // TCA6424 Port0 输入寄存器
}
// 返回值: bit=0 表示该键被按下, 0xFF = 无按键
```

### 6.3 读 GPIO 按键

```c
static uint8_t ReadGpioButtons(void) {
    uint8_t r = 0;
    if ((GPIOPinRead(GPIO_PORTJ_BASE, GPIO_PIN_0) & GPIO_PIN_0) == 0)
        r |= 0x01;  // USER1 按下
    if ((GPIOPinRead(GPIO_PORTJ_BASE, GPIO_PIN_1) & GPIO_PIN_1) == 0)
        r |= 0x02;  // USER2 按下
    return r;
}
```

### 6.4 PJ0/PJ1 解锁

TM4C1294 复位后 PJ0（NMI）和 PJ1 被硬件锁定。必须解锁后才能重配置：

```c
static void GPIOInit(void) {
    SysCtlPeripheralEnable(SYSCTL_PERIPH_GPIOJ);
    while (!SysCtlPeripheralReady(SYSCTL_PERIPH_GPIOJ)) {}

    // 解锁魔法序列
    HWREG(GPIO_PORTJ_BASE + 0x520) = 0x4C4F434B;  // GPIO_LOCK_KEY
    HWREG(GPIO_PORTJ_BASE + 0x524) = 0x03;         // 解锁 bit0+bit1

    GPIOPinTypeGPIOInput(GPIO_PORTJ_BASE, GPIO_PIN_0 | GPIO_PIN_1);
    GPIOPadConfigSet(GPIO_PORTJ_BASE, GPIO_PIN_0,
                     GPIO_STRENGTH_2MA, GPIO_PIN_TYPE_STD_WPU);
    GPIOPadConfigSet(GPIO_PORTJ_BASE, GPIO_PIN_1,
                     GPIO_STRENGTH_2MA, GPIO_PIN_TYPE_STD_WPU);
}
```

### 6.5 边沿检测

在主循环中做边沿检测（`last & ~cur` = 1→0 跳变 = 按下事件）：

```c
uint8_t curKey = ReadKeys();
uint8_t pressed = lastKey & ~curKey;

if (pressed & 0x01) { /* K1=FUNC 按下 */ }
if (pressed & 0x02) { /* K2=SHIFT 按下 */ }
// ...

lastKey = curKey;
```

### 验收标准

- 按 K1 → UART 发 `*EVT:KEY FUNC`
- 1 秒内连续按 3 次不丢键
- 长按 1 秒以上能被检测到

---

## 7. Step 4：UART 串口通信

### 7.1 初始化

```c
static void UARTInit(void) {
    SysCtlPeripheralEnable(SYSCTL_PERIPH_UART0);
    SysCtlPeripheralEnable(SYSCTL_PERIPH_GPIOA);
    while (!SysCtlPeripheralReady(SYSCTL_PERIPH_UART0)) {}
    while (!SysCtlPeripheralReady(SYSCTL_PERIPH_GPIOA)) {}

    GPIOPinConfigure(GPIO_PA0_U0RX);
    GPIOPinConfigure(GPIO_PA1_U0TX);
    GPIOPinTypeUART(GPIO_PORTA_BASE, GPIO_PIN_0 | GPIO_PIN_1);

    UARTConfigSetExpClk(UART0_BASE, g_sysClock, 115200,
        UART_CONFIG_WLEN_8 | UART_CONFIG_STOP_ONE | UART_CONFIG_PAR_NONE);

    UARTIntEnable(UART0_BASE, UART_INT_RX | UART_INT_RT);
    IntEnable(INT_UART0);
}
```

**注意两个中断源都要开：**
- `UART_INT_RX`：收到一个字节
- `UART_INT_RT`：接收超时（32 bit 时间无新字节，约 2.8ms @ 115200）

RT 中断让你能在 PC 发完一行后及时处理，而不是等下一字节才触发。

### 7.2 TX 发送（阻塞，主循环调用）

```c
static void UART_Tx(const char* s) {
    while (*s) {
        UARTCharPut(UART0_BASE, *s);
        s++;
    }
}
```

TX 是阻塞的，但在主循环调用没问题。收发频率低（最多每秒几次命令 + 1Hz 心跳），UART FIFO 够用。

### 7.3 RX 中断服务函数

```c
static char     g_rx_buf[128];
static volatile uint16_t g_rx_idx = 0;
static volatile bool     g_rx_ready = false;
static volatile bool     g_rx_overflow = false;

void UART0IntHandler(void) {
    uint32_t status = UARTIntStatus(UART0_BASE, true);
    UARTIntClear(UART0_BASE, status);

    if (status & (UART_INT_RX | UART_INT_RT)) {
        while (UARTCharsAvail(UART0_BASE)) {
            int32_t c = UARTCharGetNonBlocking(UART0_BASE);
            if (c == -1) break;

            if (c == '\r' || c == '\n') {
                if (g_rx_overflow) {
                    g_rx_ready = true;   // 超长行 → 主循环发 ERROR
                    g_rx_idx = 0;
                    continue;
                }
                if (g_rx_idx > 0 && !g_rx_ready) {
                    g_rx_buf[g_rx_idx] = '\0';
                    g_rx_ready = true;   // 通知主循环处理
                }
                g_rx_idx = 0;            // 下一行从 0 开始
                continue;
            }

            if (g_rx_overflow) continue;     // 丢弃溢出部分
            if (g_rx_idx >= 64) {             // 超过 64 → 溢出
                g_rx_overflow = true;
                continue;
            }
            g_rx_buf[g_rx_idx++] = (char)c;
        }
    }
}
```

**ISR 设计精要：**

1. **ISR 只收字节、不解析命令**。解析在 `ProcessCommand()` 里，主循环调用。
2. **`g_rx_ready` 防重入**：收到 `\r\n` 时如果 `g_rx_ready` 已经 true（上一行还没被主循环处理），不覆盖。
3. **超长行保护**：超过 64 字符触发 overflow，主循环回复 `ERROR LINE TOO LONG`。
4. **支持 `\r`、`\n`、`\r\n`** 三种行尾。

### 7.4 主循环中的命令处理

```c
if (g_rx_ready) {
    uint32_t saved = IntMasterDisable();  // 关中断保护临界区
    bool overflow = g_rx_overflow;
    if (!overflow) {
        strncpy(g_tx_buf, g_rx_buf, 128);
    }
    g_rx_ready = false;
    g_rx_overflow = false;
    if (!saved) IntMasterEnable();

    if (overflow) {
        UART_Tx("ERROR LINE TOO LONG\r\n");
    } else {
        ProcessCommand(g_tx_buf);
    }
}
```

### 验收标准

- 串口助手发 `*PING` → 收到 `*PONG <秒数>`
- 发 `ABC\r\n` → 收到 `ERROR UNKNOWN`
- 发 80 个字符的超长行 → 收到 `ERROR LINE TOO LONG`
- 粘包（`*PING*PING*PING`）不丢数据

---

## 8. Step 5：时钟走时 + 日期

### 8.1 数据结构

```c
typedef struct {
    uint16_t year;
    uint8_t  month;
    uint8_t  day;
    uint8_t  hour;
    uint8_t  minute;
    uint8_t  second;
} DateTime;
```

### 8.2 1 秒走时

```c
static void TimeTick(void) {
    g_now.second++;
    if (g_now.second >= 60) { g_now.second = 0; g_now.minute++; }
    if (g_now.minute >= 60) { g_now.minute = 0; g_now.hour++; }
    if (g_now.hour >= 24)   { g_now.hour = 0;   g_now.day++; }
    if (g_now.day > MonthDays(g_now.year, g_now.month)) {
        g_now.day = 1; g_now.month++;
    }
    if (g_now.month > 12) { g_now.month = 1; g_now.year++; }
    if (g_now.year > 2099) g_now.year = 2020;
}
```

**主循环 1 秒触发：**

```c
uint32_t last1s = 0;
while (1) {
    if ((g_tick_ms - last1s) >= 1000) {
        last1s = g_tick_ms;
        TimeTick();
    }
    Show(g_disp_buf);
    // ...按键、UART 等其他处理
}
```

### 8.3 闰年判断

```c
static uint8_t MonthDays(uint16_t year, uint8_t month) {
    if (month == 2) {
        if ((year % 400 == 0) || (year % 4 == 0 && year % 100 != 0))
            return 29;
        return 28;
    }
    static const uint8_t days[] = {31,28,31,30,31,30,31,31,30,31,30,31};
    return days[month - 1];
}
```

### 验收标准

- 23:59:59 → 00:00:00 进位正确
- 2024-02-28 → 2024-02-29（闰年）
- 2025-02-28 → 2025-03-01（非闰年）

---

## 9. Step 6：开机动画

### 9.1 时序设计

开机动画在主循环前执行，阻塞约 6 秒：

| 阶段 | 显示内容 | 时长 | LED |
|------|---------|------|-----|
| 1 | 8 个 8 闪烁 ×5 次 | ~3s | 全亮/全灭交替 |
| 2 | 学号后 8 位 | ~2s | 交替亮 (0xAA) |
| 3 | 姓名拼音 | ~2s | 交替亮 (0x55) |
| 4 | 版本号 | ~1s | 全灭 |

### 9.2 代码

```c
static void BootAnimation(void) {
    int i, j;

    // 替换为你的学号和姓名拼音
    uint8_t id[]   = {5,0,9,1,0,0,5,4};                          // 学号
    uint8_t name[] = {33,18,10,23,29,10,24,36};                  // 拼音首字母
    uint8_t ver[]  = {31,1,36,0,36,36,36,36};                    // V1.0___
    uint8_t all8[] = {8,8,8,8,8,8,8,8};
    uint8_t blank[]= {36,36,36,36,36,36,36,36};

    // Phase 1: 全亮全灭闪烁 5 次
    for (i = 0; i < 5; i++) {
        LED_Write(0xFF);
        for (j = 0; j < 25; j++) Show(all8);
        LED_Write(0x00);
        for (j = 0; j < 15; j++) Show(blank);
    }

    // Phase 2-4: 静态显示
    LED_Write(0xAA);
    for (j = 0; j < 125; j++) Show(id);

    LED_Write(0x55);
    for (j = 0; j < 125; j++) Show(name);

    LED_Write(0x00);
    for (j = 0; j < 60; j++) Show(ver);
}
```

`Show()` 循环次数 ≈ 所需毫秒数 / 16ms（一次全扫约 16ms）。所以 125 次 ≈ 2 秒。

### 验收标准

- 四种显示清晰可辨
- 总时长 4-8 秒
- 动画结束后正常进入时间显示

---

## 10. Step 7：显示模式与编辑状态机

### 10.1 显示模式

```c
typedef enum { MODE_TIME, MODE_DATE, MODE_ALARM, MODE_YEAR } DisplayMode;

// DISP 键在 NORMAL 态切换
if (key == KEY_DISP && g_state == STATE_NORMAL) {
    g_disp_mode = (g_disp_mode + 1) % MODE_COUNT;
}
```

### 10.2 编辑状态机

```
NORMAL ⇄ EDIT_DATE ⇄ EDIT_TIME ⇄ EDIT_ALARM
  (FUNC 短按循环)
```

**状态转换：**

```c
static void KeyFunc(void) {
    if (g_alarm_ringing) {
        g_alarm_ringing = false;   // 闹钟优先: FUNC 关闹钟
        BuzzerOff();
        return;
    }
    switch (g_state) {
        case STATE_NORMAL:     EditEnter(STATE_EDIT_DATE);  break;
        case STATE_EDIT_DATE:  EditEnter(STATE_EDIT_TIME);  break;
        case STATE_EDIT_TIME:  EditEnter(STATE_EDIT_ALARM); break;
        case STATE_EDIT_ALARM: g_state = STATE_NORMAL;      break;
    }
}
```

**进入编辑：** 把当前时间/闹钟快照到编辑缓冲区。

```c
static void EditEnter(SysState new_st) {
    switch (new_st) {
        case STATE_EDIT_DATE:  g_edit = g_now;   break;
        case STATE_EDIT_TIME:  g_edit = g_now;   break;
        case STATE_EDIT_ALARM: g_edit = g_alarm; break;
    }
    g_state = new_st;
    g_edit_field = FIELD_HOUR;
    g_edit_idle = g_tick_ms;   // 记录编辑开始时间
}
```

**SHIFT 键：** 切换编辑位（HOUR → MINUTE → SECOND → HOUR 循环）。

**ADD 键：** 当前位 +1，注意边界钳位（小时 0-23，分秒 0-59，日期按月份天数）。

**SAVE 键（或 FUNC 长按 1 秒）：** 验证并保存。

```c
static void EditSave(void) {
    switch (g_state) {
        case STATE_EDIT_TIME:
            if (g_edit.hour <= 23 && g_edit.minute <= 59 && g_edit.second <= 59) {
                g_now = g_edit;
                g_state = STATE_NORMAL;
            }
            break;
        // ... DATE 和 ALARM 同理
    }
}
```

**5 秒无操作自动退出（不保存）：**

```c
if (g_state != STATE_NORMAL) {
    if ((g_tick_ms - g_edit_idle) >= 5000) {
        g_state = STATE_NORMAL;
    }
}
```

**闪烁实现：** 250ms 周期翻转 `g_blink_on`。当 `g_blink_on==true` 时，`BuildDisplay()` 把当前编辑字段清零（显示为空白），产生闪烁效果。

### 验收标准

- FUNC 循环切模式
- SHIFT 移动闪烁位
- ADD 进位正确
- SAVE 保存生效
- 5 秒无操作退出不保存

---

## 11. Step 8：闹钟

### 11.1 触发比对

每秒钟比对 `g_now` 和 `g_alarm`：

```c
if (!g_alarm_ringing && g_alarm_enable) {
    if (g_now.hour == g_alarm.hour &&
        g_now.minute == g_alarm.minute &&
        g_now.second == g_alarm.second &&
        g_tick_ms > 2000) {  // 跳过开机前 2 秒
        g_alarm_ringing = true;
        g_alarm_start = g_tick_ms;
        UART_Tx("*EVT:ALARM\r\n");
    }
}
```

### 11.2 节奏式响铃

```c
if (g_alarm_ringing) {
    uint32_t elapsed = g_tick_ms - g_alarm_start;

    // 10 秒自动停止
    if (elapsed >= 10000) {
        g_alarm_ringing = false;
        BuzzerOff();
        UART_Tx("*EVT:ALARM_OFF\r\n");
    }
    // 200ms 响 / 200ms 停 节奏
    else if (!g_night_mode) {
        if ((elapsed % 400) < 200)
            PWMOutputState(BUZZER_PWM_BASE, BUZZER_PWM_OUT_BIT, true);
        else
            PWMOutputState(BUZZER_PWM_BASE, BUZZER_PWM_OUT_BIT, false);
    }
}
```

### 11.3 蜂鸣器初始化

```c
static void BuzzerInit(void) {
    SysCtlPeripheralEnable(SYSCTL_PERIPH_PWM0);
    SysCtlPeripheralEnable(SYSCTL_PERIPH_GPIOK);
    while (!SysCtlPeripheralReady(SYSCTL_PERIPH_PWM0)) {}

    GPIOPinTypePWM(GPIO_PORTK_BASE, GPIO_PIN_5);
    GPIOPinConfigure(GPIO_PK5_M0PWM7);

    uint32_t load = (g_sysClock / 523) - 1;  // 523Hz ≈ C5
    PWMGenConfigure(PWM0_BASE, PWM_GEN_3,
                    PWM_GEN_MODE_DOWN | PWM_GEN_MODE_NO_SYNC);
    PWMGenPeriodSet(PWM0_BASE, PWM_GEN_3, load);
    PWMPulseWidthSet(PWM0_BASE, PWM_OUT_7, load / 2);  // 50% 占空比
    PWMGenEnable(PWM0_BASE, PWM_GEN_3);
    PWMOutputState(PWM0_BASE, PWM_OUT_7_BIT, false);    // 初始关
}
```

### 验收标准

- 到点必响
- 10 秒自动停止
- FUNC 键立即停止
- NIGHT 模式不响铃

---

## 12. Step 9：滚动消息

### 12.1 数据模型

```c
static char     g_scroll_msg[64];
static uint8_t  g_scroll_len = 0;
static uint8_t  g_scroll_pos = 0;         // 当前偏移
static uint8_t  g_scroll_wrap_count = 0;  // 完成轮数
static bool     g_scroll_active = false;
```

### 12.2 显示逻辑

- **≤8 字符：** 静态显示 2.5 秒后自动返回时钟
- **>8 字符：** 流水滚动，完整滚完一轮后自动返回

在主循环中推进滚动：

```c
if (g_scroll_active && g_scroll_len > 8) {
    uint32_t interval = g_scroll_speed ? 250 : 500;
    if ((g_tick_ms - g_scroll_next) >= interval) {
        g_scroll_next = g_tick_ms;
        g_scroll_pos++;
        if (g_scroll_pos >= g_scroll_len) {
            g_scroll_pos = 0;
            g_scroll_wrap_count++;
        }
        g_disp_dirty = true;
        if (g_scroll_wrap_count >= 1)
            g_scroll_auto_clear = g_tick_ms;  // 滚完一圈触发自动清除
    }
}

// 自动清除
if (g_scroll_active && g_scroll_auto_clear > 0 && g_tick_ms >= g_scroll_auto_clear) {
    g_scroll_active = false;
    g_disp_dirty = true;
}
```

### 12.3 方向支持

`g_reverse==true` 时，滚动方向也反转（从右往左变成从左往右）：

```c
if (!g_reverse) {
    g_scroll_pos++;                   // 左移：pos 增大
} else {
    if (g_scroll_pos == 0)
        g_scroll_pos = g_scroll_len - 1;
    else
        g_scroll_pos--;               // 右移：pos 减小
}
```

---

## 13. Step 10：串口协议解析

这是最复杂的部分。核心函数是 `ProcessCommand(char* cmd)`。

### 13.1 三条容错规则（§5.1）

1. **大小写不敏感** → 比较前统一转大写
2. **空格容错** → 解析前去掉所有空格和 TAB
3. **缩写支持** → 模板中大写字母是必输的，小写字母可省略

### 13.2 缩写匹配算法

```c
// 检查 input 是否是 template 的有效缩写
// 规则: template 中大写字母 → input 必须出现并匹配
//       template 中小写字母 → 可被跳过
//       input 不能有多余字符
static bool IsAbbrev(const char* input, const char* template) {
    const char* orig = input;
    while (*template) {
        if (*input == '\0') {
            // input 结束了，template 剩下的必须全是小写（可选）
            while (*template) {
                if (*template >= 'A' && *template <= 'Z') return false;
                template++;
            }
            return true;
        }
        char ic = toupper(*input);
        char tc = toupper(*template);
        if (ic == tc) { input++; template++; }        // 匹配，双方前进
        else if (islower(*template)) { template++; }  // 可选字母，跳过
        else return false;                            // 不匹配
    }
    return (*input == '\0');  // input 必须刚好用完
}
```

**示例：**

| input | template `"FORmat"` | 结果 |
|-------|---------------------|------|
| `FOR` | F→F✓, O→O✓, R→R✓, template 余下 `mat` 全小写 → 合法 | true |
| `FORM` | F→F✓, O→O✓, R→R✓, M→m✓ | true |
| `FO` | F→F✓, O→O✓, template 余下 `Rmat`，R 是大写 → 不合法 | false |
| `FORMAT` | 完整匹配 | true |

### 13.3 命令归一化

在大部分命令处理前调用：

```c
static void NormalizeCmd(char* buf) {
    char *r = buf, *w = buf;
    while (*r) {
        if (*r != ' ' && *r != '\t') {
            *w = toupper(*r);
            w++;
        }
        r++;
    }
    *w = '\0';
}
```

**重要例外：`*SET:MSG` 不能先归一化**，因为消息文本要保留原始大小写。处理逻辑：在 `NormalizeCmd` 之前先检查 `*SET:MSG` 前缀，匹配到了就直接取原文。

### 13.4 ProcessCommand 骨架

```c
static void ProcessCommand(char* cmd) {
    // === 第一步：处理不需要归一化的命令 ===

    // *SET:MSG（保留原文大小写和空格）
    if (IsAbbrev(cmd, "*SET:MSg")) {
        // 取 arg 部分的原始文本, 放入 g_scroll_msg
        // 回复 OK + *EVT:DISP
        return;
    }

    // *SET:DATE / *SET:TIME / *SET:ALARM / *SET:WEA / *SET:BEEP
    // 这些也用缩写前缀 + 参数关键词匹配，在 NormalizeCmd 前处理
    if (MatchPrefix(cmd, "*SET:DATE")) { /* 处理日期设置 */ return; }
    // ...

    // *NTP SYNC
    if (strncmp(cmd, "*NTP SYNC", 9) == 0) { /* 设置同步标志 */ return; }

    // === 第二步：归一化 ===
    NormalizeCmd(cmd);

    // === 第三步：处理归一化后的命令 ===

    // *PING
    if (IsAbbrev(cmd, "*Ping")) {
        sprintf(g_tx_buf, "*PONG %u\r\n", (uint16_t)(g_tick_ms / 1000));
        UART_Tx(g_tx_buf);
        return;
    }

    // *RST
    if (IsAbbrev(cmd, "*Rst")) { /* 恢复出厂设置 */ return; }

    // *SET:...
    if (strncmp(cmd, "*SET:", 5) == 0) {
        char* param = cmd + 5;

        if (IsAbbrev(param, "DISplay")) { /* *SET:DISPLAY ON/OFF */ return; }
        if (IsAbbrev(param, "FORmat"))   { /* *SET:FORMAT LEFT/RIGHT */ return; }
        if (IsAbbrev(param, "MODe"))     { /* *SET:MODE DAY/NIGHT */ return; }
        if (IsAbbrev(param, "KEY"))      { /* *SET:KEY FUNC/SHIFT/... */ return; }
        if (IsAbbrev(param, "LED"))      { /* *SET:LED XX */ return; }

        UART_Tx("ERROR UNKNOWN SET\r\n");
        return;
    }

    // *GET:...
    if (strncmp(cmd, "*GET:", 5) == 0) {
        char* param = cmd + 5;
        if (IsAbbrev(param, "TIMe"))    { /* 回复当前时间 */ return; }
        if (IsAbbrev(param, "DATe"))    { /* 回复当前日期 */ return; }
        if (IsAbbrev(param, "ALARM"))   { /* 回复闹钟设置 */ return; }
        if (IsAbbrev(param, "DISplay")) { /* 回复 ON/OFF */ return; }
        if (IsAbbrev(param, "FORmat"))  { /* 回复 LEFT/RIGHT */ return; }
        UART_Tx("ERROR UNKNOWN GET\r\n");
        return;
    }

    UART_Tx("ERROR UNKNOWN\r\n");
}
```

### 13.5 关键词参数解析

用于 `*SET:DATE` / `*SET:TIME` / `*SET:ALARM` 等有命名字段的命令。

```c
// 在字符串中查找关键词（作为独立单词，用缩写匹配）
static int HasKeyword(const char* params, const char* templ) {
    // 把 params 按空格/数字边界切分单词
    // 对每个纯字母单词调用 IsAbbrev(word, templ)
    // 返回 1 表示找到了
}

// 从字符串中提取整数列表
static int ExtractInts(const char* s, int* nums, int maxN) {
    // 遍历字符串，跳过非数字字符
    // 遇到数字连续读取，转成 int 存入 nums
    // 返回实际提取到的整数个数
}
```

**处理 `*SET:TIME HOUR 15 MIN 30 SEC 0`：**
1. 匹配前缀 `*SET:TIME`
2. `HasKeyword("HOUR 15 MIN 30 SEC 0", "HOUR")` → true
3. `HasKeyword` 同样检查 `MIN`（匹配模板 `"MINute"` 中的 MIN 大写部分）和 `SEC`
4. `ExtractInts` 提取 [15, 30, 0]
5. 按关键词出现顺序对应数值：第一个数字给 HOUR，第二个给 MINute，第三个给 SEC

### 13.6 *GET 命令中 FORMAT RIGHT 的影响

当 `g_reverse==true` 时，所有 `*GET` 应答字符串要逆序输出：

```c
// *GET:TIME 正常: "OK 12.30.45"
// *GET:TIME RIGHT: "OK 54.03.21"  (每位数字都颠倒)
if (AbbrevMatch(param, "TIMe") > 0) {
    if (!g_reverse)
        sprintf(g_tx_buf, "OK %02d.%02d.%02d\r\n",
                g_now.hour, g_now.minute, g_now.second);
    else
        sprintf(g_tx_buf, "OK %d%d.%d%d.%d%d\r\n",
                g_now.second%10, g_now.second/10,
                g_now.minute%10, g_now.minute/10,
                g_now.hour%10, g_now.hour/10);
    UART_Tx(g_tx_buf);
    return;
}
```

### 验收标准

每条 `*SET`/`*GET` 命令的 3 种缩写都能正确响应。用串口助手逐一测试全部 12+ 条命令。

---

## 14. Step 11：LED 辅助指示

### 14.1 LED 分配

| LED | 功能 | 行为 |
|-----|------|------|
| LED0 | 心跳 | 1Hz 闪烁 (500ms on / 500ms off) |
| LED1 | 闹钟 | 使能 = 常亮, 响铃 = 200ms 快闪 |
| LED2 | 编辑 | 编辑态常亮 |
| LED3 | UART | 收发时亮 100ms |
| LED4 | 晴 | 天气 SUN 时常亮 |
| LED5 | 雨雪 | 天气 RAI/SNO 时 1Hz 呼吸 |
| LED6 | 高温 | 温度 ≥ 30°C 常亮 |
| LED7 | 同步 | NTP 对时后常亮 |

### 14.2 主循环 LED 更新

```c
static void LED_Write(uint8_t mask) {
    I2C_Write(0x18, 0x01, ~mask);  // PCA9557: 0=亮, 1=灭, 所以取反
}

// 主循环中
uint8_t mask = 0;
if ((g_tick_ms % 1000) < 500) mask |= 0x01;  // LED0 心跳

if (!g_night_mode) {
    if (g_alarm_ringing && ((g_tick_ms % 400) < 200)) mask |= 0x02;
    else if (g_alarm_enable && !g_alarm_ringing) mask |= 0x02;

    if (g_state != STATE_NORMAL) mask |= 0x04;           // LED2 编辑态
    if (g_led_rx_timer > 0) { g_led_rx_timer--; mask |= 0x08; }
    if (g_led_tx_timer > 0) { g_led_tx_timer--; mask |= 0x08; }
    // ... LED4-7 同理
}
LED_Write(mask);
```

### 14.3 NIGHT 模式处理

NIGHT 模式下 LED 只有心跳（LED0），其余全部熄灭。

---

## 15. Step 12：扩展功能

做完以上 11 步已经有了完整的基础功能（"及格"线）。以下扩展功能可以加分：

### E1: NTP 网络对时（+2 分）
- PC 端用 `ntplib` 发 NTP 请求 → 获得精确时间 → 串口发给 MCU
- MCU 收到 `*SET:DATE/TIME` 后更新本地时间
- MCU 板上 LED7 指示同步状态

### E2: 天气获取（+2 分）
- PC 端从 wttr.in 抓天气 → 解析温度和天气码 → `*SET:WEA T COND` 发给 MCU
- MCU 显示天气在 LED4-LED6 上
- 按 USER2 在数码管显示 5 秒天气信息

### E3: 自动昼夜（+2 分）
- PC 端用 `astral` 计算当地日出日落时间
- 自动发 `*SET:MODE DAY` 或 `*SET:MODE NIGHT` 给 MCU
- NIGHT 模式下 MCU 只显示 4 位（HH.MM），关非心跳 LED，闹钟不响

### §4.3 自主功能（+8 分）
- 这里可以自由发挥，老师看重**原创性**

---

## 16. startup_rvmdk.S：你必须修改的地方

TI 官方提供的 `startup_rvmdk.S` 是一个**通用启动模板**，直接拿来用会出问题。以下是必须修改的内容：

### 错误 1：缺少中断处理函数的 EXTERN 声明

**现象：** 编译时报 `Undefined symbol SysTickIntHandler`、`Undefined symbol UART0IntHandler`

**原因：** 你的 C 代码中定义了 `SysTickIntHandler()` 和 `UART0IntHandler()`，但汇编向量表在引用这些符号之前，没有用 `EXTERN` 声明它们是从外部 C 文件来的。

**修复：** 在向量表之前添加两行：

```asm
        EXTERN  SysTickIntHandler
        EXTERN  UART0IntHandler
```

这两行必须出现在 `__Vectors` 标签之前（大约在第 77-78 行的位置）。

### 错误 2：向量表中 SysTick 和 UART0 条目指向了默认空 handler

**现象：** SysTick 不触发、UART 中断收不到数据（程序不崩溃但功能不工作）

**原因：** 模板将所有中断向量都指向 `IntDefaultHandler`（一个死循环），你必须把对应位置改掉。

**修复：** 在向量表中找到 SysTick（第 15 号）和 UART0（第 21 号），替换为你的 handler：

```asm
__Vectors
        DCD     StackMem + Stack            ; Top of Stack
        DCD     Reset_Handler               ; Reset Handler
        ; ... 中间跳过 ...
        DCD     SysTickIntHandler           ; SysTick — 原来是 IntDefaultHandler !
        ; ...
        DCD     UART0IntHandler             ; UART0  — 原来是 IntDefaultHandler !
```

位置怎么算：
- 向量 0 = SP 初始值
- 向量 1 = Reset
- 向量 15 = SysTick（第 16 个条目）
- 向量 21 = UART0 Rx/Tx（第 22 个条目）

### 错误 3：栈大小不够

**现象：** 程序运行一段时间后 HardFault，或者 `sprintf` 执行后飞掉

**原因：** 默认 `Stack EQU 0x00000200`（512 字节）。这个项目用了 `sprintf`、多层函数调用、局部大数组，512 字节远远不够。`sprintf` 一行就可能吃掉 200+ 字节栈空间。

**修复：** 将第 31 行改为：

```asm
Stack   EQU     0x00000800    ; 2048 字节，给 sprintf 留够空间
```

如果是调试阶段，甚至可以设 0x1000（4096 字节），稳定后再调小。

### 错误 4：Heap 大小可能导致 malloc 失败

**现象：** 如果你用了 `malloc`（本项目不需要，但有些同学可能用），`malloc` 返回 NULL。

**原因：** 默认 `Heap EQU 0x00000000`，堆空间为 0。

**修复：** 如果需要动态分配，改为：

```asm
Heap    EQU     0x00000400    ; 最少 1KB
```

本项目的参考实现没有用 `malloc`，所以保持 0 没问题。

### 错误 5：__MICROLIB 还是标准 C 库？

**现象：** 链接时出现 `__use_two_region_memory` 相关错误

**原因：** 启动文件的堆栈初始化代码有条件编译：

```asm
    IF :DEF: __MICROLIB
        EXPORT  __initial_sp
        EXPORT  __heap_base
        EXPORT  __heap_limit
    ELSE
        IMPORT  __use_two_region_memory
        EXPORT  __user_initial_stackheap
    ENDIF
```

如果你在 Keil 中勾选了 "Use MicroLIB"（推荐），就进入 `IF` 分支；否则进入 `ELSE` 分支。

**修复：** 在 Keil 项目选项 → Target → 勾选 **"Use MicroLIB"**。MicroLIB 代码体积更小，串口和 `sprintf` 完全够用。

### 错误 6（进阶）：FPU 启用顺序

**现象：** 代码中用到了 `float`/`double`，一运行就 HardFault

**原因：** 启动代码在 call `__main` 之前必须启用 FPU。本模板已经写了 FPU 启用代码（第 235-239 行），直接用没有问题。但如果同学从别处复制了一份缺少 FPU 初始化的启动代码，浮点运算就会 HardFault。

**免责声明：** FPU 启用代码已经在 TI 官方模板中，本项目不涉及浮点运算，不需要额外修改。

---

## 17. 常见坑汇总

### 硬件层面

| 坑 | 表现 | 解法 |
|----|------|------|
| PJ0/PJ1 未解锁 | GPIO 配置无效 | 写 LOCK_KEY 然后写 CR |
| I2C 未等 Busy | 数据写到黑洞 | 每次 `I2CMasterControl` 后 `while(I2CMasterBusy())` |
| 数码管鬼影 | 上一位的影子出现在下一位 | 切位之前先关段选 |
| 蜂鸣器不响 | PWM 配置正确但没声音 | `PWMOutputState(..., true)` 才是开 |
| LED 极性搞反 | PCA9557 是灌电流驱动 | `0=亮, 1=灭` → 写 `~mask` |

### 软件层面

| 坑 | 表现 | 解法 |
|----|------|------|
| `g_tick_ms` 没加 `volatile` | 主循环读到旧值 | 加 `volatile` |
| ISR 里做重活 | UART 丢数据 | ISR 只收字节、主循环处理 |
| `NormalizeCmd` 改坏了 `*SET:MSG` | 消息被转大写 | MSG 先处理再归一化 |
| `*EVT:DISP` 发太快 | 串口堵塞 | 1Hz 全量心跳 + 变化时立即发一次 |
| 编辑时 delay 阻塞 | 秒不走时 | 所有定时基于 `g_tick_ms` 差值 |
| FORMAT RIGHT 时小数点位置错误 | 小数点跟错位 | RIGHT 模式的 DP 赋给 `buf[n+1]` 而非 `buf[n]` |

### C90 注意事项

项目用的 ARM Compiler 5 风格，有些 C99/C11 特性不能用：

- **变量声明必须在 block 开头**，不能在 `for` 语句中声明（`for(int i=0;...` 不行）
- 用 `//` 注释可能导致警告（虽然本项目用了，ARMCC5 基本能接受）
- `inline` 关键字行为不一致，不要用

---

## 18. 附录：I2C 设备寄存器速查

### TCA6424 (0x22) — 24 位 IO 扩展器

| 寄存器 | 地址 | Port | 读写 | 本项目配置 |
|--------|------|------|------|-----------|
| Input0 | 0x00 | P0 | R | 按键状态 |
| Input1 | 0x01 | P1 | R | — |
| Input2 | 0x02 | P2 | R | — |
| Output0 | 0x04 | P0 | W | — |
| Output1 | 0x05 | P1 | W | 段选 (a-g+dp) |
| Output2 | 0x06 | P2 | W | 位选 (one-hot) |
| Config0 | 0x0C | P0 | W | 0xFF (全输入) |
| Config1 | 0x0D | P1 | W | 0x00 (全输出) |
| Config2 | 0x0E | P2 | W | 0x00 (全输出) |

### PCA9557 (0x18) — 8 位 IO 扩展器

| 寄存器 | 地址 | 本项目配置 |
|--------|------|-----------|
| Input | 0x00 | — |
| Output | 0x01 | `~mask`（取反后写入） |
| Polarity | 0x02 | 0x00（不翻转） |
| Config | 0x03 | 0x00（全输出） |

---

## 19. 调试技巧

1. **LED 是最快的手动探针。** 在代码中插入 `LED_Write(0x01)` → 如果亮了，说明执行到了这里。
2. **用串口打印状态。** `UART_Tx("DEBUG: entered X\r\n")` 比 LED 更精确。
3. **HardFault 怎么排查？** 最常见的三个原因：
   - 访问了没启用的外设（忘了 `SysCtlPeripheralEnable` + `SysCtlPeripheralReady`）
   - 栈溢出（把 Stack 加到 0x1000 试试）
   - 对 NULL 指针写数据
4. **二分法定位。** 如果程序停在某个地方，注释掉一半代码看还停不停。

---

祝你顺利拿下 A+。
