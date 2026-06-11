# *SET:MSG 卡死问题调试记录

## 根因
**`startup_rvmdk.S` 中 UART0 中断向量错误连接到 `IntDefaultHandler`（死循环 `B .`），而非 `UART0IntHandler`。**

Linker 因向量表中无引用，将 `UART0IntHandler` 当作未使用代码删除（`.map` 中可见 `Removing main.o(i.UART0IntHandler)`）。每当 UART RX 中断触发，CPU 跳入死循环，表现为板卡完全卡死（心跳 LED 停止、显示冻结）。

## 修复
`startup_rvmdk.S` 两处修改：
1. 第 78 行：添加 `EXTERN UART0IntHandler`
2. 第 108 行：`DCD IntDefaultHandler ; UART0 Rx and Tx` → `DCD UART0IntHandler ; UART0 Rx and Tx`

## 调试历程

| 轮次 | 假设 | 操作 | 结果 | 结论 |
|------|------|------|------|------|
| 1 | UART_Tx 阻塞 | 改为 fail-fast (SpaceAvail 检查) | 仍卡死 | 不是 TX 阻塞 |
| 2 | C90 代码生成问题 | 修复所有变量声明顺序 | 仍卡死 | 不是编译器问题 |
| 3 | 字符串处理导致 | *SET:MSG handler 精简为 9 字符比较 + UART_Tx | 仍卡死，无 OK | 不在 ProcessCommand 内 |
| 4 | UART_Tx 调用时机 | OK 移到 handler 最前面 | 仍卡死，无 OK | 代码根本没跑到 ProcessCommand |
| 5 | ProcessCommand 相关 | 改为空函数 return | 仍卡死 | 问题在主循环或 ISR 层 |
| 6 | g_rx_ready 处理 | 简化为仅 `g_rx_ready = false` | 仍卡死 | 问题在 ISR 或 vector table |
| 7 | TX→RX 回环 | UART_Tx 中禁用 RX 中断 | 自动 *PING 消失 | 确认存在回环 |
| 8 | 中断向量表 | 检查 startup 文件 + .map | 发现 ISR 未连接 | **根因确认** |

## 经验教训

1. **中断不工作时第一件事：检查启动文件向量表** — 对照 `.map` 看 ISR 是否被链接、是否在向量表中
2. **ARMCC C90 要求变量声明在块顶部** — 变量声明在 `=` 赋值或 `for`/`if` 之后会导致静默错误代码
3. **I2C 操作不要在中断关闭时调用** — `LED_Write` 在 `IntMasterDisable()` 保护区内会卡死
4. **TX→RX 回环诊断** — 板子自发产生命令（*PING/*EVT）说明有回环，需在 TX 期间屏蔽 RX
5. **逐层简化诊断法** — ProcessCommand 清空 → g_rx_ready 最小化 → ISR 检查 → 向量表检查
6. **UART 命令需 `\r`/`\n` 结尾** — ISR 以这些字符作为行结束符触发 `g_rx_ready`
