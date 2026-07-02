//*****************************************************************************
// main.c - Smart Networked Clock System (S800 Board)
// Based on FinalProject reference HW patterns, adapted for:
//   - 20MHz clock (internal osc + PLL, matches FinalProject)
//   - §3.1-§3.7 board-side requirements
//   - §5 serial protocol with *SET/*GET/*PING/*RST/*EVT
//*****************************************************************************
//
//   ██╗  ██╗██╗   ██╗ █████╗ ███╗   ██╗ ██████╗
//   ██║  ██║██║   ██║██╔══██╗████╗  ██║██╔════╝
//   ███████║██║   ██║███████║██╔██╗ ██║██║  ███╗
//   ██╔══██║██║   ██║██╔══██║██║╚██╗██║██║   ██║
//   ██║  ██║╚██████╔╝██║  ██║██║ ╚████║╚██████╔╝
//   ╚═╝  ╚═╝ ╚═════╝ ╚═╝  ╚═╝╚═╝  ╚═══╝ ╚═════╝
//
//   +--------------------------------------------------+
//   |  X I A N T A O   F I R M W A R E                |
//   |                                                  |
//   |  Huang Xiantao  ·  黄贤涛                       |
//   |  Copyright (c) 2026  All Rights Reserved         |
//   |  Licensed under the MIT License                  |
//   |                                                  |
//   |  "The code is the clock."                        |
//   +--------------------------------------------------+
//
//*****************************************************************************

#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <stdio.h>
#include "hw_memmap.h"
#include "hw_types.h"
#include "hw_ints.h"
#include "hw_nvic.h"
#include "gpio.h"
#include "pin_map.h"
#include "sysctl.h"
#include "systick.h"
#include "interrupt.h"
#include "uart.h"
#include "i2c.h"
#include "pwm.h"

//=============================================================================
// Hardware Defines — S800 Board Peripheral Map
//=============================================================================
// ── I2C Bus 0 devices ──────────────────────────────────────
// Both hung off I2C0 (PB2=SCL, PB3=SDA), run at 400 kHz.
//
// TCA6424 (0x22): 24-bit I/O expander — drives 7-seg display + reads keys
//   Port0 (input):  K1-K8 (8 push buttons, active-low, bit0=K1)
//   Port1 (output): 7-segment cathodes (a-g + dp, active-low via Seg7Font[])
//   Port2 (output): digit common-anode strobes (bit i = digit i, active-high)
//
// PCA9557 (0x18): 8-bit I/O expander — drives LED bar
//   All 8 pins configured as outputs, active-low (0=LED on, 1=LED off)
//   LED0-LED7 assignments: heartbeat / alarm / edit / UART / weather / NTP
// ───────────────────────────────────────────────────────────
#define TCA6424_ADDR        0x22
#define PCA9557_ADDR        0x18

// PCA9557 register map (LEDs, 8-bit I/O expander)
#define PCA9557_INPUT       0x00  // read port state
#define PCA9557_OUTPUT      0x01  // write output latch
#define PCA9557_POLINVERT   0x02  // polarity inversion (0=normal)
#define PCA9557_CONFIG      0x03  // 1=input, 0=output

// TCA6424 register map (keys + 7-seg, 24-bit I/O expander)
// Each port has three registers (input / output / config), offset by 0x04
#define TCA6424_INPUT0      0x00  // Port0 input:  K1-K8 key states
#define TCA6424_INPUT1      0x01  // Port1 input:  (unused, output-only)
#define TCA6424_INPUT2      0x02  // Port2 input:  (unused, output-only)
#define TCA6424_OUTPUT0     0x04  // Port0 output:  (unused, input-only)
#define TCA6424_OUTPUT1     0x05  // Port1 output:  7-seg segment pattern
#define TCA6424_OUTPUT2     0x06  // Port2 output:  digit strobe (one-hot)
#define TCA6424_CONFIG0     0x0C  // Port0 config:  1=input (keys)
#define TCA6424_CONFIG1     0x0D  // Port1 config:  0=output (segments)
#define TCA6424_CONFIG2     0x0E  // Port2 config:  0=output (digits)

// ── Buzzer (PK5, PWM0 Module 3 Generator, Output 7) ───────
// 20 MHz PWM clock ÷ (20e6/523 - 1) = ~523 Hz square wave (C5 note)
// 50% duty cycle. PWM output is gated by PWMOutputState().
#define BUZZER_PWM_BASE     PWM0_BASE
#define BUZZER_PWM_GEN      PWM_GEN_3
#define BUZZER_PWM_OUT      PWM_OUT_7
#define BUZZER_PWM_OUT_BIT  PWM_OUT_7_BIT
#define BUZZER_GPIO_PORT    GPIO_PORTK_BASE
#define BUZZER_GPIO_PIN     GPIO_PIN_5

// ── USER1/USER2 (PJ0, PJ1) ────────────────────────────────
// TM4C1294 Port J: PJ0=NMI, PJ1=locked after reset.
// Must write GPIO_LOCK_KEY to GPIO_O_LOCK, then clear commit bits
// in GPIO_O_CR before pin config takes effect.
// Both use internal pull-up (STD_WPU) → idle=high, press=low.
#define USER1_PORT          GPIO_PORTJ_BASE
#define USER1_PIN           GPIO_PIN_0
#define USER2_PORT          GPIO_PORTJ_BASE
#define USER2_PIN           GPIO_PIN_1

// ── UART0 (PA0=RX, PA1=TX) ────────────────────────────────
// 115200 8N1, no flow control. Interrupt-driven RX (UART_INT_RX + UART_INT_RT).
// TX is blocking (UARTCharPut in main loop).
// Single-line buffer g_rx_buf[128], flagged by g_rx_ready.
#define SERIAL_BUF_MAX      128

// I2C settling delay (busy-wait loop count after bus-direction switch)
#define DELAY_I2C           100

//=============================================================================
// 7-Segment Font Table (matches FinalProject num_seg7 exactly)
// 0-9: digits, 10-35: A-Z, 36: blank, 37-46: 0-9 with DP
//=============================================================================
static const uint8_t Seg7Font[] = {
    0x3F,0x06,0x5B,0x4F,0x66,0x6D,0x7D,0x07,0x7F,0x6F, // 0-9
    0x77,0x7C,0x39,0x5E,0x79,0x71,0x3D,0x76,0x0F,0x0E, // A-J (10-19)
    0x75,0x38,0x37,0x54,0x5C,0x73,0x67,0x31,0x49,0x78, // K-T (20-29)
    0x3E,0x1C,0x7E,0x64,0x6E,0x59,0x00,               // U-Z(30-35), blank(36)
    0x3F|0x80,0x06|0x80,0x5B|0x80,0x4F|0x80,0x66|0x80, // 0.-4. (37-41)
    0x6D|0x80,0x7D|0x80,0x07|0x80,0x7F|0x80,0x6F|0x80  // 5.-9. (42-46)
};

//=============================================================================
// Data Types
//=============================================================================
typedef enum {
    MODE_TIME = 0,
    MODE_DATE,
    MODE_ALARM,
    MODE_YEAR,
    MODE_DATE_SHORT,
    MODE_COUNT
} DisplayMode;

typedef enum {
    STATE_NORMAL = 0,
    STATE_EDIT_DATE,
    STATE_EDIT_TIME,
    STATE_EDIT_ALARM
} SysState;

typedef enum {
    FIELD_HOUR = 0,   // In DATE mode: YEAR
    FIELD_MINUTE,     // In DATE mode: MONTH
    FIELD_SECOND      // In DATE mode: DAY
} EditField;

typedef struct {
    uint16_t year;
    uint8_t  month;
    uint8_t  day;
    uint8_t  hour;
    uint8_t  minute;
    uint8_t  second;
} DateTime;

//=============================================================================
// Global State — every variable used in the system, organized by subsystem
//=============================================================================

// ── System Clock ──────────────────────────────────────────
// Return value of SysCtlClockFreqSet(). 20 MHz — all peripheral clock
// divisors (I2C, UART, SysTick, PWM) are computed from this value.
static uint32_t     g_sysClock;

// ── Time Base ─────────────────────────────────────────────
// 1 ms free-running counter driven by SysTick ISR.  All periodic events
// (1 s time tick, 250 ms blink, 500/250 ms scroll, 50 ms debounce) are
// derived from g_tick_ms delta comparisons — no extra hardware timers.
volatile uint32_t   g_tick_ms = 0;

// ── Date / Time State ─────────────────────────────────────
// g_now:    current wall-clock time.  TimeTick() advances it every second.
//           *SET:DATE, *SET:TIME, and *RST overwrite it.
// g_alarm:  alarm setpoint.  Written by *SET:ALARM.  Compared field-by-field
//           against g_now; a full match sets g_alarm_ringing = true.
// g_edit:   edit scratchpad.  EditEnter() snapshots g_now or g_alarm into it.
//           EditSave() validates then copies it back to g_now / g_alarm.
static DateTime     g_now;
static DateTime     g_alarm;
static DateTime     g_edit;

// g_alarm_enable:  true = alarm armed.  *SET:ALARM auto-sets this.
//                  Only cleared manually (not by ringing timeout).
// g_alarm_ringing: true = alarm is sounding (buzzer on, LED1 flashing).
//                  FUNC key → false + BuzzerOff() + *EVT:ALARM_OFF.
//                  Auto-stops after 10 s via elapsed check in main loop.
// g_alarm_start:   g_tick_ms snapshot taken when ringing began.
//                  Used to compute the 10 s auto-stop timeout.
static bool         g_alarm_enable = true;
static bool         g_alarm_ringing = false;
static uint32_t     g_alarm_start = 0;

// g_triple_ringing: true while triple-match chime is sounding (HH==MM==SS).
//                   Auto-stops after 3 s.  FUNC key also stops it.
// g_triple_start:   g_tick_ms snapshot when triple-match chime began.
static bool         g_triple_ringing = false;
static uint32_t     g_triple_start = 0;

// g_beep_active: true while a *SET:BEEP timed beep is in progress.
//                Distinct from alarm ringing.  g_beep_end controls timeout.
static bool         g_beep_active = false;

// ── Edit State Machine (§3.5) ─────────────────────────────
// g_state:      current system state → determines BuildDisplay() branch
//               and FUNC/SHIFT/ADD/SAVE key behaviour.
// g_disp_mode:  display page in NORMAL state (TIME / DATE / ALARM / YEAR / DATE_SHORT).
//               DISP key cycles through five pages.
// g_edit_field: currently selected field in EDIT state (HOUR / MINUTE / SECOND).
//               SHIFT key rotates it; blink highlights the active field.
// g_edit_idle:  g_tick_ms of the last edit action.
//               If idle > 10 s → auto-exit to NORMAL state.
static SysState     g_state = STATE_NORMAL;
static DisplayMode  g_disp_mode = MODE_TIME;
static EditField    g_edit_field = FIELD_HOUR;
static uint32_t     g_edit_idle = 0;

// ── Display Settings ──────────────────────────────────────
// g_reverse:      true = FORMAT RIGHT (digit-reversed), false = FORMAT LEFT.
//                 Toggled by *SET:FORMAT / FORMAT key.
//                 LoadTime() / LoadDate() honour this when laying out digits.
// g_blank:        true = display blanked.  *SET:DISP OFF → true, ON → false.
//                 BuildDisplay() fills g_disp_buf with blanks when this is set.
// g_scroll_speed: 0 = slow (500 ms/frame), 1 = fast (250 ms/frame).
//                 Toggled by SPEED key.
static bool         g_reverse = false;
static bool         g_blank = false;
static uint8_t      g_force_digit = 0xFF;   // 0xFF=off, 0-9=force all 8 digits
static uint32_t     g_force_timeout = 0;    // auto-return timestamp
static uint8_t      g_scroll_speed = 0;
static bool g_disp_all8 = false;   // key-hold → force all-8 display

// ── Display Buffer ────────────────────────────────────────
// g_disp_buf[8]: 8-digit Seg7Font index buffer (0-46).
//                BuildDisplay() fills it; Show() scans it out via I2C.
// g_blink_on:    edit-mode blink flag, toggled every 250 ms.
//                When true, BuildDisplay() blanks the active edit field
//                to create the blink effect.
// g_disp_dirty:  true = display content changed, BuildDisplay() needed.
//                Set by any event that alters displayed content (time tick,
//                mode switch, edit action).  Cleared by BuildDisplay().
//                Avoids redundant buffer rebuilds.
static uint8_t      g_disp_buf[8];
static bool         g_blink_on = false;
static bool         g_disp_dirty = true;

// ── Scroll Message (§3.3) ─────────────────────────────────
// g_scroll_msg[]:      message text, written by *SET:MSG.
// g_scroll_len:        strlen snapshot of g_scroll_msg.
// g_scroll_pos:        current scroll offset (0 .. len-1).
// g_scroll_next:       g_tick_ms at which the next scroll step occurs.
// g_scroll_active:     true = message is being displayed (static or scrolling).
//                      BuildDisplay() prioritises this over normal clock pages.
//                      ≤8 chars → static; >8 chars → marquee scroll.
// g_scroll_wrap_count: full-cycle counter; auto-exits after ≥1 wrap (FAQ Q7).
// g_scroll_auto_clear: g_tick_ms when message auto-clears:
//                      ≤8 chars → after 2.5 s static; >8 chars → after 1 wrap.
static char     g_scroll_msg[64];
static uint8_t  g_scroll_len = 0;
static uint8_t  g_scroll_pos = 0;
static uint32_t g_scroll_next = 0;
static bool     g_scroll_active = false;
static uint8_t  g_scroll_wrap_count = 0;
static uint32_t g_scroll_auto_clear = 0;

// ── Weather State (§E2) ───────────────────────────────────
// g_weather_msgs[]: weather-code → display label (SUN/CLD/OVC/RAI/SNO/FOG).
// g_weather_type:   current weather 0-5, set by *SET:WEATHER.
// g_weather_temp:    current temperature in °C, set by *SET:WEATHER.
// g_wx_received:     true once any *SET:WEATHER command has been received.
//                    Gates LED4/LED5/LED6 weather indicators.
static const char* g_weather_msgs[] = {"SUN", "CLD", "OVC", "RAI", "SNO", "FOG"};
static uint8_t g_weather_type = 0;
static int8_t  g_weather_temp = 20;
static bool    g_wx_received = false;

// ── *SET:BEEP State ───────────────────────────────────────
// g_beep_end: g_tick_ms when the timed beep should stop.
//             *SET:BEEP <ms> → BuzzerOn() + g_beep_end = g_tick_ms + ms.
//             Main loop: when g_tick_ms reaches g_beep_end → BuzzerOff().
static uint32_t g_beep_end = 0;

// ── *SET:LED Override (takeover mode) ─────────────────────
// g_led_override:     true = LEDs are under direct *SET:LED <XX> control.
//                     When set, the automatic heartbeat/alarm/weather LED
//                     logic is bypassed entirely.
// g_led_override_val: raw LED mask applied during override.
static bool    g_led_override = false;
static uint8_t g_led_override_val = 0;

// ── NTP Sync Indicator ────────────────────────────────────
// g_ntp_synced:     true after receiving *NTP SYNC or a PC time-set command.
//                   Lights LED7 to indicate the clock has been synchronised.
// g_ntp_sync_time:  g_tick_ms of the last NTP sync.
//                   LED7: fast-blinks for the first 3 s, then stays solid.
static bool     g_ntp_synced = false;
static uint32_t g_ntp_sync_time = 0;

// ── GPIO Button Debounce ──────────────────────────────────
// g_last_gpio_time: g_tick_ms of the last GPIO button scan.
//                   USER1/USER2 have no hardware debounce; software only
//                   reads them every 50 ms to reject contact bounce.
static uint32_t g_last_gpio_time = 0;

// ── Day / Night Mode ──────────────────────────────────────
// g_night_mode: true = night mode.  BuildDisplay() shows only HH.MM
//               (first 4 digits), blanks the seconds field.
//               Toggled by *SET:MODE NIGHT / DAY.
static bool     g_night_mode = false;

// ── UART Serial Buffer (§5) ───────────────────────────────
// g_rx_buf[]:  RX ring buffer, filled byte-by-byte by UART ISR.
// g_rx_idx:    write cursor into g_rx_buf (ISR writes, main clears).
//              Must be volatile — shared between ISR and main loop.
// g_rx_ready:  true when a line terminator (\r or \n) is received.
//              ISR sets true → main loop calls ProcessCommand() → clears.
//              Double-processing guard: ISR only sets when currently false.
// g_tx_buf[]:  shared TX scratch buffer for UART_Tx / ProcessCommand /
//              sprintf.  Single-threaded (main loop only), no lock needed.
static char     g_rx_buf[SERIAL_BUF_MAX];
static volatile uint16_t g_rx_idx = 0;
static volatile bool     g_rx_ready = false;
static volatile bool     g_rx_overflow = false;  // set when line exceeds 64 chars
static char     g_tx_buf[SERIAL_BUF_MAX];

// ── UART Activity LED Timers ──────────────────────────────
// g_led_rx_timer: set to ~50 on UART RX; decremented each main-loop
//                 iteration.  LED3 lit while >0 → RX activity flash.
// g_led_tx_timer: set to ~50 on UART TX; same mechanism → TX activity flash.
// g_tx_cooldown:  heartbeat suppression window.  After a command is processed,
//                 set to g_tick_ms + 150.  The 1 Hz *EVT:DISP/LED heartbeat
//                 skips sending while g_tick_ms < g_tx_cooldown, preventing
//                 collision between command responses and periodic events.
static uint8_t  g_led_rx_timer = 0;
static uint8_t  g_led_tx_timer = 0;
static uint32_t g_tx_cooldown = 0;

// Forward declarations
static uint8_t I2C_Write(uint8_t dev, uint8_t reg, uint8_t data);
static uint8_t I2C_Read(uint8_t dev, uint8_t reg);
static void Show(uint8_t* buf);
static void LED_Write(uint8_t mask);
static uint8_t MonthDays(uint16_t year, uint8_t month);
static void LoadTime(uint8_t* buf, DateTime* t);
static void LoadDate(uint8_t* buf, DateTime* t);
static void UART_Tx(const char* s);

//=============================================================================
// Delay (busy-wait) - exact match of FinalProject, empty for-loop at -O1 is preserved
//=============================================================================
static void Delay(uint32_t value) {
    uint32_t ui32Loop;
    for(ui32Loop = 0; ui32Loop < value; ui32Loop++) {}
}

//=============================================================================
// I2C0 Bit-Bang via TM4C DriverLib
//
// TM4C1294 I2C module operates as a single-master bus.  Each transaction is
// built from primitive commands sent to I2CMasterControl():
//   BURST_SEND_START  → send register addr, keep bus (no STOP)
//   BURST_SEND_FINISH → send data byte, issue STOP
//   SINGLE_SEND       → send register addr, issue STOP (for read setup)
//   SINGLE_RECEIVE    → read one byte, issue STOP
//
// Must poll I2CMasterBusy() before every new command — the hardware
// state machine is NOT re-entrant.
//=============================================================================
static uint8_t I2C_Write(uint8_t dev, uint8_t reg, uint8_t data) {
    uint8_t rop;
    // 1. Start: send device addr (write) + register number
    while(I2CMasterBusy(I2C0_BASE)) {}
    I2CMasterSlaveAddrSet(I2C0_BASE, dev, false);            // false = write
    I2CMasterDataPut(I2C0_BASE, reg);
    I2CMasterControl(I2C0_BASE, I2C_MASTER_CMD_BURST_SEND_START);
    while(I2CMasterBusy(I2C0_BASE)) {}
    rop = (uint8_t)I2CMasterErr(I2C0_BASE);                 // clear error flag
    // 2. Finish: send data byte, STOP
    I2CMasterDataPut(I2C0_BASE, data);
    I2CMasterControl(I2C0_BASE, I2C_MASTER_CMD_BURST_SEND_FINISH);
    while(I2CMasterBusy(I2C0_BASE)) {}
    rop = (uint8_t)I2CMasterErr(I2C0_BASE);
    return rop;
}

static uint8_t I2C_Read(uint8_t dev, uint8_t reg) {
    uint8_t value, rop;
    // 1. Write: send device addr (write) + register number, STOP
    while(I2CMasterBusy(I2C0_BASE)) {}
    I2CMasterSlaveAddrSet(I2C0_BASE, dev, false);
    I2CMasterDataPut(I2C0_BASE, reg);
    I2CMasterControl(I2C0_BASE, I2C_MASTER_CMD_SINGLE_SEND);
    while(I2CMasterBusBusy(I2C0_BASE)) {}
    rop = (uint8_t)I2CMasterErr(I2C0_BASE);
    Delay(DELAY_I2C);  // bus-direction turnaround
    // 2. Read: re-address as read, receive one byte, STOP
    I2CMasterSlaveAddrSet(I2C0_BASE, dev, true);             // true = read
    I2CMasterControl(I2C0_BASE, I2C_MASTER_CMD_SINGLE_RECEIVE);
    while(I2CMasterBusBusy(I2C0_BASE)) {}
    value = I2CMasterDataGet(I2C0_BASE);
    Delay(DELAY_I2C);
    return value;
}

//=============================================================================
// Key Scanning
//
// Two independent input paths (per §2.2 architecture):
//   1. K1-K8 → TCA6424 Port0 via I2C0  (ReadKeys)
//   2. USER1(PJ0) & USER2(PJ1) → GPIO  (ReadGpioButtons)
//
// Both are active-low with pull-ups: idle state reads 1, press reads 0.
// Edge detection in main loop: lastX & ~curX captures 1→0 transitions.
//=============================================================================
// Read 8 I2C keys (K1-K8) — returns raw TCA6424 Port0 value.
// bit=0 = key pressed.  0xFF = no key.
static uint8_t ReadKeys(void) {
    return I2C_Read(TCA6424_ADDR, TCA6424_INPUT0);
}

// Read GPIO USER1/USER2 — returns bitmask:
//   bit0=USER1 pressed, bit1=USER2 pressed  (active-low)
static uint8_t ReadGpioButtons(void) {
    uint8_t result = 0;
    // PJx read: pin reads 0 when pressed (pulled-up input)
    if((GPIOPinRead(USER1_PORT, USER1_PIN) & USER1_PIN) == 0) result |= 0x01;
    if((GPIOPinRead(USER2_PORT, USER2_PIN) & USER2_PIN) == 0) result |= 0x02;
    return result;
}

//=============================================================================
// 7-Segment Dynamic Scanning (multiplexing)
//
// The 8-digit display shares a single 8-bit segment bus (TCA6424 Port1).
// Only one digit is lit at a time — we strobe through digits 0-7 on Port2
// (one-hot: bit i high = digit i active).  At ~2 ms/digit, a full refresh
// takes ~16 ms → ~62 Hz, above the flicker-fusion threshold.
//
// DP (decimal point): Seg7Font entries 0-36 have no DP (bit7=0).
// Entries 37-46 are the digit again with bit7=1 → adds DP on same digit.
// LoadTime/LoadDate set DP by adding 37 to the base digit index.
//=============================================================================
static void Show(uint8_t* buf) {
    int i;
    for(i = 0; i < 8; i++) {
        // Strobe digit i on, push segment pattern
        I2C_Write(TCA6424_ADDR, TCA6424_OUTPUT2, (uint8_t)(1 << i));
        I2C_Write(TCA6424_ADDR, TCA6424_OUTPUT1, Seg7Font[buf[i]]);
        // Hold ~2 ms (Delay(10000) ≈ 20k CPU cycles at 20 MHz ÷ ~4 = 2 ms)
        Delay(10000);
        // Blank segments before switching digits to prevent ghosting
        I2C_Write(TCA6424_ADDR, TCA6424_OUTPUT1, 0x00);
    }
}

// Load time into buffer (matches FinalProject Load_time)
static void LoadTime(uint8_t* buf, DateTime* t) {
    if(!g_reverse) {
        buf[0] = t->hour / 10;   buf[1] = t->hour % 10;
        buf[2] = t->minute / 10;  buf[3] = t->minute % 10;
        buf[4] = t->second / 10;  buf[5] = t->second % 10;
        buf[6] = buf[7] = 36;
        buf[1] += 37; // DP
        buf[3] += 37; // DP
    } else {
        buf[7] = t->hour / 10;   buf[6] = t->hour % 10;
        buf[5] = t->minute / 10;  buf[4] = t->minute % 10;
        buf[3] = t->second / 10;  buf[2] = t->second % 10;
        buf[0] = buf[1] = 36;
        buf[3] += 37; // DP
        buf[5] += 37; // DP
    }
}

// Load date into buffer (matches FinalProject Load_date)
static void LoadDate(uint8_t* buf, DateTime* t) {
    if(!g_reverse) {
        buf[0] = (uint8_t)((t->year / 1000) % 10);
        buf[1] = (uint8_t)((t->year / 100) % 10);
        buf[2] = (uint8_t)((t->year / 10) % 10);
        buf[3] = (uint8_t)(t->year % 10);
        buf[4] = t->month / 10;
        buf[5] = t->month % 10;
        buf[6] = t->day / 10;
        buf[7] = t->day % 10;
        buf[3] += 37; // DP after year
        buf[5] += 37; // DP after month
    } else {
        buf[7] = (uint8_t)((t->year / 1000) % 10);
        buf[6] = (uint8_t)((t->year / 100) % 10);
        buf[5] = (uint8_t)((t->year / 10) % 10);
        buf[4] = (uint8_t)(t->year % 10);
        buf[3] = t->month / 10;
        buf[2] = t->month % 10;
        buf[1] = t->day / 10;
        buf[0] = t->day % 10;
        buf[1] += 37; // DP after day (rightmost field in RIGHT mode)
        buf[3] += 37; // DP after month
    }
}

static void LoadDateShort(uint8_t* buf, DateTime* t) {
    // YY.MM.DD on 8-digit display (last two positions blank)
    if(!g_reverse) {
        buf[0] = (uint8_t)((t->year / 10) % 10);   // YY (tens)
        buf[1] = (uint8_t)(t->year % 10);           // YY (ones)
        buf[2] = t->month / 10;                     // MM (tens)
        buf[3] = t->month % 10;                     // MM (ones)
        buf[4] = t->day / 10;                       // DD (tens)
        buf[5] = t->day % 10;                       // DD (ones)
        buf[6] = 36;                                // blank
        buf[7] = 36;                                // blank
        buf[1] += 37; // DP after year
        buf[3] += 37; // DP after month
    } else {
        // RIGHT format: DD.MM.YY at positions 0-5, blanks at 6-7
        buf[0] = t->day % 10;                    // DD ones
        buf[1] = t->day / 10;                    // DD tens
        buf[2] = t->month % 10;                  // MM ones
        buf[3] = t->month / 10;                  // MM tens
        buf[4] = t->year % 10;                   // YY ones
        buf[5] = (uint8_t)((t->year / 10) % 10); // YY tens
        buf[6] = 36;
        buf[7] = 36;
        buf[1] += 37; // DP after DD (between DD.MM)
        buf[3] += 37; // DP after MM (between MM.YY)
    }
}

//=============================================================================
// LED Functions — PCA9557 8-bit I/O expander (active-low)
//
// PCA9557 OUTPUT register: 0 = LED ON, 1 = LED OFF (sink current).
// We bitwise-NOT the mask so callers use positive logic (1=on, 0=off).
//=============================================================================
static void LED_Write(uint8_t mask) {
    I2C_Write(PCA9557_ADDR, PCA9557_OUTPUT, ~mask);
}

//=============================================================================
// Buzzer — PK5 PWM (M0PWM7, Gen 3)
//
// PWM configured in count-down mode at ~523 Hz (musical C5).
// Period = clock / freq - 1 = 20e6 / 523 - 1 ≈ 38241.
// Duty = period / 2 (50% square wave).
// PWM output is pre-enabled; BuzzerOn/BuzzerOff gate via PWMOutputState().
//=============================================================================
static void BuzzerInit(void) {
    uint32_t pwmClk = SysCtlClockGet();
    uint32_t load = (pwmClk / 523) - 1;

    SysCtlPeripheralEnable(SYSCTL_PERIPH_PWM0);
    SysCtlPeripheralEnable(SYSCTL_PERIPH_GPIOK);
    while(!SysCtlPeripheralReady(SYSCTL_PERIPH_PWM0)) {}
    while(!SysCtlPeripheralReady(SYSCTL_PERIPH_GPIOK)) {}

    // Route M0PWM7 to PK5
    GPIOPinTypePWM(BUZZER_GPIO_PORT, BUZZER_GPIO_PIN);
    GPIOPinConfigure(GPIO_PK5_M0PWM7);

    PWMGenConfigure(BUZZER_PWM_BASE, BUZZER_PWM_GEN,
                    PWM_GEN_MODE_DOWN | PWM_GEN_MODE_NO_SYNC);
    PWMGenPeriodSet(BUZZER_PWM_BASE, BUZZER_PWM_GEN, load);
    PWMPulseWidthSet(BUZZER_PWM_BASE, BUZZER_PWM_OUT, load / 2);
    PWMGenEnable(BUZZER_PWM_BASE, BUZZER_PWM_GEN);
    // Start with buzzer off
    PWMOutputState(BUZZER_PWM_BASE, BUZZER_PWM_OUT_BIT, false);
}

static void BuzzerOn(void) {
    PWMOutputState(BUZZER_PWM_BASE, BUZZER_PWM_OUT_BIT, true);
}

static void BuzzerOff(void) {
    PWMOutputState(BUZZER_PWM_BASE, BUZZER_PWM_OUT_BIT, false);
    g_beep_active = false;
}

//=============================================================================
// Date/Time Helpers
//=============================================================================
static uint8_t MonthDays(uint16_t year, uint8_t month) {
    static const uint8_t days[] = {31,28,31,30,31,30,31,31,30,31,30,31};
    if(month < 1 || month > 12) return 30;
    if(month == 2) {
        if((year % 400 == 0) || (year % 4 == 0 && year % 100 != 0))
            return 29;
        return 28;
    }
    return days[month - 1];
}

static void TimeTick(void) {
    g_now.second++;
    if(g_now.second >= 60) { g_now.second = 0; g_now.minute++; }
    if(g_now.minute >= 60) { g_now.minute = 0; g_now.hour++; }
    if(g_now.hour >= 24)   { g_now.hour = 0; g_now.day++; }
    if(g_now.day > MonthDays(g_now.year, g_now.month)) {
        g_now.day = 1; g_now.month++;
    }
    if(g_now.month > 12) { g_now.month = 1; g_now.year++; }
    if(g_now.year > 9999) g_now.year = 0;
    g_disp_dirty = true;
}

//=============================================================================
// Edit State Machine (§3.5)
//=============================================================================
static void EditEnter(SysState new_st) {
    switch(new_st) {
        case STATE_EDIT_DATE:  g_edit = g_now;   break;
        case STATE_EDIT_TIME:  g_edit = g_now;   break;
        case STATE_EDIT_ALARM: g_edit = g_alarm; break;
        default: break;
    }
    g_state = new_st;
    g_edit_field = FIELD_HOUR;
    g_edit_idle = g_tick_ms;
    g_disp_dirty = true;
}

static void EditSave(void) {
    if(g_state == STATE_NORMAL) return;
    bool ok = false;
    switch(g_state) {
        case STATE_EDIT_DATE:
            if(g_edit.year >= 0 && g_edit.year <= 9999 &&
               g_edit.month >= 1 && g_edit.month <= 12 &&
               g_edit.day >= 1 && g_edit.day <= MonthDays(g_edit.year, g_edit.month)) {
                g_now.year = g_edit.year;
                g_now.month = g_edit.month;
                g_now.day = g_edit.day;
                ok = true;
            }
            break;
        case STATE_EDIT_TIME:
            if(g_edit.hour <= 23 && g_edit.minute <= 59 && g_edit.second <= 59) {
                g_now.hour = g_edit.hour;
                g_now.minute = g_edit.minute;
                g_now.second = g_edit.second;
                ok = true;
            }
            break;
        case STATE_EDIT_ALARM:
            if(g_edit.hour <= 23 && g_edit.minute <= 59 && g_edit.second <= 59) {
                g_alarm = g_edit;
                g_alarm_enable = true;
                ok = true;
            }
            break;
        default: break;
    }
    if(ok) {
        g_state = STATE_NORMAL;
        g_edit_idle = 0;
        g_disp_dirty = true;
    }
}

static void EditShift(void) {
    if(g_state == STATE_NORMAL) return;
    g_edit_field++;
    if(g_edit_field > FIELD_SECOND) g_edit_field = FIELD_HOUR;
    g_edit_idle = g_tick_ms;
    g_disp_dirty = true;
}

static void EditAdd(void) {
    if(g_state == STATE_NORMAL) return;
    switch(g_state) {
        case STATE_EDIT_DATE:
            if(g_edit_field == FIELD_HOUR) {        // Year
                g_edit.year++;
                if(g_edit.year > 9999) g_edit.year = 0;
            } else if(g_edit_field == FIELD_MINUTE) { // Month
                g_edit.month++;
                if(g_edit.month > 12) g_edit.month = 1;
                uint8_t md = MonthDays(g_edit.year, g_edit.month);
                if(g_edit.day > md) g_edit.day = md;
            } else { // Day
                g_edit.day++;
                uint8_t md = MonthDays(g_edit.year, g_edit.month);
                if(g_edit.day > md) g_edit.day = 1;
            }
            break;
        case STATE_EDIT_TIME:
        case STATE_EDIT_ALARM:
            if(g_edit_field == FIELD_HOUR) {
                g_edit.hour++;
                if(g_edit.hour >= 24) g_edit.hour = 0;
            } else if(g_edit_field == FIELD_MINUTE) {
                g_edit.minute++;
                if(g_edit.minute >= 60) g_edit.minute = 0;
            } else {
                g_edit.second++;
                if(g_edit.second >= 60) g_edit.second = 0;
            }
            break;
        default: break;
    }
    g_edit_idle = g_tick_ms;
    g_disp_dirty = true;
}

// Handle FUNC key: alarm stop priority, then cycle edit modes
static void KeyFunc(void) {
    if(g_alarm_ringing) {
        g_alarm_ringing = false;
        BuzzerOff();
        UART_Tx("*EVT:ALARM_OFF\r\n");
        return;
    }
    if(g_triple_ringing) {
        g_triple_ringing = false;
        PWMOutputState(BUZZER_PWM_BASE, BUZZER_PWM_OUT_BIT, false);
        UART_Tx("*EVT:ALARM_OFF\r\n");
        return;
    }
    switch(g_state) {
        case STATE_NORMAL:      EditEnter(STATE_EDIT_DATE); break;
        case STATE_EDIT_DATE:   EditEnter(STATE_EDIT_TIME); break;
        case STATE_EDIT_TIME:   EditEnter(STATE_EDIT_ALARM); break;
        case STATE_EDIT_ALARM:  g_state = STATE_NORMAL; g_edit_idle = 0; g_disp_dirty = true; break;
        default: break;
    }
}

//=============================================================================
// Build display buffer for current state
//=============================================================================
static void BuildDisplay(void) {
    int i;
    if(g_blank) {
        for(i = 0; i < 8; i++) g_disp_buf[i] = 36;
        return;
    }

    if(g_force_digit <= 9) {
        for(i = 0; i < 8; i++) g_disp_buf[i] = g_force_digit;
        return;
    }

    if(g_disp_all8) {
        for(i = 0; i < 8; i++) g_disp_buf[i] = 8;  // Seg7Font[8] = 0x7F = 全亮
        return;
    }

    if(g_state != STATE_NORMAL) {
        // Edit mode display
        DateTime* t = &g_edit;
        if(g_state == STATE_EDIT_DATE) LoadDate(g_disp_buf, t);
        else                           LoadTime(g_disp_buf, t);

        // Blink current field (g_blink_on toggled by main loop)
        // Positions depend on g_reverse — LoadTime/LoadDate swap layout:
        //   Normal TIME: H[0,1] M[2,3] S[4,5]   → Reverse: H[7,6] M[5,4] S[3,2]
        //   Normal DATE: Y[0..3] M[4,5] D[6,7]   → Reverse: Y[7..4] M[3,2] D[1,0]
        if(g_blink_on) {
            switch(g_edit_field) {
                case FIELD_HOUR:
                    if(g_state == STATE_EDIT_DATE) {
                        if(!g_reverse) { g_disp_buf[0]=g_disp_buf[1]=g_disp_buf[2]=g_disp_buf[3]=36; }
                        else           { g_disp_buf[7]=g_disp_buf[6]=g_disp_buf[5]=g_disp_buf[4]=36; }
                    } else {
                        if(!g_reverse) { g_disp_buf[0]=g_disp_buf[1]=36; }
                        else           { g_disp_buf[7]=g_disp_buf[6]=36; }
                    }
                    break;
                case FIELD_MINUTE:
                    if(g_state == STATE_EDIT_DATE) {
                        if(!g_reverse) { g_disp_buf[4]=g_disp_buf[5]=36; }
                        else           { g_disp_buf[3]=g_disp_buf[2]=36; }
                    } else {
                        if(!g_reverse) { g_disp_buf[2]=g_disp_buf[3]=36; }
                        else           { g_disp_buf[5]=g_disp_buf[4]=36; }
                    }
                    break;
                case FIELD_SECOND:
                    if(g_state == STATE_EDIT_DATE) {
                        if(!g_reverse) { g_disp_buf[6]=g_disp_buf[7]=36; }
                        else           { g_disp_buf[1]=g_disp_buf[0]=36; }
                    } else {
                        if(!g_reverse) { g_disp_buf[4]=g_disp_buf[5]=36; }
                        else           { g_disp_buf[3]=g_disp_buf[2]=36; }
                    }
                    break;
            }
        }
    } else {
        // Normal display — scroll message takes priority
        if(g_scroll_active && g_scroll_len > 0) {
            uint8_t j, idx;
            char c;
            // ≤8 chars: static display, left-aligned (or right-aligned in RIGHT mode), pad blanks
            if(g_scroll_len <= 8) {
                for(j = 0; j < 8; j++) {
                    if(!g_reverse) {
                        idx = j;
                    } else {
                        idx = 7 - j;
                    }
                    if(idx < g_scroll_len) {
                        c = g_scroll_msg[idx];
                        if(c >= '0' && c <= '9') g_disp_buf[j] = (uint8_t)(c - '0');
                        else if(c >= 'A' && c <= 'Z') g_disp_buf[j] = (uint8_t)(c - 'A' + 10);
                        else if(c >= 'a' && c <= 'z') g_disp_buf[j] = (uint8_t)(c - 'a' + 10);
                        else g_disp_buf[j] = 36;
                    } else {
                        g_disp_buf[j] = 36;  // blank
                    }
                }
            } else if(!g_reverse) {
                for(j = 0; j < 8; j++) {
                    idx = (g_scroll_pos + j) % g_scroll_len;
                    c = g_scroll_msg[idx];
                    if(c >= '0' && c <= '9') g_disp_buf[j] = (uint8_t)(c - '0');
                    else if(c >= 'A' && c <= 'Z') g_disp_buf[j] = (uint8_t)(c - 'A' + 10);
                    else if(c >= 'a' && c <= 'z') g_disp_buf[j] = (uint8_t)(c - 'a' + 10);
                    else g_disp_buf[j] = 36;
                }
            } else {
                for(j = 0; j < 8; j++) {
                    idx = (g_scroll_pos + j) % g_scroll_len;
                    c = g_scroll_msg[idx];
                    if(c >= '0' && c <= '9') g_disp_buf[7-j] = (uint8_t)(c - '0');
                    else if(c >= 'A' && c <= 'Z') g_disp_buf[7-j] = (uint8_t)(c - 'A' + 10);
                    else if(c >= 'a' && c <= 'z') g_disp_buf[7-j] = (uint8_t)(c - 'a' + 10);
                    else g_disp_buf[7-j] = 36;
                }
            }
            return;
        }

        switch(g_disp_mode) {
            case MODE_TIME:  LoadTime(g_disp_buf, &g_now);   break;
            case MODE_ALARM: LoadTime(g_disp_buf, &g_alarm); break;
            case MODE_DATE:       LoadDate(g_disp_buf, &g_now);       break;
            case MODE_DATE_SHORT: LoadDateShort(g_disp_buf, &g_now); break;
            case MODE_YEAR:
                if(!g_reverse) {
                    for(i = 0; i < 4; i++) g_disp_buf[i] = 36;
                    g_disp_buf[4] = (uint8_t)((g_now.year / 1000) % 10);
                    g_disp_buf[5] = (uint8_t)((g_now.year / 100) % 10);
                    g_disp_buf[6] = (uint8_t)((g_now.year / 10) % 10);
                    g_disp_buf[7] = (uint8_t)(g_now.year % 10);
                } else {
                    g_disp_buf[0] = (uint8_t)(g_now.year % 10);
                    g_disp_buf[1] = (uint8_t)((g_now.year / 10) % 10);
                    g_disp_buf[2] = (uint8_t)((g_now.year / 100) % 10);
                    g_disp_buf[3] = (uint8_t)((g_now.year / 1000) % 10);
                    for(i = 4; i < 8; i++) g_disp_buf[i] = 36;
                }
                break;
            default: break;
        }
        // NIGHT mode: blank seconds, show only HH.MM (4 digits)
        // Only in normal TIME mode — DISP cycles to DATE/ALARM/YEAR
        // should show full 8 digits since the user explicitly switched.
        if(g_night_mode && g_state == STATE_NORMAL && g_disp_mode == MODE_TIME) {
            int ni;
            if(!g_reverse) {
                for(ni = 4; ni < 8; ni++) g_disp_buf[ni] = 36;
            } else {
                for(ni = 0; ni < 4; ni++) g_disp_buf[ni] = 36;
            }
        }
    }
}

//=============================================================================
// UART Functions
//=============================================================================
// ── UART TX: blocking character-by-character send ────────
// Used in main loop (not ISR context), safe to block.
// g_led_tx_timer triggers brief LED3 flash for TX activity.
static void UART_Tx(const char* s) {
    g_led_tx_timer = 50;
    while(*s) {
        UARTCharPut(UART0_BASE, *s);
        s++;
    }
}

// ── Command Preprocessing ─────────────────────────────────
// NormalizeCmd(): strip all spaces/TABs, uppercase everything.
// Runs BEFORE abbreviation/command matching, so all downstream
// comparison is case-insensitive and whitespace-agnostic (§5.1 rules 1+2).
static void NormalizeCmd(char* buf) {
    char *r = buf, *w = buf;
    while(*r) {
        if(*r != ' ' && *r != '\t') {
            *w = (char)((*r >= 'a' && *r <= 'z') ? *r - 32 : *r);
            w++;
        }
        r++;
    }
    *w = '\0';
}

// Case-insensitive prefix match
static bool CmdPrefix(const char* cmd, const char* prefix) {
    char c1, c2;
    while(*prefix) {
        c1 = (char)((*cmd >= 'a' && *cmd <= 'z') ? *cmd - 32 : *cmd);
        c2 = (char)((*prefix >= 'a' && *prefix <= 'z') ? *prefix - 32 : *prefix);
        if(c1 != c2) return false;
        cmd++; prefix++;
    }
    return true;
}

// Abbreviation match: template uses uppercase=required, lowercase=optional (§5.1 rule 3)
// Returns number of input chars consumed, or 0 if no match
static int AbbrevMatch(const char* input, const char* template) {
    const char* orig = input;
    char ic, tc;
    while(*template) {
        if(*input == '\0') {
            while(*template) {
                if(*template >= 'A' && *template <= 'Z') return 0;
                template++;
            }
            return (int)(input - orig);
        }
        ic = (char)((*input >= 'a' && *input <= 'z') ? *input - 32 : *input);
        tc = (char)((*template >= 'a' && *template <= 'z') ? *template - 32 : *template);
        if(ic == tc) { input++; template++; }
        else if(*template >= 'a' && *template <= 'z') { template++; }
        else return 0;
    }
    return (int)(input - orig);
}

// Check if full input is a valid abbreviation of template
static bool IsAbbrev(const char* input, const char* template) {
    int n = AbbrevMatch(input, template);
    return (n > 0 && input[n] == '\0');
}

// Parse 2-digit number
static uint8_t Parse2Digit(const char* s) {
    if(s[0] >= '0' && s[0] <= '9' && s[1] >= '0' && s[1] <= '9')
        return (uint8_t)((s[0]-'0')*10 + (s[1]-'0'));
    return 0xFF;
}

// Extract up to maxN integers from string s into nums[]. Returns count.
static int ExtractInts(const char* s, int* nums, int maxN) {
    int count; const char* p;
    count = 0; p = s;
    while(*p && count < maxN) {
        while(*p && !(*p >= '0' && *p <= '9')) p++;
        if(!*p) break;
        nums[count] = 0;
        while(*p >= '0' && *p <= '9') { nums[count] = nums[count] * 10 + (*p - '0'); p++; }
        count++;
    }
    return count;
}

// Check if keyword exists (case-insensitive) in string
static int HasWord(const char* s, const char* w) {
    int wl; const char* p; int i, match; char sc, wc;
    for(wl = 0; w[wl]; wl++) {}
    for(p = s; *p; p++) {
        match = 1;
        for(i = 0; i < wl; i++) {
            sc = p[i]; if(sc >= 'a' && sc <= 'z') sc = (char)(sc - 32);
            wc = w[i]; if(wc >= 'a' && wc <= 'z') wc = (char)(wc - 32);
            if(sc != wc) { match = 0; break; }
        }
        if(match) return 1;
    }
    return 0;
}

    // Check if any word in params is a valid abbreviation of templ
static int HasKeyword(const char* params, const char* templ) {
    const char* s = params;
    while(*s) {
        while(*s == ' ' || *s == '\t') s++;
        if(!*s) break;
        if(*s >= '0' && *s <= '9') { while(*s >= '0' && *s <= '9') s++; continue; }
        const char* start = s;
        while((*s >= 'A' && *s <= 'Z') || (*s >= 'a' && *s <= 'z')) s++;
        int len = (int)(s - start);
        if(len > 0) {
            char word[16];
            int i;
            for(i = 0; i < len && i < 15; i++) word[i] = start[i];
            word[i] = '\0';
            if(IsAbbrev(word, templ)) return 1;
        }
    }
    return 0;
}

// Count alphabetic words in params (for detecting unrecognized keywords)
static int CountAlphaWords(const char* params) {
    int cnt = 0;
    const char* s = params;
    while(*s) {
        while(*s == ' ' || *s == '\t') s++;
        if(!*s) break;
        if(*s >= '0' && *s <= '9') { while(*s >= '0' && *s <= '9') s++; continue; }
        while((*s >= 'A' && *s <= 'Z') || (*s >= 'a' && *s <= 'z')) s++;
        cnt++;
    }
    return cnt;
}

// Send immediate *EVT:DISP after display-affecting commands
static void SendImmediateDisp(void) {
    char evt[40];
    char d8[9];
    int i;
    uint8_t dpMask;
    uint8_t v;
    BuildDisplay();
    dpMask = 0;
    for(i = 0; i < 8; i++) {
        v = g_disp_buf[i];
        if(v >= 37) { dpMask |= (1 << i); v -= 37; }
        if(v <= 9) d8[i] = (char)('0' + v);
        else if(v >= 10 && v < 36) d8[i] = (char)('A' + v - 10);
        else d8[i] = '_';
    }
    d8[8] = '\0';
    sprintf(evt, "*EVT:DISP %s %02X %02d %02d %02d\r\n", d8, dpMask,
            g_now.hour, g_now.minute, g_now.second);
    UART_Tx(evt);
}

// Show weather on USER2 press — displays "<temp>C <cond>" for 5 seconds (§18, req1.txt)
// No weather data → "--C --"
static void ShowWeather(void) {
    int8_t t; const char* w; int pos;
    t = g_weather_temp;
    w = g_weather_msgs[g_weather_type];
    if(!g_wx_received) {
        g_scroll_len = 6;
        g_scroll_msg[0] = '-'; g_scroll_msg[1] = '-';
        g_scroll_msg[2] = 'C'; g_scroll_msg[3] = ' ';
        g_scroll_msg[4] = '-'; g_scroll_msg[5] = '-';
        g_scroll_msg[6] = '\0';
    } else {
        pos = 0;
        if(t < 0) { t = (int8_t)(-t); }
        if(t >= 10) { g_scroll_msg[pos] = (char)('0' + (t / 10)); pos++; }
        g_scroll_msg[pos] = (char)('0' + (t % 10)); pos++;
        g_scroll_msg[pos] = 'C'; pos++;
        g_scroll_msg[pos] = ' '; pos++;
        if(w[0]) { g_scroll_msg[pos] = w[0]; pos++; }
        if(w[1]) { g_scroll_msg[pos] = w[1]; pos++; }
        if(w[2]) { g_scroll_msg[pos] = w[2]; pos++; }
        g_scroll_msg[pos] = '\0';
        g_scroll_len = (uint8_t)pos;
    }
    g_scroll_pos = g_reverse ? (uint8_t)(g_scroll_len - 1) : 0;
    g_scroll_wrap_count = 0;
    g_scroll_active = true;
    g_scroll_next = g_tick_ms;
    // Auto-return after 5 seconds (FAQ Q7 / req1.txt §18)
    g_scroll_auto_clear = g_tick_ms + 5000;
    g_disp_dirty = true;
}

static void ProcessCommand(char* cmd) {
    // Single-char A/a→all-1, B/b→all-2, C/c→all-3, D/d→all-4
    {
        char c = cmd[0];
        if(c >= 'a' && c <= 'z') c = (char)(c - 32);
        if((c == 'A' || c == 'B' || c == 'C' || c == 'D') &&
           (cmd[1] == '\r' || cmd[1] == '\n' || cmd[1] == '\0')) {
            g_force_digit = (uint8_t)(c - 'A' + 1);
            g_force_timeout = g_tick_ms + 3000;
            g_blank = false;
            g_disp_dirty = true;
            UART_Tx("OK\r\n");
            return;
        }
    }

    // *SET:MSG — handle before NormalizeCmd to preserve message text
    // Abbrev: *SET:MS, *SET:MSG
    {
        int abn = AbbrevMatch(cmd, "*SET:MSg");
        if(abn > 0 && (cmd[abn] == ' ' || cmd[abn] == '\t')) {
            char* msg;
            uint8_t len, j;
            char d8[9];
            char cc;

            msg = cmd + abn;
            while(*msg == ' ' || *msg == '\t') msg++;
            len = 0;
            while(*msg && *msg != '\r' && *msg != '\n' && len < 63) {
                g_scroll_msg[len] = *msg;  // Preserve original case (FAQ Q11)
                len++;
                msg++;
            }
            g_scroll_msg[len] = '\0';
            g_scroll_len = len;
            g_scroll_pos = g_reverse ? (uint8_t)(len - 1) : 0;
            g_scroll_wrap_count = 0;
            g_scroll_active = (len > 0);
            g_scroll_next = g_tick_ms;
            // ≤8 char messages: static display 2.5s then auto-return (FAQ Q7)
            if(len <= 8) g_scroll_auto_clear = g_tick_ms + 2500;
            else g_scroll_auto_clear = 0;
            g_disp_dirty = true;
            UART_Tx("OK\r\n");
            // Build *EVT:DISP for scroll message
            if(!g_reverse) {
                for(j = 0; j < 8; j++) {
                    if(j < len) {
                        cc = g_scroll_msg[j];
                        if(cc >= 'a' && cc <= 'z') cc = (char)(cc - 32);
                        d8[j] = (cc == ' ') ? '_' : cc;
                    } else d8[j] = '_';
                }
            } else {
                for(j = 0; j < 8; j++) {
                    if(j < len) {
                        cc = g_scroll_msg[j];
                        if(cc >= 'a' && cc <= 'z') cc = (char)(cc - 32);
                        d8[7-j] = (cc == ' ') ? '_' : cc;
                    } else d8[7-j] = '_';
                }
            }
            d8[8] = '\0';
            sprintf(g_tx_buf, "*EVT:DISP %s 00 %02d %02d %02d\r\n", d8,
                    g_now.hour, g_now.minute, g_now.second);
            UART_Tx(g_tx_buf);
            return;
        }
    }

    // --- Parse *SET:DATE, *SET:TIME, *SET:ALARM before normalization ---
    // These use keyword=value pairs separated by spaces; NormalizeCmd would
    // concatenate keywords and values, breaking strstr+Parse2Digit.
    {
        int pfxLen; int pi, ok; int hasYr, hasMo, hasDa; int hasHr, hasMi, hasSe;
        int nums[4]; int n; int vi;
        const char* params;
        char evtBuf[48];

        // *SET:DATE
        pfxLen = 0; while("*SET:DATE"[pfxLen]) pfxLen++;
        ok = 1;
        for(pi = 0; pi < pfxLen; pi++) {
            char cc = cmd[pi];
            if(cc >= 'a' && cc <= 'z') cc = (char)(cc - 32);
            if(cc != "*SET:DATE"[pi]) { ok = 0; break; }
        }
        if(ok && (cmd[pi] == ' ' || cmd[pi] == '\t')) {
            params = cmd + pi;
            hasYr = HasKeyword(params, "YEAR");
            hasMo = HasKeyword(params, "MONTH");
            hasDa = HasKeyword(params, "DATE");
            n = ExtractInts(params, nums, 3);
            // Reject unrecognized parameter keywords
            if((hasYr + hasMo + hasDa) < CountAlphaWords(params)) {
                UART_Tx("ERROR UNKNOWN PARAM\r\n"); return;
            }
            if(hasYr || hasMo || hasDa) {
                vi = 0;
                if(hasYr) {
                    if(vi < n && nums[vi] >= 0 && nums[vi] <= 9999) { g_now.year = (uint16_t)nums[vi]; vi++; }
                    else { UART_Tx("ERROR RANGE\r\n"); return; }
                }
                if(hasMo) {
                    if(vi < n && nums[vi] >= 1 && nums[vi] <= 12) { g_now.month = (uint8_t)nums[vi]; vi++; }
                    else { UART_Tx("ERROR RANGE\r\n"); return; }
                }
                if(hasDa) {
                    if(vi < n && nums[vi] >= 1 && nums[vi] <= 31) { g_now.day = (uint8_t)nums[vi]; vi++; }
                    else { UART_Tx("ERROR RANGE\r\n"); return; }
                }
            } else if(n >= 3) {
                if(nums[0] >= 0 && nums[0] <= 9999) g_now.year = (uint16_t)nums[0];
                if(nums[1] >= 1 && nums[1] <= 12) g_now.month = (uint8_t)nums[1];
                if(nums[2] >= 1 && nums[2] <= 31) g_now.day = (uint8_t)nums[2];
            }
            g_scroll_active = false; g_scroll_auto_clear = 0; g_scroll_wrap_count = 0;
            g_disp_dirty = true;
            SendImmediateDisp();
            UART_Tx("OK\r\n");
            sprintf(evtBuf, "*EVT:EDIT DATE %04d.%02d.%02d\r\n",
                    g_now.year, g_now.month, g_now.day);
            UART_Tx(evtBuf);
            g_led_rx_timer = 200;  // Extended LED flash for sync indication
            g_ntp_synced = true;
            g_ntp_sync_time = g_tick_ms;
            return;
        }

        // *SET:TIME
        pfxLen = 0; while("*SET:TIME"[pfxLen]) pfxLen++;
        ok = 1;
        for(pi = 0; pi < pfxLen; pi++) {
            char cc = cmd[pi];
            if(cc >= 'a' && cc <= 'z') cc = (char)(cc - 32);
            if(cc != "*SET:TIME"[pi]) { ok = 0; break; }
        }
        if(ok && (cmd[pi] == ' ' || cmd[pi] == '\t')) {
            params = cmd + pi;
            hasHr = HasKeyword(params, "HOUR");
            hasMi = HasKeyword(params, "MINute");
            hasSe = HasKeyword(params, "SEC");
            n = ExtractInts(params, nums, 3);
            // Reject unrecognized parameter keywords
            if((hasHr + hasMi + hasSe) < CountAlphaWords(params)) {
                UART_Tx("ERROR UNKNOWN PARAM\r\n"); return;
            }
            if(hasHr || hasMi || hasSe) {
                vi = 0;
                if(hasHr) {
                    if(vi < n && nums[vi] <= 23) { g_now.hour = (uint8_t)nums[vi]; vi++; }
                    else { UART_Tx("ERROR RANGE\r\n"); return; }
                }
                if(hasMi) {
                    if(vi < n && nums[vi] <= 59) { g_now.minute = (uint8_t)nums[vi]; vi++; }
                    else { UART_Tx("ERROR RANGE\r\n"); return; }
                }
                if(hasSe) {
                    if(vi < n && nums[vi] <= 59) { g_now.second = (uint8_t)nums[vi]; vi++; }
                    else { UART_Tx("ERROR RANGE\r\n"); return; }
                }
            } else if(n >= 3) {
                if(nums[0] <= 23) g_now.hour = (uint8_t)nums[0];
                if(nums[1] <= 59) g_now.minute = (uint8_t)nums[1];
                if(nums[2] <= 59) g_now.second = (uint8_t)nums[2];
            }
            g_scroll_active = false; g_scroll_auto_clear = 0; g_scroll_wrap_count = 0;
            g_disp_dirty = true;
            SendImmediateDisp();
            UART_Tx("OK\r\n");
            sprintf(evtBuf, "*EVT:EDIT TIME %02d.%02d.%02d\r\n",
                    g_now.hour, g_now.minute, g_now.second);
            UART_Tx(evtBuf);
            g_led_rx_timer = 200;  // Extended LED flash for sync indication
            g_ntp_synced = true;
            g_ntp_sync_time = g_tick_ms;
            return;
        }

        // *SET:ALARM
        pfxLen = 0; while("*SET:ALARM"[pfxLen]) pfxLen++;
        ok = 1;
        for(pi = 0; pi < pfxLen; pi++) {
            char cc = cmd[pi];
            if(cc >= 'a' && cc <= 'z') cc = (char)(cc - 32);
            if(cc != "*SET:ALARM"[pi]) { ok = 0; break; }
        }
        if(ok && (cmd[pi] == ' ' || cmd[pi] == '\t')) {
            params = cmd + pi;
            // *SET:ALARM OFF
            if(HasWord(params, "OFF")) {
                g_alarm_enable = false;
                g_alarm_ringing = false;
                BuzzerOff();
                UART_Tx("OK\r\n");
                UART_Tx("*EVT:ALARM_OFF\r\n");
                return;
            }
            hasHr = HasKeyword(params, "HOUR");
            hasMi = HasKeyword(params, "MINute");
            hasSe = HasKeyword(params, "SEC");
            n = ExtractInts(params, nums, 3);
            // Reject unrecognized parameter keywords
            if((hasHr + hasMi + hasSe) < CountAlphaWords(params)) {
                UART_Tx("ERROR UNKNOWN PARAM\r\n"); return;
            }
            if(hasHr || hasMi || hasSe) {
                vi = 0;
                if(hasHr) {
                    if(vi < n && nums[vi] <= 23) { g_alarm.hour = (uint8_t)nums[vi]; vi++; }
                    else { UART_Tx("ERROR RANGE\r\n"); return; }
                }
                if(hasMi) {
                    if(vi < n && nums[vi] <= 59) { g_alarm.minute = (uint8_t)nums[vi]; vi++; }
                    else { UART_Tx("ERROR RANGE\r\n"); return; }
                }
                if(hasSe) {
                    if(vi < n && nums[vi] <= 59) { g_alarm.second = (uint8_t)nums[vi]; vi++; }
                    else { UART_Tx("ERROR RANGE\r\n"); return; }
                }
            } else if(n >= 3) {
                if(nums[0] <= 23) g_alarm.hour = (uint8_t)nums[0];
                if(nums[1] <= 59) g_alarm.minute = (uint8_t)nums[1];
                if(nums[2] <= 59) g_alarm.second = (uint8_t)nums[2];
            }
            g_alarm_enable = true;
            g_disp_dirty = true;
            SendImmediateDisp();
            UART_Tx("OK\r\n");
            sprintf(evtBuf, "*EVT:EDIT ALARM %02d.%02d.%02d\r\n",
                    g_alarm.hour, g_alarm.minute, g_alarm.second);
            UART_Tx(evtBuf);
            return;
        }

        // *SET:WEA — handle before NormalizeCmd to preserve spaces
        // Format: *SET:WEA <T> <COND>  (COND=SUN/CLD/OVC/RAI/SNO/FOG)
        // Abbrev: *SET:WEA, *SET:WEAT, *SET:WEATH, *SET:WEATHER (WEA required)
        {
            int abn = AbbrevMatch(cmd, "*SET:WEAther");
            if(abn > 0 && (cmd[abn] == ' ' || cmd[abn] == '\t')) {
                char* wx = cmd + abn;
                while(*wx == ' ' || *wx == '\t') wx++;
                if(HasWord(wx, "SUN"))      g_weather_type = 0;
                else if(HasWord(wx, "CLD")) g_weather_type = 1;
                else if(HasWord(wx, "OVC")) g_weather_type = 2;
                else if(HasWord(wx, "RAI")) g_weather_type = 3;
                else if(HasWord(wx, "SNO")) g_weather_type = 4;
                else if(HasWord(wx, "FOG")) g_weather_type = 5;
                {
                    int nums[2];
                    int n = ExtractInts(wx, nums, 2);
                    if(n >= 1) g_weather_temp = (int8_t)nums[0];
                }
                g_wx_received = true;
                g_led_rx_timer = 300;  // Extended LED flash for weather sync
                UART_Tx("OK\r\n");
                return;
            }
        }

        // *SET:BEEP <ms> — handle before NormalizeCmd to preserve space
        // Format: *SET:BEEP <10-5000>
        {
            int abn = AbbrevMatch(cmd, "*SET:BEEp");
            if(abn > 0 && (cmd[abn] == ' ' || cmd[abn] == '\t')) {
                int nums[1];
                char* bp = cmd + abn;
                int n = ExtractInts(bp, nums, 1);
                if(n >= 1 && nums[0] >= 10 && nums[0] <= 5000) {
                    g_beep_end = g_tick_ms + (uint32_t)nums[0];
                    BuzzerOn();
                    UART_Tx("OK\r\n");
                } else {
                    UART_Tx("ERROR RANGE\r\n");
                }
                return;
            }
        }
    }

    // *NTP SYNC — PC notification after time set (check before NormalizeCmd)
    if(strncmp(cmd, "*NTP SYNC", 9) == 0 || strncmp(cmd, "*NTP", 4) == 0) {
        g_ntp_synced = true;
        g_ntp_sync_time = g_tick_ms;
        UART_Tx("OK\r\n"); return;
    }

    NormalizeCmd(cmd);

    // *PING (abbrev: *P, *PI, *PIN, *PING)
    if(IsAbbrev(cmd, "*Ping")) {
        sprintf(g_tx_buf, "*PONG %u\r\n", (uint16_t)(g_tick_ms / 1000));
        UART_Tx(g_tx_buf);
        SendImmediateDisp();  // Push current display for immediate PC sync
        return;
    }

    // *RST (abbrev: *R, *RS, *RST)
    if(IsAbbrev(cmd, "*Rst")) {
        g_now.hour = 12; g_now.minute = 0; g_now.second = 0;
        g_now.year = 2026; g_now.month = 6; g_now.day = 1;
        g_alarm.hour = 0; g_alarm.minute = 0; g_alarm.second = 15;
        g_alarm_enable = true;
        g_reverse = false;
        g_blank = false;
        g_disp_mode = MODE_TIME;
        g_state = STATE_NORMAL;
        g_scroll_active = false;
        g_scroll_len = 0;
        g_scroll_wrap_count = 0;
        g_scroll_auto_clear = 0;
        g_night_mode = false;
        g_led_override = false;
        g_led_override_val = 0;
        g_beep_end = 0;
        BuzzerOff();
        g_ntp_synced = false;
        g_disp_dirty = true;
        SendImmediateDisp();
        UART_Tx("OK\r\n");
        g_tx_cooldown = g_tick_ms + 150;
        return;
    }

    // *SET:...
    if(strncmp(cmd, "*SET:", 5) == 0) {
        char* param = cmd + 5;

        // *SET:DISPLAY (abbrev: DIS, DISP, DISPLAY)
        {
            int an = AbbrevMatch(param, "DISplay");
            if(an > 0) {
                char* rest = param + an;
                if(strstr(rest, "OFF")) { g_blank = true;  g_disp_dirty = true; SendImmediateDisp(); UART_Tx("OK\r\n"); return; }
                if(strstr(rest, "ON"))  { g_blank = false; g_disp_dirty = true; SendImmediateDisp(); UART_Tx("OK\r\n"); return; }
                UART_Tx("ERROR BAD VALUE\r\n"); return;
            }
        }

        // *SET:FORMAT (abbrev: FOR, FORM, FORMAT)
        {
            int an = AbbrevMatch(param, "FORmat");
            if(an > 0) {
                char* rest = param + an;
                if(strstr(rest, "RIGHT")) { g_reverse = true;  g_disp_dirty = true; SendImmediateDisp(); UART_Tx("OK\r\n"); return; }
                if(strstr(rest, "LEFT"))  { g_reverse = false; g_disp_dirty = true; SendImmediateDisp(); UART_Tx("OK\r\n"); return; }
                UART_Tx("ERROR BAD VALUE\r\n"); return;
            }
        }

        // *SET:MODE (abbrev: MOD, MODE)
        {
            int an = AbbrevMatch(param, "MODe");
            if(an > 0) {
                char* rest = param + an;
                if(strstr(rest, "NIGHT")) {
                    g_night_mode = true;
                    SendImmediateDisp();
                    UART_Tx("OK\r\n");
                    UART_Tx("*EVT:MODE NIGHT\r\n");
                    return;
                }
                if(strstr(rest, "DAY")) {
                    g_night_mode = false;
                    SendImmediateDisp();
                    UART_Tx("OK\r\n");
                    UART_Tx("*EVT:MODE DAY\r\n");
                    return;
                }
                UART_Tx("ERROR BAD VALUE\r\n"); return;
            }
        }

        // *SET:KEY (all uppercase, no abbreviation)
        {
            int kn = AbbrevMatch(param, "KEY");
            if(kn > 0) {
                char* keyname = param + kn;
                if(strcmp(keyname, "FUNC") == 0)       { KeyFunc(); UART_Tx("*EVT:KEY FUNC\r\n"); SendImmediateDisp(); }
                else if(strcmp(keyname, "SHIFT") == 0) { EditShift(); UART_Tx("*EVT:KEY SHIFT\r\n"); SendImmediateDisp(); }
                else if(strcmp(keyname, "ADD") == 0)   { EditAdd(); UART_Tx("*EVT:KEY ADD\r\n"); SendImmediateDisp(); }
                else if(strcmp(keyname, "SAVE") == 0)  { EditSave(); UART_Tx("*EVT:KEY SAVE\r\n"); SendImmediateDisp(); }
                else if(strcmp(keyname, "DISP") == 0) {
                    if(g_state == STATE_NORMAL) {
                        if(g_scroll_active) {
                            g_scroll_active = false;
                            g_scroll_auto_clear = 0;
                            g_scroll_wrap_count = 0;
                        } else { g_disp_mode = (g_disp_mode + 1) % MODE_COUNT; }
                        g_disp_dirty = true;
                    }
                    SendImmediateDisp();
                }
                else if(strcmp(keyname, "SPEED") == 0)  { g_scroll_speed = !g_scroll_speed; }
                else if(strcmp(keyname, "FORMAT") == 0) { g_reverse = !g_reverse; g_disp_dirty = true; SendImmediateDisp(); }
                else if(strcmp(keyname, "EXT") == 0)    {}
                else if(strcmp(keyname, "USER1") == 0)  {
                    BuzzerOn();
                    g_beep_end = g_tick_ms + 30;  // click feedback, no EVT:KEY to avoid loop
                }
                else if(strcmp(keyname, "USER2") == 0)  { ShowWeather(); SendImmediateDisp(); }
                else { UART_Tx("ERROR BAD KEY\r\n"); return; }
                UART_Tx("OK\r\n"); return;
            }
        }

        // *SET:LED <hex> — direct LED takeover (§14, req1.txt)
        {
            int ln = AbbrevMatch(param, "LED");
            if(ln > 0) {
                char* hex = param + ln;
                uint8_t val = 0;
                int hi, lo;
                hi = hex[0]; lo = hex[1];
                if(hi >= '0' && hi <= '9') val |= (uint8_t)((hi - '0') << 4);
                else if(hi >= 'A' && hi <= 'F') val |= (uint8_t)((hi - 'A' + 10) << 4);
                if(lo >= '0' && lo <= '9') val |= (uint8_t)(lo - '0');
                else if(lo >= 'A' && lo <= 'F') val |= (uint8_t)(lo - 'A' + 10);
                if(val == 0x00) {
                    g_led_override = false;
                    g_led_override_val = 0;
                } else {
                    g_led_override = true;
                    g_led_override_val = val;
                }
                UART_Tx("OK\r\n"); return;
            }
        }

        UART_Tx("ERROR UNKNOWN SET\r\n"); return;
    }

    // *GET:... (with abbreviation support)
    if(strncmp(cmd, "*GET:", 5) == 0) {
        char* param = cmd + 5;

        // *GET:TIME (abbrev: TIM, TIME)
        if(AbbrevMatch(param, "TIMe") > 0) {
            if(!g_reverse)
                sprintf(g_tx_buf, "OK %02d.%02d.%02d\r\n", g_now.hour, g_now.minute, g_now.second);
            else
                sprintf(g_tx_buf, "OK %d%d.%d%d.%d%d\r\n",
                    g_now.second%10, g_now.second/10,
                    g_now.minute%10, g_now.minute/10,
                    g_now.hour%10, g_now.hour/10);
            UART_Tx(g_tx_buf); return;
        }

        // *GET:DATE (abbrev: DAT, DATE)
        if(AbbrevMatch(param, "DATe") > 0) {
            if(!g_reverse)
                sprintf(g_tx_buf, "OK %04d.%02d.%02d\r\n", g_now.year, g_now.month, g_now.day);
            else
                sprintf(g_tx_buf, "OK %d%d.%d%d.%d%d%d%d\r\n",
                    g_now.day%10, g_now.day/10,
                    g_now.month%10, g_now.month/10,
                    g_now.year%10, (g_now.year/10)%10, (g_now.year/100)%10, (g_now.year/1000)%10);
            UART_Tx(g_tx_buf); return;
        }

        // *GET:ALARM (all uppercase, no abbreviation)
        if(AbbrevMatch(param, "ALARM") > 0) {
            if(!g_reverse)
                sprintf(g_tx_buf, "OK %02d.%02d.%02d\r\n", g_alarm.hour, g_alarm.minute, g_alarm.second);
            else
                sprintf(g_tx_buf, "OK %d%d.%d%d.%d%d\r\n",
                    g_alarm.second%10, g_alarm.second/10,
                    g_alarm.minute%10, g_alarm.minute/10,
                    g_alarm.hour%10, g_alarm.hour/10);
            UART_Tx(g_tx_buf); return;
        }

        // *GET:DISPLAY (abbrev: DIS, DISP, DISPLAY)
        if(AbbrevMatch(param, "DISplay") > 0) {
            UART_Tx(g_blank ? "OFF\r\n" : "ON\r\n"); return;
        }

        // *GET:FORMAT (abbrev: FOR, FORM, FORMAT)
        if(AbbrevMatch(param, "FORmat") > 0) {
            UART_Tx(g_reverse ? "RIGHT\r\n" : "LEFT\r\n"); return;
        }

        UART_Tx("ERROR UNKNOWN GET\r\n"); return;
    }

    UART_Tx("ERROR UNKNOWN\r\n");
}

//=============================================================================
// Hardware Initialization
//
// Init order in main(): Clock → SysTick → GPIO → I2C → UART → Buzzer
// Peripherals must be enabled (SysCtlPeripheralEnable) and confirmed ready
// (SysCtlPeripheralReady) before any register access — TM4C hard-faults
// on access to a disabled peripheral.
//=============================================================================

// ── System Clock: internal 16 MHz osc → PLL → 20 MHz ─────
// SYSCTL_OSC_INT: use internal precision oscillator (no external crystal)
// SYSCTL_USE_PLL: route through PLL (VCO at 480 MHz, ÷24 = 20 MHz)
// SYSCTL_XTAL_16MHZ: required even for internal osc (sets PLL reference divisor)
static void ClockInit(void) {
    g_sysClock = SysCtlClockFreqSet((SYSCTL_XTAL_16MHZ |
                                      SYSCTL_OSC_INT |
                                      SYSCTL_USE_PLL |
                                      SYSCTL_CFG_VCO_480), 20000000);
}

// ── GPIO: PJ0/PJ1 (USER1/USER2), PF0 (spare) ─────────────
// TM4C1294 locks PJ0 (NMI) and PJ1 after reset for safety.
// To reconfigure as GPIO input:
//   1. Write GPIO_LOCK_KEY (0x4C4F434B) to GPIO_O_LOCK (base+0x520)
//   2. Write 0x03 to GPIO_O_CR (base+0x524) to uncommit PJ0+PJ1
//   3. Now GPIOPinTypeGPIOInput / GPIOPadConfigSet will take effect
// Pull-up (STD_WPU): idle=high, button press pulls to GND → reads 0.
static void GPIOInit(void) {
    SysCtlPeripheralEnable(SYSCTL_PERIPH_GPIOJ);
    while(!SysCtlPeripheralReady(SYSCTL_PERIPH_GPIOJ)) {}
    // Unlock PJ0/PJ1 commit protection
    HWREG(GPIO_PORTJ_BASE + 0x520) = 0x4C4F434B;  // GPIO_O_LOCK
    HWREG(GPIO_PORTJ_BASE + 0x524) = 0x03;          // GPIO_O_CR: uncommit bit0+bit1
    // Configure as inputs with internal pull-up
    GPIOPinTypeGPIOInput(USER1_PORT, USER1_PIN | USER2_PIN);
    GPIOPadConfigSet(USER1_PORT, USER1_PIN, GPIO_STRENGTH_2MA, GPIO_PIN_TYPE_STD_WPU);
    GPIOPadConfigSet(USER2_PORT, USER2_PIN, GPIO_STRENGTH_2MA, GPIO_PIN_TYPE_STD_WPU);

    // PF0: spare output (available for debug toggle)
    SysCtlPeripheralEnable(SYSCTL_PERIPH_GPIOF);
    while(!SysCtlPeripheralReady(SYSCTL_PERIPH_GPIOF)) {}
    GPIOPinTypeGPIOOutput(GPIO_PORTF_BASE, GPIO_PIN_0);
}

// ── I2C0: PB2=SCL, PB3=SDA, 400 kHz ──────────────────────
// Bus topology: single master (TM4C) → TCA6424 (0x22) + PCA9557 (0x18)
// TCA6424 Config:
//   Port0: 8× input  (K1-K8 push buttons)
//   Port1: 8× output (7-seg segment cathodes a-g+dp)
//   Port2: 8× output (digit common-anode strobes, one-hot)
// PCA9557 Config:
//   All 8 pins output, initially all off (0xFF = active-low off)
static void I2CInit(void) {
    SysCtlPeripheralEnable(SYSCTL_PERIPH_I2C0);
    SysCtlPeripheralEnable(SYSCTL_PERIPH_GPIOB);
    while(!SysCtlPeripheralReady(SYSCTL_PERIPH_I2C0)) {}
    while(!SysCtlPeripheralReady(SYSCTL_PERIPH_GPIOB)) {}

    // Pin mux: PB2 → I2C0SCL, PB3 → I2C0SDA
    GPIOPinConfigure(GPIO_PB2_I2C0SCL);
    GPIOPinConfigure(GPIO_PB3_I2C0SDA);
    GPIOPinTypeI2CSCL(GPIO_PORTB_BASE, GPIO_PIN_2);
    GPIOPinTypeI2C(GPIO_PORTB_BASE, GPIO_PIN_3);

    I2CMasterInitExpClk(I2C0_BASE, g_sysClock, true);  // true = 400 kHz (fast mode)
    I2CMasterEnable(I2C0_BASE);

    // Configure TCA6424 — 24-bit I/O expander for keys + 7-seg
    I2C_Write(TCA6424_ADDR, TCA6424_CONFIG0, 0xFF); // Port0: all inputs (keys)
    I2C_Write(TCA6424_ADDR, TCA6424_CONFIG1, 0x00); // Port1: all outputs (segments)
    I2C_Write(TCA6424_ADDR, TCA6424_CONFIG2, 0x00); // Port2: all outputs (digits)

    // Configure PCA9557 — 8-bit I/O expander for LED bar
    I2C_Write(PCA9557_ADDR, PCA9557_CONFIG, 0x00);    // All outputs
    I2C_Write(PCA9557_ADDR, PCA9557_OUTPUT, 0xFF);    // All LEDs off
}

// ── UART0: PA0=RX, PA1=TX, 115200 8N1 ────────────────────
// Interrupt-driven RX: UART0IntHandler fires on RX (byte received) or
// RT (receive timeout — 32-bit periods of idle after last byte).
// TX is synchronous (UARTCharPut blocks if FIFO full), safe to call
// from main loop since baud rate >> command rate.
static void UARTInit(void) {
    SysCtlPeripheralEnable(SYSCTL_PERIPH_UART0);
    SysCtlPeripheralEnable(SYSCTL_PERIPH_GPIOA);
    while(!SysCtlPeripheralReady(SYSCTL_PERIPH_UART0)) {}
    while(!SysCtlPeripheralReady(SYSCTL_PERIPH_GPIOA)) {}

    // Pin mux: PA0 → U0RX, PA1 → U0TX
    GPIOPinConfigure(GPIO_PA0_U0RX);
    GPIOPinConfigure(GPIO_PA1_U0TX);
    GPIOPinTypeUART(GPIO_PORTA_BASE, GPIO_PIN_0 | GPIO_PIN_1);

    UARTConfigSetExpClk(UART0_BASE, g_sysClock, 115200,
                        UART_CONFIG_WLEN_8 | UART_CONFIG_STOP_ONE |
                        UART_CONFIG_PAR_NONE);
}

// ── SysTick: Cortex-M4 24-bit down-counter, 1 ms period ──
// SysTickIntHandler increments g_tick_ms.  Main loop derives:
//   1000 ms → 1-second tick (TimeTick)
//   250 ms  → edit blink toggle
//   50 ms   → GPIO debounce
//   500/250 ms → scroll advance (slow/fast)
static void SysTickInit(void) {
    SysTickPeriodSet(g_sysClock / 1000);  // 20000 cycles = 1 ms at 20 MHz
    SysTickIntEnable();
    SysTickEnable();
}

//=============================================================================
// Boot Animation (§3.1)
//
// Sequence (total ~6 seconds):
//   1. All-8s flash ×5 (~3.2s):  LEDs full on/off + 7-seg "88888888"/blank
//   2. Student ID (~2s):          last 8 digits of student number
//   3. Name pinyin (~2s):         up to 8 uppercase letters
//   4. Version number (~1s):      "V1.0" left-aligned
// LED patterns change per phase so viewer can distinguish them.
//=============================================================================
static void BootAnimation(void) {
    int i, j;
    // Each array entry is a Seg7Font[] index (0-9=digits, 10-35=A-Z, 36=blank)
    uint8_t id[]   = {5,0,9,1,0,0,5,4};
    uint8_t name[] = {33,18,10,23,29,10,24,36};  // X,I,A,N,T,A,O,_
    uint8_t ver[]  = {31,1+37,6,36,36,36,36,36};    // V,1,_,0,_,_,_,_
    uint8_t all8[] = {8,8,8,8,8,8,8,8};
    uint8_t blank[] = {36,36,36,36,36,36,36,36};

    // Phase 1: flash all-8s ×5 (LED blink synchronous with 7-seg)
    for(i = 0; i < 5; i++) {
        LED_Write(0xFF);
        for(j = 0; j < 25; j++) Show(all8);
        LED_Write(0x00);
        for(j = 0; j < 15; j++) Show(blank);
    }

    // Phase 2: student ID
    LED_Write(0xAA);  // alternating LEDs
    for(j = 0; j < 125; j++) Show(id);

    // Phase 3: name pinyin
    LED_Write(0x55);  // complementary alternating
    for(j = 0; j < 125; j++) Show(name);

    // Phase 4: version number
    LED_Write(0x00);
    for(j = 0; j < 60; j++) Show(ver);

    // Clear display after boot
    LED_Write(0x00);
    for(i = 0; i < 8; i++) {
        I2C_Write(TCA6424_ADDR, TCA6424_OUTPUT2, (uint8_t)(1 << i));
        I2C_Write(TCA6424_ADDR, TCA6424_OUTPUT1, 0x00);
    }
}

//=============================================================================
// Interrupt Handlers
//=============================================================================

// SysTick: Cortex-M4 built-in timer, fires every 1 ms.
// g_tick_ms is the global millisecond counter — all timing derives from it.
// ISR priority = 0x0E0 (lowest), so UART ISR can preempt.
void SysTickIntHandler(void) {
    g_tick_ms++;
}

// UART0: fires on RX (byte received) or RT (receive timeout — 32 bit-times
// of idle, ~2.8 ms at 115200).  RT catches the end of a burst so we can
// process the complete line without a framing protocol.
//
// RX flow: bytes accumulate in g_rx_buf[].  \r or \n → set g_rx_ready,
// main loop picks up the complete command via ProcessCommand().
//   g_rx_ready guard: prevents double-processing if two terminators arrive
//   before main loop drains the buffer.
//
// ISR priority = 3 (group 3 → preempts SysTick which is at 0x0E).
void UART0IntHandler(void) {
    uint32_t status = UARTIntStatus(UART0_BASE, true); // get status
    UARTIntClear(UART0_BASE, status); // clear status

    if(status & (UART_INT_RX | UART_INT_RT)) {
        while(UARTCharsAvail(UART0_BASE)) {
            int32_t c = UARTCharGetNonBlocking(UART0_BASE);
            if(c == -1) break;
            g_led_rx_timer = 50;  // ~50 main-loop iterations = brief flash

            // Line terminators: \r, \n, or both — accept any
            if(c == '\r' || c == '\n') {
                if(g_rx_overflow) {
                    // Line exceeded 64 chars — flag for main loop to send error
                    g_rx_ready = true;
                    g_rx_idx = 0;
                    continue;
                }
                if(g_rx_idx > 0 && !g_rx_ready) {
                    g_rx_buf[g_rx_idx] = '\0';
                    g_rx_ready = true;
                }
                g_rx_idx = 0;  // reset for next line
                continue;
            }
            // §5.2: line length > 64 → flag overflow, drain remaining bytes
            if(g_rx_overflow) continue;
            if(g_rx_idx >= 64) {
                g_rx_overflow = true;
                continue;
            }
            g_rx_buf[g_rx_idx++] = (char)c;
        }
    }
}

//=============================================================================
// Main — Super-Loop Architecture
//
// The system runs a bare-metal super-loop (no RTOS):
//   1. Init all hardware (Clock → SysTick → GPIO → I2C → UART → Buzzer)
//   2. Boot animation (~6s, blocks until done)
//   3. Forever: Show → ReadKeys → ProcessKey → CheckAlarm → ProcessUART
//
// Timing derives from g_tick_ms (SysTick 1ms ISR).  No delay loops in the
// main path — Show() provides the dominant loop period (~16ms per full scan).
//=============================================================================
int main(void) {
    // ── Hardware Init (order matters: clock first, then everything else) ──
    ClockInit();
    SysTickInit();
    GPIOInit();
    I2CInit();
    UARTInit();
    BuzzerInit();

    // ── Default State ───────────────────────────────────────
    g_now.year = 2026; g_now.month = 6; g_now.day = 1;
    g_now.hour = 12; g_now.minute = 0; g_now.second = 0;
    g_alarm.hour = 0; g_alarm.minute = 0; g_alarm.second = 15;
    g_alarm_enable = true;
    g_state = STATE_NORMAL;
    g_disp_mode = MODE_TIME;

    LoadTime(g_disp_buf, &g_now);

    // ── UART Interrupt Setup ────────────────────────────────
    // Enable RX (byte received) and RT (receive timeout) interrupts
    UARTIntEnable(UART0_BASE, UART_INT_RX | UART_INT_RT);
    IntEnable(INT_UART0);

    // NVIC priority: 3-bit group / 0-bit sub priority.
    //   UART0  = 3 (preempt group 3, 4 groups total)
    //   SysTick = 0x0E0 (split: group 7, no subpriority)
    // Lower number = higher priority → UART preempts SysTick.
    IntPriorityGroupingSet(3);
    IntPrioritySet(INT_UART0, 3);
    IntPrioritySet(FAULT_SYSTICK, 0x0e0);

    IntMasterEnable();

    // ── Boot Animation (~6s, blocks) ─────────────────────
    BootAnimation();

    // Capture stable key state after boot animation to avoid false edge
    uint8_t  lastKey = ReadKeys();
    uint8_t  lastGpio = ReadGpioButtons();
    uint32_t keyPressTime = 0;
    bool     longSent = false;
    uint8_t  longKey = 0;
    bool     func_deferred = false;

    // Timing state
    uint32_t last1s = 0;
    uint32_t lastBlink = 0;
    uint32_t lastEvt = 0;
    uint32_t lastLedEvt = 0;

    // Main loop (matches FinalProject structure: Show→ReadKey→Process)
    while(1) {
        // --- 1-second tick ---
        if((g_tick_ms - last1s) >= 1000) {
            last1s = g_tick_ms;
            TimeTick();
            // Push updated time to PC immediately so mirror stays in sync
            if((int32_t)(g_tick_ms - g_tx_cooldown) >= 0) {
                SendImmediateDisp();
            }
        }

        // --- Build display buffer (only when content changed) ---
        if(g_disp_dirty) {
            BuildDisplay();
            g_disp_dirty = false;
        }

        // --- Blink in edit mode (250ms period) ---
        if(g_state != STATE_NORMAL) {
            if((g_tick_ms - lastBlink) >= 250) {
                lastBlink = g_tick_ms;
                g_blink_on = !g_blink_on;
                g_disp_dirty = true;  // Rebuild to show/hide blink field
                SendImmediateDisp();  // Push to PC mirror in real-time
            }
        } else {
            g_blink_on = false;
        }

        // --- Show display (exact match of FinalProject Show → ReadKey pattern) ---
        Show(g_disp_buf);

        // --- Read keys (FinalProject style: simple edge detection, 1→0 = press) ---
        uint8_t curKey = ReadKeys();

        if(curKey != lastKey) {
            uint8_t pressed = lastKey & ~curKey;  // 1→0 transition = press

            // Any key press clears force-digit display
            if(pressed && g_force_digit <= 9) {
                g_force_digit = 0xFF; g_disp_dirty = true;
            }

            if(pressed) {
                keyPressTime = g_tick_ms;
                longSent = false;
                // Isolate lowest active bit (handle single key)
                uint8_t k = pressed & ~(pressed - 1);
                longKey = k;

                // Key dispatch — send *EVT:KEY for every physical key press
                switch(k) {
                    case 0x01: UART_Tx("*EVT:KEY FUNC\r\n");
                        if(g_alarm_ringing || g_triple_ringing) {
                            KeyFunc();  // Alarm stop: immediate on press
                        } else {
                            func_deferred = true;  // Edit cycle: wait for release
                        }
                        break;  // SW1
                    case 0x02: EditShift(); UART_Tx("*EVT:KEY SHIFT\r\n");  break;  // SW2
                    case 0x04: EditAdd();   UART_Tx("*EVT:KEY ADD\r\n");    break;  // SW3
                    case 0x08: EditSave();  UART_Tx("*EVT:KEY SAVE\r\n");   break;  // SW4
                    case 0x10: UART_Tx("*EVT:KEY DISP\r\n");               // SW5: DISP
                        if(g_state == STATE_NORMAL) {
                            if(g_scroll_active) {
                                g_scroll_active = false;
                                g_scroll_auto_clear = 0;
                                g_scroll_wrap_count = 0;
                            } else {
                                g_disp_mode = (g_disp_mode + 1) % MODE_COUNT;
                            }
                            g_disp_dirty = true;
                        }
                        break;
                    case 0x20: UART_Tx("*EVT:KEY SPEED\r\n");              // SW6: SPEED
                        g_scroll_speed = !g_scroll_speed;
                        if(g_scroll_active) { g_scroll_active = false; g_scroll_auto_clear = 0; g_scroll_wrap_count = 0; g_disp_dirty = true; }
                        if(g_state != STATE_NORMAL) g_edit_idle = g_tick_ms;
                        break;
                    case 0x40: UART_Tx("*EVT:KEY FORMAT\r\n");             // SW7: FORMAT
                        g_reverse = !g_reverse;
                        if(g_scroll_active) { g_scroll_active = false; g_scroll_auto_clear = 0; g_scroll_wrap_count = 0; }
                        g_disp_dirty = true;
                        if(g_state != STATE_NORMAL) g_edit_idle = g_tick_ms;
                        break;
                    case 0x80: UART_Tx("*EVT:KEY EXT\r\n");                // SW8: EXT
                        if(g_scroll_active) { g_scroll_active = false; g_scroll_auto_clear = 0; g_scroll_wrap_count = 0; g_disp_dirty = true; }
                        if(g_state != STATE_NORMAL) g_edit_idle = g_tick_ms;
                        break;
                }
            }
            lastKey = curKey;
        }

        // Key release: reset long-press when all keys up
        if(curKey == 0xFF) {
            longKey = 0;
            longSent = false;
        }

        // if((curKey & 0x02) == 0) {
        //     g_disp_all8 = true;
        //     g_disp_dirty = true;
        // } else if(g_disp_all8) {
        //     g_disp_all8 = false;
        //     g_disp_dirty = true;
        // }

        // if(curKey != 0xFF && (curKey & 0x02) == 0) {
        //     g_led_override = true;
        //     g_led_override_val = 0xFF;
        // }
        // if((curKey == 0xFF || (curKey & 0x02) != 0) && g_led_override) {
        //     g_led_override = false;
        // }
        // if(curKey != 0xFF && (curKey & 0x02) == 0) {
        //     g_led_override = true;
        //     g_led_override_val = 0xFF;
        // }
        // if((curKey == 0xFF || (curKey & 0x02) != 0) && g_led_override) {
        //     g_led_override = false;
        // }

        // Long press detection (1000ms hold)
        if(!longSent && longKey != 0 && (curKey & longKey) == 0) {
            if((g_tick_ms - keyPressTime) >= 1000) {
                longSent = true;
                if((longKey & 0x01)) {  // FUNC long = SAVE
                    func_deferred = false;
                    EditSave();
                }
                if((longKey & 0x04)) {  // ADD long = auto-repeat
                }
            }
        }
        // ADD auto-repeat at ≥5Hz (every 200ms) after long press detected
        if(longSent && (longKey & 0x04) && (curKey & 0x04) == 0) {
            if((g_tick_ms - keyPressTime) >= 1200) {
                keyPressTime = g_tick_ms - 1000;
                EditAdd();
            }
        }

        // FUNC short-press on release (deferred from press edge to avoid
        // EditEnter overwriting g_edit before the long-press save)
        if(func_deferred && (curKey & 0x01) && !longSent) {
            switch(g_state) {
                case STATE_NORMAL:      EditEnter(STATE_EDIT_DATE); break;
                case STATE_EDIT_DATE:   EditEnter(STATE_EDIT_TIME); break;
                case STATE_EDIT_TIME:   EditEnter(STATE_EDIT_ALARM); break;
                case STATE_EDIT_ALARM:  EditEnter(STATE_EDIT_DATE); break;
                default: break;
            }
            func_deferred = false;
        }
        if(func_deferred && curKey == 0xFF) {
            func_deferred = false;  // safety clear when all keys released
        }

        // --- I2C Key handling done ---

        // --- GPIO button handling (USER1=PJ0, USER2=PJ1) ---
        // 50ms debounce: ignore transitions within 50ms of the last one
        {
            uint8_t curGpio = ReadGpioButtons();
            if(curGpio != lastGpio && (g_tick_ms - g_last_gpio_time) >= 50) {
                g_last_gpio_time = g_tick_ms;
                uint8_t gpioPressed = ~lastGpio & curGpio;  // 0→1 transition (ReadGpioButtons returns 1=press)
                if(gpioPressed & 0x01) {  // USER1: request PC time sync
                    BuzzerOn();
                    g_beep_end = g_tick_ms + 30;  // 30ms audible click for diag
                    UART_Tx("*EVT:KEY USER1\r\n");
                    if(g_scroll_active) { g_scroll_active = false; g_scroll_auto_clear = 0; g_scroll_wrap_count = 0; g_disp_dirty = true; }
                    if(g_state != STATE_NORMAL) g_edit_idle = g_tick_ms;
                }
                if(gpioPressed & 0x02) {  // USER2: weather display
                    ShowWeather();
                    SendImmediateDisp();
                    UART_Tx("*EVT:KEY USER2\r\n");
                    if(g_state != STATE_NORMAL) g_edit_idle = g_tick_ms;
                }
                lastGpio = curGpio;
            }
        }

        // --- Scroll advance timer (direction-aware) ---
        // Speed: 0=slow(500ms), 1=fast(250ms) per §7 (req1.txt)
        if(g_scroll_active && g_scroll_len > 0 && g_scroll_len > 8) {
            uint32_t interval = g_scroll_speed ? 250 : 500;
            if((g_tick_ms - g_scroll_next) >= interval) {
                g_scroll_next = g_tick_ms;
                if(!g_reverse) {
                    g_scroll_pos++;
                    if(g_scroll_pos >= g_scroll_len) {
                        g_scroll_pos = 0;
                        g_scroll_wrap_count++;
                    }
                } else {
                    if(g_scroll_pos == 0) {
                        g_scroll_pos = (uint8_t)(g_scroll_len - 1);
                        g_scroll_wrap_count++;
                    } else {
                        g_scroll_pos--;
                    }
                }
                g_disp_dirty = true;
                SendImmediateDisp();
                // Auto-return after one full cycle (FAQ Q7)
                if(g_scroll_wrap_count >= 1) {
                    g_scroll_auto_clear = g_tick_ms;
                }
            }
        }

        // --- Edit idle timeout (5 seconds) ---
        if(g_state != STATE_NORMAL) {
            if((g_tick_ms - g_edit_idle) >= 5000) {
                g_state = STATE_NORMAL;
                g_edit_idle = 0;
                g_disp_dirty = true;
            }
        }

        // --- Alarm ---
        // Triple-match chime: when HH == MM == SS (e.g. 01:01:01, 12:12:12)
        // 200ms on/off ringing for ~3 seconds, like a mini-alarm.
        {
            static uint8_t g_triple_last = 0xFF;
            if(!g_alarm_ringing && !g_triple_ringing
               && g_now.hour == g_now.minute && g_now.minute == g_now.second
               && g_now.second != g_triple_last && g_tick_ms > 2000) {
                g_triple_last = g_now.second;
                g_triple_ringing = true;
                g_triple_start = g_tick_ms;
            }
        }

        // Trigger check
        if(!g_alarm_ringing && g_alarm_enable) {
            if(g_now.hour == g_alarm.hour &&
               g_now.minute == g_alarm.minute &&
               g_now.second == g_alarm.second &&
               g_tick_ms > 2000) {  // Skip first 2 seconds to avoid false trigger
                // Alarm takes priority: stop any triple-match chime
                if(g_triple_ringing) {
                    g_triple_ringing = false;
                    PWMOutputState(BUZZER_PWM_BASE, BUZZER_PWM_OUT_BIT, false);
                }
                g_alarm_ringing = true;
                g_alarm_start = g_tick_ms;
                g_beep_active = true;
                UART_Tx("*EVT:ALARM\r\n");
            }
        }
        // Ring handling: 200ms on/off pattern, 10 second timeout
        if(g_alarm_ringing) {
            uint32_t elapsed = g_tick_ms - g_alarm_start;
            if(elapsed >= 10000) {
                g_alarm_ringing = false;
                BuzzerOff();
                UART_Tx("*EVT:ALARM_OFF\r\n");
            } else if(g_beep_active && !g_night_mode) {
                uint32_t phase = elapsed % 400;
                if(phase < 200)
                    PWMOutputState(BUZZER_PWM_BASE, BUZZER_PWM_OUT_BIT, true);
                else
                    PWMOutputState(BUZZER_PWM_BASE, BUZZER_PWM_OUT_BIT, false);
            }
        }
        // Triple-match ring handling: 200ms on/off, 3 second timeout
        if(g_triple_ringing) {
            uint32_t elapsed = g_tick_ms - g_triple_start;
            if(elapsed >= 3000) {
                g_triple_ringing = false;
                PWMOutputState(BUZZER_PWM_BASE, BUZZER_PWM_OUT_BIT, false);
            } else if(!g_night_mode) {
                uint32_t phase = elapsed % 400;
                if(phase < 200)
                    PWMOutputState(BUZZER_PWM_BASE, BUZZER_PWM_OUT_BIT, true);
                else
                    PWMOutputState(BUZZER_PWM_BASE, BUZZER_PWM_OUT_BIT, false);
            }
        }

        // --- LEDs ---
        // LED assignments per §11 (req1.txt):
        //   LED0=heartbeat(1Hz), LED1=alarm enable/ringing, LED2=edit mode,
        //   LED3=UART RX/TX, LED4=weather sunny, LED5=rain/snow(1Hz), LED6=hot>=30C, LED7=NTP sync
        {
            uint8_t mask = 0;
            // LED0: heartbeat always active (even in NIGHT mode)
            if((g_tick_ms % 1000) < 500) mask |= 0x01;
            // In NIGHT mode: only heartbeat LED
            if(!g_night_mode) {
                // LED1: alarm enabled (steady) or ringing (fast flash 200ms)
                if(g_alarm_ringing && ((g_tick_ms % 400) < 200)) mask |= 0x02;
                else if(g_alarm_enable && !g_alarm_ringing) mask |= 0x02;
                // LED2: edit mode (steady)
                if(g_state != STATE_NORMAL) mask |= 0x04;
                // LED3: UART RX/TX (100ms flash)
                if(g_led_rx_timer > 0) { g_led_rx_timer--; mask |= 0x08; }
                if(g_led_tx_timer > 0) { g_led_tx_timer--; mask |= 0x08; }
                // LED4: weather sunny (steady)
                if(g_wx_received && g_weather_type == 0) mask |= 0x10;
                // LED5: rain/snow (1Hz breathing)
                if(g_wx_received && (g_weather_type == 3 || g_weather_type == 4)) {
                    if((g_tick_ms % 1000) < 500) mask |= 0x20;
                }
                // LED6: high temp >= 30 C (steady)
                if(g_wx_received && g_weather_temp >= 30) mask |= 0x40;
                // LED7: NTP sync indicator
                if(g_ntp_synced) mask |= 0x80;
            } else {
                if(g_led_rx_timer > 0) g_led_rx_timer--; // 50 times flash
                if(g_led_tx_timer > 0) g_led_tx_timer--;
            }
            // LED override (takeover mode): use direct value, skip normal logic
            if(g_led_override) {
                LED_Write(g_led_override_val);
            } else {
                LED_Write(mask);
            }
        }

        // --- Beep timer check ---
        if(g_beep_end > 0 && g_tick_ms >= g_beep_end) {
            PWMOutputState(BUZZER_PWM_BASE, BUZZER_PWM_OUT_BIT, false);
            if(!g_alarm_ringing) g_beep_active = false;  // don't silence alarm
            g_beep_end = 0;
        }

        // --- Scroll auto-return check ---
        if(g_scroll_active && g_scroll_auto_clear > 0 && g_tick_ms >= g_scroll_auto_clear) {
            g_scroll_active = false;
            g_scroll_auto_clear = 0;
            g_scroll_wrap_count = 0;
            g_disp_dirty = true;
        }

        // --- Force-digit auto-return ---
        if(g_force_digit <= 9 && g_tick_ms >= g_force_timeout) {
            g_force_digit = 0xFF;
            g_disp_dirty = true;
        }

        // --- Process UART command ---
        if(g_rx_ready) {
            uint32_t saved = IntMasterDisable();
            bool overflow = g_rx_overflow;
            if(!overflow) {
                strncpy(g_tx_buf, g_rx_buf, SERIAL_BUF_MAX);
            }
            g_rx_ready = false;
            g_rx_overflow = false;
            if(!saved) IntMasterEnable();

            if(overflow) {
                UART_Tx("ERROR LINE TOO LONG\r\n");
            } else {
                ProcessCommand(g_tx_buf);
            }
            g_tx_cooldown = g_tick_ms + 150;
        }

        // --- 1Hz DISP event ---
        if((g_tick_ms - lastEvt) >= 1000 && (int32_t)(g_tick_ms - g_tx_cooldown) >= 0) {
            char evt[40];
            char d8[9];
            int i;
            uint8_t dpMask;
            uint8_t v;
            lastEvt = g_tick_ms;
            dpMask = 0;
            for(i = 0; i < 8; i++) {
                v = g_disp_buf[i];
                if(v >= 37) { dpMask |= (1 << i); v -= 37; }
                if(v <= 9) d8[i] = (char)('0' + v);
                else if(v >= 10 && v < 36) d8[i] = (char)('A' + v - 10);
                else d8[i] = '_';
            }
            d8[8] = '\0';
            sprintf(evt, "*EVT:DISP %s %02X %02d %02d %02d\r\n", d8, dpMask,
                    g_now.hour, g_now.minute, g_now.second);
            UART_Tx(evt);
        }

        // --- 4Hz LED event (independent of DISP, captures heartbeat transitions) ---
        if((g_tick_ms - lastLedEvt) >= 250 && (int32_t)(g_tick_ms - g_tx_cooldown) >= 0) {
            char evt[24];
            uint8_t ledState;
            lastLedEvt = g_tick_ms;
            ledState = 0;
            if((g_tick_ms % 1000) < 500) ledState |= 0x01;
            if(g_alarm_ringing && ((g_tick_ms % 400) < 200)) ledState |= 0x02;
            else if(g_alarm_enable) ledState |= 0x02;
            if(g_state != STATE_NORMAL) ledState |= 0x04;
            if(g_led_rx_timer > 0) ledState |= 0x08;
            if(g_led_tx_timer > 0) ledState |= 0x08;
            if(g_wx_received && g_weather_type == 0) ledState |= 0x10;
            if(g_wx_received && (g_weather_type == 3 || g_weather_type == 4)) {
                if((g_tick_ms % 1000) < 500) ledState |= 0x20;
            }
            if(g_wx_received && g_weather_temp >= 30) ledState |= 0x40;
            if(g_ntp_synced) ledState |= 0x80;
            if(g_led_override) ledState = g_led_override_val;
            sprintf(evt, "*EVT:LED %02X\r\n", ledState);
            UART_Tx(evt);
        }
    }
}
