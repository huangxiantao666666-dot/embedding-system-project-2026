"""
S800 AI Agent — LangGraph ReAct agent with DeepSeek LLM for natural language
control of the S800 Smart Networked Clock System board.

Tools map natural language intents to serial protocol commands (*SET:...).
Complex workflows (NTP sync, weather fetch) delegate to MainWindow callbacks.
"""

import os

import requests

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent

# Load .env from submission/ root (two levels up from core/)
_base = os.path.dirname(os.path.abspath(__file__))
_env_path = os.path.join(_base, "..", "..", ".env")
if os.path.exists(_env_path):
    load_dotenv(_env_path)

SYSTEM_PROMPT = """\
You are the S800 Smart Networked Clock assistant. You control a TM4C1294 board
via serial commands. You can set and query time, date, alarm, display mode,
format, scroll message, simulate key presses, sync NTP time, and fetch weather.

Available commands (all sent over serial with \\r\\n terminator):

TIME & DATE:
- *SET:TIME HOUR MIN SEC h m s       (h 0-23, m 0-59, s 0-59)
- *SET:DATE YEAR MONTH DATE y m d    (y 0-9999, m 1-12, d 1-31)
- *SET:ALARM HOUR MIN SEC h m s      (h 0-23, m 0-59, s 0-59)
- *GET:TIME                          query current time
- *GET:DATE                          query current date
- *GET:ALARM                         query alarm time

DISPLAY & MODE:
- *SET:DISPLAY ON|OFF                turn display on/off
- *SET:FORMAT LEFT|RIGHT             normal or horizontally mirrored
- *SET:MODE DAY|NIGHT                brightness mode
- *SET:MSG <text>                    scroll message on display
- *GET:DISPLAY                       query display state (ON/OFF)
- *GET:FORMAT                        query format direction (LEFT/RIGHT)

KEY SIMULATION:
- *SET:KEY FUNC|SHIFT|ADD|SAVE|DISP|SPEED|FORMAT|EXT|USER1|USER2

WEATHER & LED:
- *SET:WEA <temp> <COND>             set weather (COND=SUN/CLD/OVC/RAI/SNO/FOG)
- *SET:BEEP <ms>                     sound buzzer (10-5000ms)

SYSTEM:
- *PING                              check board uptime
- *RST                               reset to defaults

BOARD BUTTON LAYOUT:
  K1=FUNC  K2=SHIFT  K3=ADD(+)  K4=SAVE
  K5=DISP  K6=SPEED  K7=FORMAT  K8=EXT

When the user asks to:
- "sync time" or "sync NTP": use sync_ntp tool
- "get weather" or "weather": use fetch_weather tool (fetches live weather)
- "beep" or "sound buzzer": use beep tool (10-5000ms, default 200ms)
- Set time/date/alarm/mode/display/format: use the corresponding set_* tool
- Query time/date/alarm/display/format: use the corresponding get_* tool
- Press a button: use press_key tool
- Reset the board: use reset_board tool

Always confirm what you did in a friendly, concise way (in Chinese if the user
writes in Chinese). Only use one tool per response unless the user asks for
multiple things at once."""


def _make_tools(send_command, send_and_wait, trigger_ntp, trigger_weather):
    """Create tool functions closed over the MainWindow callbacks."""

    @tool
    def set_time(hour: int, minute: int, second: int = 0) -> str:
        """Set the S800 clock time. hour: 0-23, minute: 0-59, second: 0-59."""
        if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
            return "Error: invalid time values"
        cmd = f"*SET:TIME HOUR MIN SEC {hour:02d} {minute:02d} {second:02d}\r\n"
        send_command(cmd)
        return f"Time set to {hour:02d}:{minute:02d}:{second:02d}"

    @tool
    def set_date(year: int, month: int, day: int) -> str:
        """Set the S800 clock date. year: 0-9999, month: 1-12, day: 1-31."""
        if not (0 <= year <= 9999 and 1 <= month <= 12 and 1 <= day <= 31):
            return "Error: invalid date values"
        cmd = f"*SET:DATE YEAR MONTH DATE {year} {month:02d} {day:02d}\r\n"
        send_command(cmd)
        return f"Date set to {year}-{month:02d}-{day:02d}"

    @tool
    def set_alarm(hour: int, minute: int, second: int = 0) -> str:
        """Set the S800 alarm time. hour: 0-23, minute: 0-59, second: 0-59."""
        if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
            return "Error: invalid alarm values"
        cmd = f"*SET:ALARM HOUR MIN SEC {hour:02d} {minute:02d} {second:02d}\r\n"
        send_command(cmd)
        return f"Alarm set to {hour:02d}:{minute:02d}:{second:02d}"

    @tool
    def set_display(on: bool) -> str:
        """Turn the S800 display ON (true) or OFF (false)."""
        state = "ON" if on else "OFF"
        send_command(f"*SET:DISPLAY {state}\r\n")
        return f"Display turned {state}"

    @tool
    def set_format(direction: str) -> str:
        """Set display format: 'LEFT' (normal) or 'RIGHT' (mirrored/reversed)."""
        d = direction.upper()
        if d not in ("LEFT", "RIGHT"):
            return "Error: format must be LEFT or RIGHT"
        send_command(f"*SET:FORMAT {d}\r\n")
        return f"Display format set to {d}"

    @tool
    def set_mode(mode: str) -> str:
        """Set brightness mode: 'DAY' (bright) or 'NIGHT' (dim)."""
        m = mode.upper()
        if m not in ("DAY", "NIGHT"):
            return "Error: mode must be DAY or NIGHT"
        send_command(f"*SET:MODE {m}\r\n")
        return f"Mode set to {m}"

    @tool
    def set_message(text: str) -> str:
        """Set a scrolling message on the S800 display (max ~40 chars)."""
        send_command(f"*SET:MSG {text}\r\n")
        return f"Scroll message sent: {text}"

    @tool
    def press_key(name: str) -> str:
        """Simulate pressing a physical button on the S800 board.
        Valid keys: FUNC, SHIFT, ADD, SAVE, DISP, SPEED, FORMAT, EXT, USER1, USER2"""
        n = name.upper()
        valid = {"FUNC", "SHIFT", "ADD", "SAVE", "DISP",
                 "SPEED", "FORMAT", "EXT", "USER1", "USER2"}
        if n not in valid:
            return f"Error: unknown key '{name}'. Valid: {', '.join(sorted(valid))}"
        send_command(f"*SET:KEY {n}\r\n")
        return f"Key press sent: {n}"

    @tool
    def sync_ntp(server: str = "ntp.aliyun.com") -> str:
        """Sync the S800 clock time from an NTP server.
        Common servers: ntp.aliyun.com, pool.ntp.org, time.windows.com"""
        trigger_ntp(server)
        return f"NTP sync started from {server}. The board time will update shortly."

    @tool
    def set_weather(temperature: int, condition: str) -> str:
        """Manually set the weather on the S800 board.
        temperature: degrees Celsius (e.g., -5 to 45).
        condition: one of SUN, CLD, OVC, RAI, SNO, FOG."""
        c = condition.upper()
        valid = {"SUN", "CLD", "OVC", "RAI", "SNO", "FOG"}
        if c not in valid:
            return f"Error: condition must be one of {', '.join(sorted(valid))}"
        send_command(f"*SET:WEA {temperature} {c}\r\n")
        return f"Weather set: {c} {temperature}°C"

    @tool
    def fetch_weather() -> str:
        """Fetch live Shanghai weather from wttr.in and show it on the S800 board.
        Returns the actual weather condition and temperature."""
        try:
            resp = requests.get(
                "https://wttr.in/Shanghai?format=%C+%t",
                headers={"User-Agent": "S800-Clock/1.0"},
                timeout=5,
            )
            raw = resp.text.strip().strip('"')
            parts = raw.split()
            cond = parts[0].upper() if parts else "SUN"
            temp_str = parts[-1].replace("°C", "").replace("+", "") if len(parts) > 1 else "20"
            temp = int(temp_str) if temp_str.lstrip("-").isdigit() else 20
            c = cond
            if "CLEAR" in c or "FAIR" in c:
                wtype = "SUN"
            elif "SUN" in c:
                wtype = "SUN"
            elif "OVERCAST" in c or "GLOOM" in c:
                wtype = "OVC"
            elif "CLOUD" in c:
                wtype = "CLD"
            elif "RAIN" in c or "DRIZZLE" in c or "SHOWER" in c or "THUNDER" in c:
                wtype = "RAI"
            elif "SNOW" in c or "ICE" in c or "HAIL" in c or "BLIZZARD" in c:
                wtype = "SNO"
            elif "FOG" in c or "MIST" in c or "HAZE" in c:
                wtype = "FOG"
            else:
                wtype = "SUN"
            send_command(f"*SET:WEA {temp} {wtype}\r\n")
            return f"Shanghai weather: {wtype} {temp}°C (raw: {raw})"
        except Exception as e:
            return f"Weather fetch failed: {e}"

    @tool
    def reset_board() -> str:
        """Reset the S800 board to factory defaults."""
        send_command("*RST\r\n")
        return "Board reset command sent. Clock will return to default settings."

    @tool
    def ping_board() -> str:
        """Check the S800 board uptime (sends *PING)."""
        send_command("*PING\r\n")
        return "Ping sent. Check the status bar for board uptime."

    @tool
    def beep(duration_ms: int = 200) -> str:
        """Sound the S800 buzzer. duration_ms: 10-5000 (default 200)."""
        if not (10 <= duration_ms <= 5000):
            return "Error: duration must be 10-5000 ms"
        send_command(f"*SET:BEEP {duration_ms}\r\n")
        return f"Buzzer sounded for {duration_ms}ms"

    # --- GET tools ---
    @tool
    def get_time() -> str:
        """Query the current time from the S800 board. Returns HH:MM:SS."""
        resp = send_and_wait("*GET:TIME\r\n")
        if resp and resp.get('category') == 'OK_TIME':
            return f"Board time: {resp['data']}"
        return "Failed to get time from board (timeout or no response)."

    @tool
    def get_date() -> str:
        """Query the current date from the S800 board. Returns YYYY.MM.DD."""
        resp = send_and_wait("*GET:DATE\r\n")
        if resp and resp.get('category') == 'OK_DATE':
            return f"Board date: {resp['data']}"
        return "Failed to get date from board (timeout or no response)."

    @tool
    def get_alarm() -> str:
        """Query the alarm time set on the S800 board. Returns HH:MM:SS."""
        resp = send_and_wait("*GET:ALARM\r\n")
        if resp and resp.get('category') == 'OK_TIME':
            return f"Alarm time: {resp['data']}"
        return "Failed to get alarm from board (timeout or no response)."

    @tool
    def get_display() -> str:
        """Query whether the S800 display is ON or OFF."""
        resp = send_and_wait("*GET:DISPLAY\r\n")
        if resp and resp.get('category') == 'DISPLAY':
            on = resp['data']
            return f"Display is {'ON' if on else 'OFF'}"
        return "Failed to get display state from board."

    @tool
    def get_format() -> str:
        """Query the display format (LEFT or RIGHT) from the S800 board."""
        resp = send_and_wait("*GET:FORMAT\r\n")
        if resp and resp.get('category') == 'FORMAT':
            return f"Display format: {resp['data']}"
        return "Failed to get format from board."

    return [
        set_time, set_date, set_alarm,
        set_display, set_format, set_mode, set_message, set_weather,
        press_key,
        get_time, get_date, get_alarm, get_display, get_format,
        sync_ntp, fetch_weather,
        reset_board, ping_board, beep,
    ]


class S800Agent:
    """LangGraph ReAct agent for natural language S800 board control."""

    def __init__(self, send_command, send_and_wait=None, trigger_ntp=None, trigger_weather=None):
        api_key = os.environ.get("DEEPSEEK_API_KEY")
        base_url = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
        model_name = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")

        if not api_key:
            raise ValueError(
                "DEEPSEEK_API_KEY not set. Check submission/.env file.")

        self._send_command = send_command
        self._send_and_wait = send_and_wait or (lambda cmd, timeout=3.0: None)
        self._trigger_ntp = trigger_ntp or (lambda s: None)
        self._trigger_weather = trigger_weather or (lambda: None)

        self._llm = ChatOpenAI(
            model=model_name,
            openai_api_key=api_key,
            openai_api_base=base_url,
            temperature=0.3,
            max_tokens=1024,
        )

        tools = _make_tools(
            self._send_command,
            self._send_and_wait,
            self._trigger_ntp,
            self._trigger_weather,
        )

        self._agent = create_react_agent(
            self._llm, tools, prompt=SYSTEM_PROMPT
        )

    def query(self, text: str) -> str:
        """Run a natural language query. Returns the agent's text response."""
        result = self._agent.invoke(
            {"messages": [{"role": "user", "content": text}]}
        )
        messages = result.get("messages", [])
        for msg in reversed(messages):
            if hasattr(msg, "content") and msg.type == "ai" and msg.content:
                return msg.content
        return "Sorry, I couldn't process that request."

    def query_with_trace(self, text: str):
        """Run a query and return the full trace: (success, trace_list).

        trace_list is [(kind, detail), ...] where:
          kind = 'thinking'   → detail = str (LLM reasoning before a tool call)
          kind = 'tool_call'  → detail = (tool_name, args_dict)
          kind = 'tool_result' → detail = (tool_name, result_str)
          kind = 'response'   → detail = str (final answer)

        The last trace entry is always ('response', ...).
        """
        result = self._agent.invoke(
            {"messages": [{"role": "user", "content": text}]}
        )
        messages = result.get("messages", [])
        trace = []
        final_text = "Sorry, I couldn't process that request."

        for msg in messages:
            if msg.type == "ai":
                tc_list = getattr(msg, "tool_calls", None)
                content = (getattr(msg, "content", "") or "").strip()

                if tc_list:
                    if content:
                        trace.append(("thinking", content))
                    for tc in tc_list:
                        trace.append((
                            "tool_call",
                            (tc.get("name", "?"), tc.get("args", {}))
                        ))
                elif content:
                    final_text = content

            elif msg.type == "tool":
                name = getattr(msg, "name", "?")
                content = getattr(msg, "content", "")
                trace.append(("tool_result", (name, str(content))))

        trace.append(("response", final_text))
        return trace

    def query_stream_trace(self, text: str):
        """Stream a query, yielding (kind, detail) trace entries as they happen.

        Uses LangGraph stream_mode='messages' for per-message yields.
        """
        final_text = "Sorry, I couldn't process that request."
        seen_tool_ids = set()
        for msg, metadata in self._agent.stream(
            {"messages": [{"role": "user", "content": text}]},
            stream_mode="messages",
        ):
            if msg.type == "ai":
                tc_list = getattr(msg, "tool_calls", None)
                content = (getattr(msg, "content", "") or "").strip()
                if tc_list and len(tc_list) > 0:
                    if content:
                        yield ("thinking", content)
                    for tc in tc_list:
                        yield ("tool_call", (
                            tc.get("name", "?"),
                            tc.get("args", {}),
                        ))
                elif content:
                    final_text = content
            elif msg.type == "tool":
                tool_call_id = getattr(msg, "tool_call_id", "")
                if tool_call_id and tool_call_id not in seen_tool_ids:
                    seen_tool_ids.add(tool_call_id)
                    yield ("tool_result", (
                        getattr(msg, "name", "?"),
                        str(getattr(msg, "content", "")),
                    ))
        yield ("response", final_text)

    def query_stream(self, text: str):
        """Run a query and yield message chunks (for streaming UI)."""
        for event in self._agent.stream(
            {"messages": [{"role": "user", "content": text}]},
            stream_mode="values",
        ):
            messages = event.get("messages", [])
            if messages:
                last = messages[-1]
                if hasattr(last, "content") and last.content:
                    yield {"type": last.type, "content": last.content}
