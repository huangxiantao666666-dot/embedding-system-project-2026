//*****************************************************************************
// main.c - Smart Networked Clock System (S800 Board)
// Based on FinalProject reference HW patterns, adapted for:
//   - 20MHz clock (internal osc + PLL, matches FinalProject)
//   - §3.1-§3.7 board-side requirements
//   - §5 serial protocol with *SET/*GET/*PING/*RST/*EVT
//*****************************************************************************

#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <stdio.h>
#include "inc/hw_memmap.h"
#include "inc/hw_types.h"
#include "inc/hw_ints.h"
#include "inc/hw_nvic.h"
#include "driverlib/gpio.h"
#include "driverlib/pin_map.h"
#include "driverlib/sysctl.h"
#include "driverlib/systick.h"
#include "driverlib/interrupt.h"
#include "driverlib/uart.h"
#include "driverlib/i2c.h"
#include "driverlib/pwm.h"

//=============================================================================
// Hardware Defines (matches FinalProject)
//=============================================================================
#define TCA6424_ADDR        0x22
#define PCA9557_ADDR        0x18

// PCA9557 registers (LEDs)
#define PCA9557_INPUT       0x00
#define PCA9557_OUTPUT      0x01
#define PCA9557_POLINVERT   0x02
#define PCA9557_CONFIG      0x03

// TCA6424 registers
#define TCA6424_INPUT0      0x00
#define TCA6424_INPUT1      0x01
#define TCA6424_INPUT2      0x02
#define TCA6424_OUTPUT0     0x04
#define TCA6424_OUTPUT1     0x05
#define TCA6424_OUTPUT2     0x06
#define TCA6424_CONFIG0     0x0C
#define TCA6424_CONFIG1     0x0D
#define TCA6424_CONFIG2     0x0E

// Buzzer PWM
#define BUZZER_PWM_BASE     PWM0_BASE
#define BUZZER_PWM_GEN      PWM_GEN_3
#define BUZZER_PWM_OUT      PWM_OUT_7
#define BUZZER_PWM_OUT_BIT  PWM_OUT_7_BIT
#define BUZZER_GPIO_PORT    GPIO_PORTK_BASE
#define BUZZER_GPIO_PIN     GPIO_PIN_5

// GPIO buttons
#define USER1_PORT          GPIO_PORTJ_BASE
#define USER1_PIN           GPIO_PIN_0
#define USER2_PORT          GPIO_PORTJ_BASE
#define USER2_PIN           GPIO_PIN_1

// Serial buffer
#define SERIAL_BUF_MAX      128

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
// Global State
//=============================================================================
static uint32_t     g_sysClock;
volatile uint32_t   g_tick_ms = 0;

static DateTime     g_now;              // Current clock time
static DateTime     g_alarm;            // Alarm time
static DateTime     g_edit;             // Edit backup
static bool         g_alarm_enable = true;
static bool         g_alarm_ringing = false;
static uint32_t     g_alarm_start = 0;
static bool         g_beep_active = false;

static SysState     g_state = STATE_NORMAL;
static DisplayMode  g_disp_mode = MODE_TIME;
static EditField    g_edit_field = FIELD_HOUR;
static uint32_t     g_edit_idle = 0;

static bool         g_reverse = false;  // FORMAT RIGHT
static bool         g_blank = false;    // DISPLAY OFF
static uint8_t      g_scroll_speed = 0; // 0=slow, 1=fast

// Display buffer (8 font indices, matches FinalProject Buffer[8])
static uint8_t      g_disp_buf[8];
static bool         g_blink_on = false;   // Blink state for edit mode
static bool         g_disp_dirty = true; // Rebuild display buffer only when needed

// Scroll message (§3.3)
static char     g_scroll_msg[64];
static uint8_t  g_scroll_len = 0;
static uint8_t  g_scroll_pos = 0;
static uint32_t g_scroll_next = 0;
static bool     g_scroll_active = false;

// Weather state (§E2 extension)
static const char* g_weather_msgs[] = {"SUNNY", "CLOUD", "RAINY", "SNOW", "WINDY"};
static uint8_t g_weather_type = 0;   // 0=SUNNY..4=WINDY
static int8_t  g_weather_temp = 20;  // Celsius
static bool    g_wx_received = false;

// Mode (DAY/NIGHT)
static bool     g_night_mode = false;

// UART
static char     g_rx_buf[SERIAL_BUF_MAX];
static volatile uint16_t g_rx_idx = 0;
static volatile bool     g_rx_ready = false;
static char     g_tx_buf[SERIAL_BUF_MAX];

// LED timers (count down from ~50 main loop iterations)
static uint8_t  g_led_rx_timer = 0;
static uint8_t  g_led_tx_timer = 0;
static uint32_t g_tx_cooldown = 0;  // Suppress heartbeats until this tick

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
// I2C Functions (matches FinalProject I2C0_WriteByte/I2C0_ReadByte exactly)
//=============================================================================
static uint8_t I2C_Write(uint8_t dev, uint8_t reg, uint8_t data) {
    uint8_t rop;
    while(I2CMasterBusy(I2C0_BASE)) {}
    I2CMasterSlaveAddrSet(I2C0_BASE, dev, false);
    I2CMasterDataPut(I2C0_BASE, reg);
    I2CMasterControl(I2C0_BASE, I2C_MASTER_CMD_BURST_SEND_START);
    while(I2CMasterBusy(I2C0_BASE)) {}
    rop = (uint8_t)I2CMasterErr(I2C0_BASE);
    I2CMasterDataPut(I2C0_BASE, data);
    I2CMasterControl(I2C0_BASE, I2C_MASTER_CMD_BURST_SEND_FINISH);
    while(I2CMasterBusy(I2C0_BASE)) {}
    rop = (uint8_t)I2CMasterErr(I2C0_BASE);
    return rop;
}

static uint8_t I2C_Read(uint8_t dev, uint8_t reg) {
    uint8_t value, rop;
    while(I2CMasterBusy(I2C0_BASE)) {}
    I2CMasterSlaveAddrSet(I2C0_BASE, dev, false);
    I2CMasterDataPut(I2C0_BASE, reg);
    I2CMasterControl(I2C0_BASE, I2C_MASTER_CMD_SINGLE_SEND);
    while(I2CMasterBusBusy(I2C0_BASE)) {}
    rop = (uint8_t)I2CMasterErr(I2C0_BASE);
    Delay(DELAY_I2C);
    I2CMasterSlaveAddrSet(I2C0_BASE, dev, true);
    I2CMasterControl(I2C0_BASE, I2C_MASTER_CMD_SINGLE_RECEIVE);
    while(I2CMasterBusBusy(I2C0_BASE)) {}
    value = I2CMasterDataGet(I2C0_BASE);
    Delay(DELAY_I2C);
    return value;
}

//=============================================================================
// ReadKeys - returns RAW value (matches FinalProject ReadKey exactly)
// Returns: bit=0 means key pressed (active low), 0xFF = no key pressed
// Also merges GPIO buttons PJ0→bit0, PJ1→bit2
//=============================================================================
static uint8_t ReadKeys(void) {
    // Match FinalProject ReadKey exactly: read I2C port0 directly
    return I2C_Read(TCA6424_ADDR, TCA6424_INPUT0);
}

// Read GPIO buttons PJ0(USER1) and PJ1(USER2) — separate from I2C keys
// Returns bit0=USER1 pressed, bit1=USER2 pressed (active low)
static uint8_t ReadGpioButtons(void) {
    uint8_t result = 0;
    if((GPIOPinRead(USER1_PORT, USER1_PIN) & USER1_PIN) == 0) result |= 0x01;
    if((GPIOPinRead(USER2_PORT, USER2_PIN) & USER2_PIN) == 0) result |= 0x02;
    return result;
}

//=============================================================================
// Display Functions
//=============================================================================
// Scan all 8 digits — exact match of FinalProject Show()
// At 20MHz: Delay(10000) × ~4 cycles = ~2ms per digit
static void Show(uint8_t* buf) {
    int i;
    for(i = 0; i < 8; i++) {
        I2C_Write(TCA6424_ADDR, TCA6424_OUTPUT2, (uint8_t)(1 << i));
        I2C_Write(TCA6424_ADDR, TCA6424_OUTPUT1, Seg7Font[buf[i]]);
        Delay(10000);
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
        buf[5] += 37;
        buf[3] += 37;
    }
}

//=============================================================================
// LED Functions
//=============================================================================
static void LED_Write(uint8_t mask) {
    I2C_Write(PCA9557_ADDR, PCA9557_OUTPUT, ~mask); // active-low
}

//=============================================================================
// Buzzer Functions (matches FinalProject)
//=============================================================================
static void BuzzerInit(void) {
    uint32_t pwmClk = SysCtlClockGet();
    uint32_t load = (pwmClk / 523) - 1;

    SysCtlPeripheralEnable(SYSCTL_PERIPH_PWM0);
    SysCtlPeripheralEnable(SYSCTL_PERIPH_GPIOK);
    while(!SysCtlPeripheralReady(SYSCTL_PERIPH_PWM0)) {}
    while(!SysCtlPeripheralReady(SYSCTL_PERIPH_GPIOK)) {}

    GPIOPinTypePWM(BUZZER_GPIO_PORT, BUZZER_GPIO_PIN);
    GPIOPinConfigure(GPIO_PK5_M0PWM7);

    PWMGenConfigure(BUZZER_PWM_BASE, BUZZER_PWM_GEN,
                    PWM_GEN_MODE_DOWN | PWM_GEN_MODE_NO_SYNC);
    PWMGenPeriodSet(BUZZER_PWM_BASE, BUZZER_PWM_GEN, load);
    PWMPulseWidthSet(BUZZER_PWM_BASE, BUZZER_PWM_OUT, load / 2);
    PWMGenEnable(BUZZER_PWM_BASE, BUZZER_PWM_GEN);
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
    if(g_now.year > 2099) g_now.year = 2020;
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
            if(g_edit.year >= 2020 && g_edit.year <= 2099 &&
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
                if(g_edit.year > 2099) g_edit.year = 2020;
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

    if(g_state != STATE_NORMAL) {
        // Edit mode display
        DateTime* t = &g_edit;
        if(g_state == STATE_EDIT_DATE) LoadDate(g_disp_buf, t);
        else                           LoadTime(g_disp_buf, t);

        // Blink current field (g_blink_on toggled by main loop)
        if(g_blink_on) {
            switch(g_edit_field) {
                case FIELD_HOUR:
                    if(g_state == STATE_EDIT_DATE) {
                        g_disp_buf[0]=g_disp_buf[1]=g_disp_buf[2]=g_disp_buf[3]=36;
                    } else {
                        g_disp_buf[0]=g_disp_buf[1]=36;
                    }
                    break;
                case FIELD_MINUTE:
                    if(g_state == STATE_EDIT_DATE) {
                        g_disp_buf[4]=g_disp_buf[5]=36;
                    } else {
                        g_disp_buf[2]=g_disp_buf[3]=36;
                    }
                    break;
                case FIELD_SECOND:
                    if(g_state == STATE_EDIT_DATE) {
                        g_disp_buf[6]=g_disp_buf[7]=36;
                    } else {
                        g_disp_buf[4]=g_disp_buf[5]=36;
                    }
                    break;
            }
        }
    } else {
        // Normal display — scroll message takes priority
        if(g_scroll_active && g_scroll_len > 0) {
            uint8_t j, idx;
            char c;
            if(!g_reverse) {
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
            case MODE_DATE:  LoadDate(g_disp_buf, &g_now);   break;
            case MODE_YEAR:
                for(i = 0; i < 4; i++) g_disp_buf[i] = 36;
                g_disp_buf[4] = (uint8_t)((g_now.year / 1000) % 10);
                g_disp_buf[5] = (uint8_t)((g_now.year / 100) % 10);
                g_disp_buf[6] = (uint8_t)((g_now.year / 10) % 10);
                g_disp_buf[7] = (uint8_t)(g_now.year % 10);
                break;
            default: break;
        }
        // NIGHT mode: blank seconds, show only HH.MM (4 digits)
        if(g_night_mode) {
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
static void UART_Tx(const char* s) {
    g_led_tx_timer = 50;
    while(*s) {
        UARTCharPut(UART0_BASE, *s);
        s++;
    }
}

// Remove spaces and convert to uppercase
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
    sprintf(evt, "*EVT:DISP %s %02X\r\n", d8, dpMask);
    UART_Tx(evt);
}

// Cycle weather display on USER2 press — shows weather word on scroll
static void ShowWeather(void) {
    const char* w; uint8_t i;
    w = g_weather_msgs[g_weather_type];
    for(i = 0; w[i]; i++) g_scroll_msg[i] = w[i];
    g_scroll_len = i;
    g_scroll_pos = 0;
    g_scroll_active = true;
    g_scroll_next = g_tick_ms;
    g_disp_dirty = true;
}

static void ProcessCommand(char* cmd) {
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
                g_scroll_msg[len] = (char)((*msg >= 'a' && *msg <= 'z') ? *msg - 32 : *msg);
                len++;
                msg++;
            }
            g_scroll_msg[len] = '\0';
            g_scroll_len = len;
            g_scroll_pos = 0;
            g_scroll_active = (len > 0);
            g_scroll_next = g_tick_ms;
            g_disp_dirty = true;
            UART_Tx("OK\r\n");
            // Build *EVT:DISP for scroll message
            if(!g_reverse) {
                for(j = 0; j < 8; j++) {
                    if(j < len) {
                        cc = g_scroll_msg[j];
                        d8[j] = (cc == ' ') ? '_' : cc;
                    } else d8[j] = '_';
                }
            } else {
                for(j = 0; j < 8; j++) {
                    if(j < len) {
                        cc = g_scroll_msg[j];
                        d8[7-j] = (cc == ' ') ? '_' : cc;
                    } else d8[7-j] = '_';
                }
            }
            d8[8] = '\0';
            sprintf(g_tx_buf, "*EVT:DISP %s 00\r\n", d8);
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
            hasYr = HasWord(params, "YEAR");
            hasMo = HasWord(params, "MONTH");
            hasDa = HasWord(params, "DATE");
            n = ExtractInts(params, nums, 3);
            if(hasYr || hasMo || hasDa) {
                vi = 0;
                if(hasYr && vi < n && nums[vi] >= 2020 && nums[vi] <= 2099) { g_now.year = (uint16_t)nums[vi]; vi++; }
                if(hasMo && vi < n && nums[vi] >= 1 && nums[vi] <= 12)       { g_now.month = (uint8_t)nums[vi]; vi++; }
                if(hasDa && vi < n && nums[vi] >= 1 && nums[vi] <= 31)       { g_now.day = (uint8_t)nums[vi]; vi++; }
            } else if(n >= 3) {
                if(nums[0] >= 2020 && nums[0] <= 2099) g_now.year = (uint16_t)nums[0];
                if(nums[1] >= 1 && nums[1] <= 12) g_now.month = (uint8_t)nums[1];
                if(nums[2] >= 1 && nums[2] <= 31) g_now.day = (uint8_t)nums[2];
            }
            g_disp_dirty = true;
            SendImmediateDisp();
            UART_Tx("OK\r\n");
            sprintf(evtBuf, "*EVT:EDIT DATE %04d.%02d.%02d\r\n",
                    g_now.year, g_now.month, g_now.day);
            UART_Tx(evtBuf);
            g_led_rx_timer = 200;  // Extended LED flash for sync indication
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
            hasHr = HasWord(params, "HOUR");
            hasMi = HasWord(params, "MIN");
            hasSe = HasWord(params, "SEC");
            n = ExtractInts(params, nums, 3);
            if(hasHr || hasMi || hasSe) {
                vi = 0;
                if(hasHr && vi < n && nums[vi] <= 23) { g_now.hour = (uint8_t)nums[vi]; vi++; }
                if(hasMi && vi < n && nums[vi] <= 59) { g_now.minute = (uint8_t)nums[vi]; vi++; }
                if(hasSe && vi < n && nums[vi] <= 59) { g_now.second = (uint8_t)nums[vi]; vi++; }
            } else if(n >= 3) {
                if(nums[0] <= 23) g_now.hour = (uint8_t)nums[0];
                if(nums[1] <= 59) g_now.minute = (uint8_t)nums[1];
                if(nums[2] <= 59) g_now.second = (uint8_t)nums[2];
            }
            g_disp_dirty = true;
            SendImmediateDisp();
            UART_Tx("OK\r\n");
            sprintf(evtBuf, "*EVT:EDIT TIME %02d.%02d.%02d\r\n",
                    g_now.hour, g_now.minute, g_now.second);
            UART_Tx(evtBuf);
            g_led_rx_timer = 200;  // Extended LED flash for sync indication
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
            hasHr = HasWord(params, "HOUR");
            hasMi = HasWord(params, "MIN");
            hasSe = HasWord(params, "SEC");
            n = ExtractInts(params, nums, 3);
            if(hasHr || hasMi || hasSe) {
                vi = 0;
                if(hasHr && vi < n && nums[vi] <= 23) { g_alarm.hour = (uint8_t)nums[vi]; vi++; }
                if(hasMi && vi < n && nums[vi] <= 59) { g_alarm.minute = (uint8_t)nums[vi]; vi++; }
                if(hasSe && vi < n && nums[vi] <= 59) { g_alarm.second = (uint8_t)nums[vi]; vi++; }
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

        // *SET:WEATHER — handle before NormalizeCmd to preserve spaces
        // Format: *SET:WEATHER <TYPE> [<TEMP>]
        // TYPE: SUNNY|CLOUD|RAINY|SNOW|WINDY, TEMP: optional temperature in Celsius
        {
            int abn = AbbrevMatch(cmd, "*SET:WEATher");
            if(abn > 0 && (cmd[abn] == ' ' || cmd[abn] == '\t')) {
                char* wx = cmd + abn;
                while(*wx == ' ' || *wx == '\t') wx++;
                if(HasWord(wx, "SUNNY"))      g_weather_type = 0;
                else if(HasWord(wx, "CLOUD")) g_weather_type = 1;
                else if(HasWord(wx, "RAINY")) g_weather_type = 2;
                else if(HasWord(wx, "SNOW"))  g_weather_type = 3;
                else if(HasWord(wx, "WINDY")) g_weather_type = 4;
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
        g_night_mode = false;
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
                if(strcmp(keyname, "FUNC") == 0)      { KeyFunc(); SendImmediateDisp(); }
                else if(strcmp(keyname, "SHIFT") == 0) { EditShift(); SendImmediateDisp(); }
                else if(strcmp(keyname, "ADD") == 0)   { EditAdd(); SendImmediateDisp(); }
                else if(strcmp(keyname, "SAVE") == 0) { EditSave(); SendImmediateDisp(); }
                else if(strcmp(keyname, "DISP") == 0) {
                    if(g_state == STATE_NORMAL) {
                        if(g_scroll_active) { g_scroll_active = false; }
                        else { g_disp_mode = (g_disp_mode + 1) % MODE_COUNT; }
                        g_disp_dirty = true;
                    }
                    SendImmediateDisp();
                }
                else if(strcmp(keyname, "SPEED") == 0)  { g_scroll_speed = !g_scroll_speed; }
                else if(strcmp(keyname, "FORMAT") == 0) { g_reverse = !g_reverse; g_disp_dirty = true; SendImmediateDisp(); }
                else if(strcmp(keyname, "EXT") == 0)    {}
                else if(strcmp(keyname, "USER1") == 0)  { UART_Tx("*EVT:KEY USER1\r\n"); }
                else if(strcmp(keyname, "USER2") == 0)  { ShowWeather(); SendImmediateDisp(); }
                else { UART_Tx("ERROR BAD KEY\r\n"); return; }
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
                sprintf(g_tx_buf, "OK %02d.%02d.%02d\r\n", g_now.second, g_now.minute, g_now.hour);
            UART_Tx(g_tx_buf); return;
        }

        // *GET:DATE (abbrev: DAT, DATE)
        if(AbbrevMatch(param, "DATe") > 0) {
            if(!g_reverse)
                sprintf(g_tx_buf, "OK %04d.%02d.%02d\r\n", g_now.year, g_now.month, g_now.day);
            else
                sprintf(g_tx_buf, "OK %02d.%02d.%04d\r\n", g_now.day, g_now.month, g_now.year);
            UART_Tx(g_tx_buf); return;
        }

        // *GET:ALARM (all uppercase, no abbreviation)
        if(AbbrevMatch(param, "ALARM") > 0) {
            if(!g_reverse)
                sprintf(g_tx_buf, "OK %02d.%02d.%02d\r\n", g_alarm.hour, g_alarm.minute, g_alarm.second);
            else
                sprintf(g_tx_buf, "OK %02d.%02d.%02d\r\n", g_alarm.second, g_alarm.minute, g_alarm.hour);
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
// Init Functions
//=============================================================================
static void ClockInit(void) {
    // Match FinalProject exact clock config: internal 16MHz osc + PLL → 20MHz
    g_sysClock = SysCtlClockFreqSet((SYSCTL_XTAL_16MHZ |
                                      SYSCTL_OSC_INT |
                                      SYSCTL_USE_PLL |
                                      SYSCTL_CFG_VCO_480), 20000000);
}

static void GPIOInit(void) {
    SysCtlPeripheralEnable(SYSCTL_PERIPH_GPIOJ);
    while(!SysCtlPeripheralReady(SYSCTL_PERIPH_GPIOJ)) {}
    GPIOPinTypeGPIOInput(USER1_PORT, USER1_PIN | USER2_PIN);
    GPIOPadConfigSet(USER1_PORT, USER1_PIN, GPIO_STRENGTH_2MA, GPIO_PIN_TYPE_STD_WPU);
    GPIOPadConfigSet(USER2_PORT, USER2_PIN, GPIO_STRENGTH_2MA, GPIO_PIN_TYPE_STD_WPU);

    SysCtlPeripheralEnable(SYSCTL_PERIPH_GPIOF);
    while(!SysCtlPeripheralReady(SYSCTL_PERIPH_GPIOF)) {}
    GPIOPinTypeGPIOOutput(GPIO_PORTF_BASE, GPIO_PIN_0);
}

static void I2CInit(void) {
    SysCtlPeripheralEnable(SYSCTL_PERIPH_I2C0);
    SysCtlPeripheralEnable(SYSCTL_PERIPH_GPIOB);
    while(!SysCtlPeripheralReady(SYSCTL_PERIPH_I2C0)) {}
    while(!SysCtlPeripheralReady(SYSCTL_PERIPH_GPIOB)) {}

    GPIOPinConfigure(GPIO_PB2_I2C0SCL);
    GPIOPinConfigure(GPIO_PB3_I2C0SDA);
    GPIOPinTypeI2CSCL(GPIO_PORTB_BASE, GPIO_PIN_2);
    GPIOPinTypeI2C(GPIO_PORTB_BASE, GPIO_PIN_3);

    I2CMasterInitExpClk(I2C0_BASE, g_sysClock, true);  // 400kHz
    I2CMasterEnable(I2C0_BASE);

    // Configure TCA6424
    I2C_Write(TCA6424_ADDR, TCA6424_CONFIG0, 0xFF); // Port0: all inputs (keys)
    I2C_Write(TCA6424_ADDR, TCA6424_CONFIG1, 0x00); // Port1: all outputs (segments)
    I2C_Write(TCA6424_ADDR, TCA6424_CONFIG2, 0x00); // Port2: all outputs (digits)

    // Configure PCA9557
    I2C_Write(PCA9557_ADDR, PCA9557_CONFIG, 0x00);    // All outputs
    I2C_Write(PCA9557_ADDR, PCA9557_OUTPUT, 0xFF);    // All LEDs off
}

static void UARTInit(void) {
    SysCtlPeripheralEnable(SYSCTL_PERIPH_UART0);
    SysCtlPeripheralEnable(SYSCTL_PERIPH_GPIOA);
    while(!SysCtlPeripheralReady(SYSCTL_PERIPH_UART0)) {}
    while(!SysCtlPeripheralReady(SYSCTL_PERIPH_GPIOA)) {}

    GPIOPinConfigure(GPIO_PA0_U0RX);
    GPIOPinConfigure(GPIO_PA1_U0TX);
    GPIOPinTypeUART(GPIO_PORTA_BASE, GPIO_PIN_0 | GPIO_PIN_1);

    UARTConfigSetExpClk(UART0_BASE, g_sysClock, 115200,
                        UART_CONFIG_WLEN_8 | UART_CONFIG_STOP_ONE |
                        UART_CONFIG_PAR_NONE);
}

static void SysTickInit(void) {
    SysTickPeriodSet(g_sysClock / 1000);  // 1ms
    SysTickIntEnable();
    SysTickEnable();
}

//=============================================================================
// Boot Animation (§3.1)
//=============================================================================
static void BootAnimation(void) {
    int i, j;
    uint8_t id[]   = {5,0,9,1,0,0,5,4};
    uint8_t name[] = {17,30,10,23,16,33,29,10};
    uint8_t ver[]  = {31,1,36,0,36,36,36,36};
    uint8_t all8[] = {8,8,8,8,8,8,8,8};
    uint8_t blank[] = {36,36,36,36,36,36,36,36};

    // All 8s + LED flash 5 times (on ~400ms, off ~240ms each)
    for(i = 0; i < 5; i++) {
        LED_Write(0xFF);
        for(j = 0; j < 25; j++) Show(all8);
        LED_Write(0x00);
        for(j = 0; j < 15; j++) Show(blank);
    }

    // Student ID (~2 seconds)
    LED_Write(0xAA);
    for(j = 0; j < 125; j++) Show(id);

    // Name (~2 seconds)
    LED_Write(0x55);
    for(j = 0; j < 125; j++) Show(name);

    // Version (~1 second)
    LED_Write(0x00);
    for(j = 0; j < 60; j++) Show(ver);

    // Clear display
    LED_Write(0x00);
    for(i = 0; i < 8; i++) {
        I2C_Write(TCA6424_ADDR, TCA6424_OUTPUT2, (uint8_t)(1 << i));
        I2C_Write(TCA6424_ADDR, TCA6424_OUTPUT1, 0x00);
    }
}

//=============================================================================
// Interrupt Handlers
//=============================================================================
void SysTickIntHandler(void) {
    g_tick_ms++;
}

void UART0IntHandler(void) {
    uint32_t status = UARTIntStatus(UART0_BASE, true);
    UARTIntClear(UART0_BASE, status);

    if(status & (UART_INT_RX | UART_INT_RT)) {
        while(UARTCharsAvail(UART0_BASE)) {
            int32_t c = UARTCharGetNonBlocking(UART0_BASE);
            if(c == -1) break;
            g_led_rx_timer = 50;

            if(c == '\r' || c == '\n') {
                if(g_rx_idx > 0) {
                    g_rx_buf[g_rx_idx] = '\0';
                    g_rx_ready = true;
                }
                g_rx_idx = 0;
                continue;
            }
            if(g_rx_idx < SERIAL_BUF_MAX - 1) {
                g_rx_buf[g_rx_idx++] = (char)c;
            }
        }
    }
}

//=============================================================================
// Main
//=============================================================================
int main(void) {
    // Hardware init
    ClockInit();
    SysTickInit();
    GPIOInit();
    I2CInit();
    UARTInit();
    BuzzerInit();

    // State init (matches FinalProject initial values)
    g_now.year = 2026; g_now.month = 6; g_now.day = 1;
    g_now.hour = 12; g_now.minute = 0; g_now.second = 0;
    g_alarm.hour = 0; g_alarm.minute = 0; g_alarm.second = 15;
    g_alarm_enable = true;
    g_state = STATE_NORMAL;
    g_disp_mode = MODE_TIME;

    // Initialize display buffer
    LoadTime(g_disp_buf, &g_now);

    // UART interrupts
    UARTIntEnable(UART0_BASE, UART_INT_RX | UART_INT_RT);
    IntEnable(INT_UART0);

    // Interrupt priority: UART above SysTick (matching FinalProject)
    IntPriorityGroupingSet(3);
    IntPrioritySet(INT_UART0, 3);
    IntPrioritySet(FAULT_SYSTICK, 0x0e0);

    IntMasterEnable();

    // Boot animation
    BootAnimation();

    // Capture stable key state after boot animation to avoid false edge
    uint8_t  lastKey = ReadKeys();
    uint8_t  lastGpio = ReadGpioButtons();
    uint32_t keyPressTime = 0;
    bool     longSent = false;
    uint8_t  longKey = 0;

    // Timing state
    uint32_t last1s = 0;
    uint32_t lastBlink = 0;
    uint32_t lastEvt = 0;

    // Main loop (matches FinalProject structure: Show→ReadKey→Process)
    while(1) {
        // --- 1-second tick ---
        if((g_tick_ms - last1s) >= 1000) {
            last1s = g_tick_ms;
            TimeTick();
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

            if(pressed) {
                keyPressTime = g_tick_ms;
                longSent = false;
                // Isolate lowest active bit (handle single key)
                uint8_t k = pressed & ~(pressed - 1);
                longKey = k;

                // Key dispatch — send *EVT:KEY for every physical key press
                switch(k) {
                    case 0x01: KeyFunc();   UART_Tx("*EVT:KEY FUNC\r\n");   break;  // SW1
                    case 0x02: EditShift(); UART_Tx("*EVT:KEY SHIFT\r\n");  break;  // SW2
                    case 0x04: EditAdd();   UART_Tx("*EVT:KEY ADD\r\n");    break;  // SW3
                    case 0x08: EditSave();  UART_Tx("*EVT:KEY SAVE\r\n");   break;  // SW4
                    case 0x10: UART_Tx("*EVT:KEY DISP\r\n");               // SW5: DISP
                        if(g_state == STATE_NORMAL) {
                            if(g_scroll_active) {
                                g_scroll_active = false;
                            } else {
                                g_disp_mode = (g_disp_mode + 1) % MODE_COUNT;
                            }
                            g_disp_dirty = true;
                        }
                        break;
                    case 0x20: UART_Tx("*EVT:KEY SPEED\r\n");              // SW6: SPEED
                        g_scroll_speed = !g_scroll_speed;
                        if(g_state != STATE_NORMAL) g_edit_idle = g_tick_ms;
                        break;
                    case 0x40: UART_Tx("*EVT:KEY FORMAT\r\n");             // SW7: FORMAT
                        g_reverse = !g_reverse;
                        g_disp_dirty = true;
                        if(g_state != STATE_NORMAL) g_edit_idle = g_tick_ms;
                        break;
                    case 0x80: UART_Tx("*EVT:KEY EXT\r\n");                // SW8: EXT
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

        // Long press detection (1000ms hold)
        if(!longSent && longKey != 0 && (curKey & longKey) == 0) {
            if((g_tick_ms - keyPressTime) >= 1000) {
                longSent = true;
                if((longKey & 0x01)) {  // FUNC long = SAVE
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

        // --- I2C Key handling done ---

        // --- GPIO button handling (USER1=PJ0, USER2=PJ1) ---
        {
            uint8_t curGpio = ReadGpioButtons();
            if(curGpio != lastGpio) {
                uint8_t gpioPressed = ~lastGpio & curGpio;  // 0→1 transition (ReadGpioButtons returns 1=press)
                if(gpioPressed & 0x01) {  // USER1: request PC time sync
                    UART_Tx("*EVT:KEY USER1\r\n");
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
        if(g_scroll_active && g_scroll_len > 0) {
            uint32_t interval = g_scroll_speed ? 200 : 400;
            if((g_tick_ms - g_scroll_next) >= interval) {
                g_scroll_next = g_tick_ms;
                if(!g_reverse) {
                    // LEFT: forward through message
                    g_scroll_pos++;
                    if(g_scroll_pos >= g_scroll_len) g_scroll_pos = 0;
                } else {
                    // RIGHT: backward through message
                    if(g_scroll_pos == 0) g_scroll_pos = (uint8_t)(g_scroll_len - 1);
                    else g_scroll_pos--;
                }
                g_disp_dirty = true;
                SendImmediateDisp();  // Push scroll update to PC mirror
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
        // Trigger check
        if(!g_alarm_ringing && g_alarm_enable) {
            if(g_now.hour == g_alarm.hour &&
               g_now.minute == g_alarm.minute &&
               g_now.second == g_alarm.second &&
               g_tick_ms > 2000) {  // Skip first 2 seconds to avoid false trigger
                g_alarm_ringing = true;
                g_alarm_start = g_tick_ms;
                g_beep_active = true;
                UART_Tx("*EVT:ALARM\r\n");
            }
        }
        // Ring handling: 500ms on/off pattern, 10 second timeout
        if(g_alarm_ringing) {
            uint32_t elapsed = g_tick_ms - g_alarm_start;
            if(elapsed >= 10000) {
                g_alarm_ringing = false;
                BuzzerOff();
                UART_Tx("*EVT:ALARM_OFF\r\n");
            } else if(g_beep_active && !g_night_mode) {
                uint32_t phase = elapsed % 1000;
                if(phase < 500)
                    PWMOutputState(BUZZER_PWM_BASE, BUZZER_PWM_OUT_BIT, true);
                else
                    PWMOutputState(BUZZER_PWM_BASE, BUZZER_PWM_OUT_BIT, false);
            }
        }

        // --- LEDs ---
        {
            uint8_t mask = 0;
            // LED0: heartbeat always active (even in NIGHT mode)
            if((g_tick_ms % 1000) < 500) mask |= 0x01;
            // In NIGHT mode: only heartbeat LED
            if(!g_night_mode) {
                if(g_alarm_enable) mask |= 0x02;                     // LED1: alarm enabled
                if(g_alarm_ringing && ((g_tick_ms % 500) < 250)) mask |= 0x04; // LED2: ringing
                if(g_state != STATE_NORMAL) mask |= 0x08;            // LED3: edit mode
                if(g_led_rx_timer > 0) { g_led_rx_timer--; mask |= 0x10; }  // LED4: RX
                if(g_led_tx_timer > 0) { g_led_tx_timer--; mask |= 0x20; }  // LED5: TX
                if(g_wx_received)    mask |= 0x20;                   // LED5: weather received
                if(g_reverse)        mask |= 0x40;                   // LED6: FORMAT
                if(g_weather_type == 2 || g_weather_type == 3) mask |= 0x40; // LED6: rain/snow
                if(g_scroll_speed == 1) mask |= 0x80;                // LED7: fast scroll
                if(g_weather_temp > 30) mask |= 0x80;                // LED7: high temp (>30 C)
            } else {
                // Still decrement timers in NIGHT mode
                if(g_led_rx_timer > 0) g_led_rx_timer--;
                if(g_led_tx_timer > 0) g_led_tx_timer--;
            }
            LED_Write(mask);
        }

        // --- Process UART command ---
        if(g_rx_ready) {
            uint32_t saved = IntMasterDisable();
            strncpy(g_tx_buf, g_rx_buf, SERIAL_BUF_MAX);
            g_rx_ready = false;
            if(!saved) IntMasterEnable();
            ProcessCommand(g_tx_buf);
            g_tx_cooldown = g_tick_ms + 150;
        }

        // --- 1Hz event heartbeat ---
        if((g_tick_ms - lastEvt) >= 1000 && (int32_t)(g_tick_ms - g_tx_cooldown) >= 0) {
            char evt[40];
            char d8[9];
            int i;
            uint8_t dpMask;
            uint8_t v;
            uint8_t ledState;
            lastEvt = g_tick_ms;
            // Build *EVT:DISP (8 chars + DP hex)
            dpMask = 0;
            for(i = 0; i < 8; i++) {
                v = g_disp_buf[i];
                if(v >= 37) { dpMask |= (1 << i); v -= 37; }
                if(v <= 9) d8[i] = (char)('0' + v);
                else if(v >= 10 && v < 36) d8[i] = (char)('A' + v - 10);
                else d8[i] = '_';
            }
            d8[8] = '\0';
            sprintf(evt, "*EVT:DISP %s %02X\r\n", d8, dpMask);
            UART_Tx(evt);
            // *EVT:LED heartbeat
            ledState = 0;
            if((g_tick_ms % 1000) < 500) ledState |= 0x01;
            if(g_alarm_enable) ledState |= 0x02;
            if(g_alarm_ringing && ((g_tick_ms % 500) < 250)) ledState |= 0x04;
            if(g_state != STATE_NORMAL) ledState |= 0x08;
            if(g_led_rx_timer > 0) ledState |= 0x10;
            if(g_led_tx_timer > 0) ledState |= 0x20;
            if(g_reverse) ledState |= 0x40;
            if(g_scroll_speed == 1) ledState |= 0x80;
            sprintf(evt, "*EVT:LED %02X\r\n", ledState);
            UART_Tx(evt);
        }
    }
}
