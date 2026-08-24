#!/usr/bin/env python3

import curses
import subprocess
import time
import os
import signal
import sys

# ============================================================
# AI LAB COMMAND CENTER
# Live NVIDIA GPU / SSH / Jupyter Monitor
#
# RUN THIS ON YOUR WORKSTATION
#
# Server:
#   Set AI_LAB_SERVER_USER and AI_LAB_SERVER_HOST before running.
# ============================================================

SERVER_USER = os.getenv("AI_LAB_SERVER_USER", "root").strip() or "root"
SERVER_HOST = os.getenv("AI_LAB_SERVER_HOST", "").strip()

REFRESH_SECONDS = 2

SSH_SOCKET_DIR = os.path.expanduser("~/.ssh/ai-lab-monitor")
os.makedirs(SSH_SOCKET_DIR, mode=0o700, exist_ok=True)

SSH_SOCKET = os.path.join(
    SSH_SOCKET_DIR,
    "control-%r@%h:%p"
)

SSH_BASE = [
    "ssh",
    "-o", "ControlMaster=auto",
    "-o", "ControlPersist=300",
    "-o", f"ControlPath={SSH_SOCKET}",
    "-o", "ConnectTimeout=5",
    "-o", "ServerAliveInterval=10",
    "-o", "ServerAliveCountMax=3",
    f"{SERVER_USER}@{SERVER_HOST}"
]


# ============================================================
# REMOTE MONITOR SCRIPT
# ============================================================

REMOTE_SCRIPT = r'''
HOST=$(hostname)

# ============================================================
# GPU
# ============================================================

GPU=$(nvidia-smi \
    --query-gpu=name,utilization.gpu,memory.total,memory.used,memory.free,temperature.gpu,power.draw,power.limit \
    --format=csv,noheader,nounits 2>/dev/null | head -1)

if [ -n "$GPU" ]; then

    GPU_NAME=$(echo "$GPU" | cut -d',' -f1 | xargs)
    GPU_UTIL=$(echo "$GPU" | cut -d',' -f2 | xargs)
    GPU_TOTAL=$(echo "$GPU" | cut -d',' -f3 | xargs)
    GPU_USED=$(echo "$GPU" | cut -d',' -f4 | xargs)
    GPU_FREE=$(echo "$GPU" | cut -d',' -f5 | xargs)
    GPU_TEMP=$(echo "$GPU" | cut -d',' -f6 | xargs)
    GPU_POWER=$(echo "$GPU" | cut -d',' -f7 | xargs)
    GPU_LIMIT=$(echo "$GPU" | cut -d',' -f8 | xargs)

else

    GPU_NAME="N/A"
    GPU_UTIL=0
    GPU_TOTAL=0
    GPU_USED=0
    GPU_FREE=0
    GPU_TEMP=0
    GPU_POWER=0
    GPU_LIMIT=0

fi

echo "META|$HOST|$GPU_NAME|$GPU_UTIL|$GPU_TOTAL|$GPU_USED|$GPU_FREE|$GPU_TEMP|$GPU_POWER|$GPU_LIMIT"


# ============================================================
# SSH USERS
# ============================================================

who 2>/dev/null |
while read -r USER TTY LOGIN IDLE REST
do

    [ -z "$USER" ] && continue

    SOURCE=$(echo "$REST" | sed -n 's/.*(\(.*\)).*/\1/p')

    [ -z "$SOURCE" ] && SOURCE="local"

    echo "SSH|$USER|$TTY|$LOGIN|$IDLE|$SOURCE"

done


# ============================================================
# GPU PROCESSES
# ============================================================

nvidia-smi \
    --query-compute-apps=pid,process_name,used_memory \
    --format=csv,noheader,nounits 2>/dev/null |
while IFS=',' read -r PID PROCESS VRAM
do

    PID=$(echo "$PID" | xargs)
    PROCESS=$(echo "$PROCESS" | xargs)
    VRAM=$(echo "$VRAM" | xargs)

    [ -z "$PID" ] && continue

    USER=$(ps -o user= -p "$PID" 2>/dev/null | xargs)
    CPU=$(ps -o %cpu= -p "$PID" 2>/dev/null | xargs)
    RAM=$(ps -o %mem= -p "$PID" 2>/dev/null | xargs)
    ELAPSED=$(ps -o etime= -p "$PID" 2>/dev/null | xargs)

    [ -z "$USER" ] && USER="unknown"
    [ -z "$CPU" ] && CPU="0"
    [ -z "$RAM" ] && RAM="0"

    echo "GPU|$USER|$PID|$PROCESS|$VRAM|$CPU|$RAM|$ELAPSED"

done


# ============================================================
# JUPYTER / IPYKERNEL
# ============================================================

ps -eo user=,pid=,etime=,args= 2>/dev/null |
grep -E 'jupyter-lab|jupyter-notebook|jupyter server|ipykernel_launcher|jupyter-kernel' |
grep -vE 'grep|gpu-dashboard|gpu-dashboard.py' |
while read -r USER PID ELAPSED REST
do

    [ -z "$USER" ] && continue

    echo "JUPYTER|$USER|$PID|$ELAPSED"

done


# ============================================================
# ACTIVE USER LIST
# SSH + JUPYTER + GPU
# ============================================================

USERS=$(
{
    who 2>/dev/null | awk '{print $1}'

    nvidia-smi \
        --query-compute-apps=pid \
        --format=csv,noheader,nounits 2>/dev/null |
    while read -r PID
    do
        ps -o user= -p "$PID" 2>/dev/null
    done

    ps -eo user=,args= 2>/dev/null |
    grep -E 'jupyter-lab|jupyter-notebook|jupyter server|ipykernel_launcher|jupyter-kernel' |
    grep -vE 'grep|gpu-dashboard|gpu-dashboard.py' |
    awk '{print $1}'

} | sed '/^$/d' | sort -u
)

for USER in $USERS
do

    CPU=$(ps -u "$USER" -o %cpu= 2>/dev/null |
        awk '{sum += $1} END {printf "%.1f", sum+0}')

    RAM_KB=$(ps -u "$USER" -o rss= 2>/dev/null |
        awk '{sum += $1} END {printf "%.0f", sum+0}')

    RAM_MB=$(awk -v x="$RAM_KB" \
        'BEGIN {printf "%.0f", x/1024}')

    echo "USER|$USER|$CPU|$RAM_MB"

done


# ============================================================
# SYSTEM RAM
# ============================================================

MEM_TOTAL=$(free -m | awk '/^Mem:/ {print $2}')
MEM_USED=$(free -m | awk '/^Mem:/ {print $3}')

echo "MEM|$MEM_TOTAL|$MEM_USED"


# ============================================================
# SYSTEM
# ============================================================

LOAD=$(awk '{print $1" "$2" "$3}' /proc/loadavg)

UPTIME=$(uptime -p 2>/dev/null)

echo "SYSTEM|$LOAD|$UPTIME"
'''


# ============================================================
# SSH CONNECTION
# ============================================================

def ssh_command(command):
    try:
        result = subprocess.run(
            SSH_BASE + ["bash", "-s"],
            input=command,
            text=True,
            capture_output=True,
            timeout=12
        )

        if result.returncode != 0:
            return None

        return result.stdout

    except Exception:
        return None


# ============================================================
# INITIALIZE SSH MASTER
# ============================================================

def initialize_ssh():

    try:

        result = subprocess.run(
            SSH_BASE + ["echo", "CONNECTED"],
            text=True,
            capture_output=True,
            timeout=8
        )

        return result.returncode == 0

    except Exception:

        return False


# ============================================================
# PARSE DATA
# ============================================================

def parse_data(raw):

    data = {
        "meta": {},
        "ssh": [],
        "gpu": [],
        "jupyter": [],
        "users": {},
        "mem": {},
        "system": {}
    }

    if not raw:
        return data

    for line in raw.splitlines():

        if not line.strip():
            continue

        parts = line.split("|")

        kind = parts[0]

        try:

            if kind == "META":

                data["meta"] = {
                    "host": parts[1],
                    "gpu_name": parts[2],
                    "gpu_util": float(parts[3] or 0),
                    "gpu_total": float(parts[4] or 0),
                    "gpu_used": float(parts[5] or 0),
                    "gpu_free": float(parts[6] or 0),
                    "temp": float(parts[7] or 0),
                    "power": float(parts[8] or 0),
                    "power_limit": float(parts[9] or 0)
                }

            elif kind == "SSH":

                data["ssh"].append({
                    "user": parts[1],
                    "tty": parts[2],
                    "login": parts[3],
                    "idle": parts[4],
                    "source": parts[5]
                })

            elif kind == "GPU":

                data["gpu"].append({
                    "user": parts[1],
                    "pid": parts[2],
                    "process": parts[3],
                    "vram": float(parts[4] or 0),
                    "cpu": float(parts[5] or 0),
                    "ram": float(parts[6] or 0),
                    "elapsed": parts[7] if len(parts) > 7 else ""
                })

            elif kind == "JUPYTER":

                data["jupyter"].append({
                    "user": parts[1],
                    "pid": parts[2],
                    "elapsed": parts[3]
                })

            elif kind == "USER":

                data["users"][parts[1]] = {
                    "cpu": float(parts[2] or 0),
                    "ram": float(parts[3] or 0)
                }

            elif kind == "MEM":

                data["mem"] = {
                    "total": float(parts[1] or 0),
                    "used": float(parts[2] or 0)
                }

            elif kind == "SYSTEM":

                data["system"] = {
                    "load": parts[1],
                    "uptime": parts[2]
                }

        except (ValueError, IndexError):
            continue

    return data


# ============================================================
# UNIQUE USER LIST
# ============================================================

def live_users(data):

    users = set()

    for item in data["ssh"]:
        users.add(item["user"])

    for item in data["gpu"]:
        users.add(item["user"])

    for item in data["jupyter"]:
        users.add(item["user"])

    return sorted(users)


# ============================================================
# USER STATUS
# ============================================================

def user_info(username, data):

    ssh = any(
        x["user"] == username
        for x in data["ssh"]
    )

    jupyter = any(
        x["user"] == username
        for x in data["jupyter"]
    )

    gpu_processes = [
        x for x in data["gpu"]
        if x["user"] == username
    ]

    gpu_vram = sum(
        x["vram"] for x in gpu_processes
    )

    user = data["users"].get(
        username,
        {"cpu": 0, "ram": 0}
    )

    return {
        "ssh": ssh,
        "jupyter": jupyter,
        "gpu": bool(gpu_processes),
        "gpu_vram": gpu_vram,
        "cpu": user["cpu"],
        "ram": user["ram"]
    }


# ============================================================
# COLOR HELPERS
# ============================================================

def init_colors():

    curses.start_color()

    try:
        curses.use_default_colors()
    except Exception:
        pass

    curses.init_pair(1, curses.COLOR_CYAN, -1)
    curses.init_pair(2, curses.COLOR_GREEN, -1)
    curses.init_pair(3, curses.COLOR_YELLOW, -1)
    curses.init_pair(4, curses.COLOR_RED, -1)
    curses.init_pair(5, curses.COLOR_MAGENTA, -1)
    curses.init_pair(6, curses.COLOR_WHITE, -1)
    curses.init_pair(7, curses.COLOR_BLUE, -1)


def color_for_percent(value):

    if value >= 90:
        return curses.color_pair(4) | curses.A_BOLD

    if value >= 70:
        return curses.color_pair(3) | curses.A_BOLD

    if value >= 30:
        return curses.color_pair(2) | curses.A_BOLD

    return curses.color_pair(1) | curses.A_BOLD


# ============================================================
# DRAW HELPERS
# ============================================================

def safe_add(stdscr, y, x, text, attr=0):

    try:

        height, width = stdscr.getmaxyx()

        if y < 0 or y >= height:
            return

        if x >= width:
            return

        available = width - x - 1

        if available <= 0:
            return

        stdscr.addstr(
            y,
            x,
            str(text)[:available],
            attr
        )

    except curses.error:
        pass


def draw_bar(stdscr, y, x, value, maximum, width, attr):

    if maximum <= 0:
        maximum = 100

    value = max(0, min(value, maximum))

    filled = int(
        (value / maximum) * width
    )

    text = (
        "█" * filled +
        "░" * (width - filled)
    )

    safe_add(
        stdscr,
        y,
        x,
        text,
        attr
    )


def human_gb(mib):

    return mib / 1024


# ============================================================
# MAIN DASHBOARD
# ============================================================

def dashboard(stdscr):

    curses.curs_set(0)
    stdscr.nodelay(True)
    stdscr.timeout(100)

    init_colors()

    # Prevent terminal blinking
    try:
        curses.noqiflush()
    except Exception:
        pass

    connected = initialize_ssh()

    data = {
        "meta": {},
        "ssh": [],
        "gpu": [],
        "jupyter": [],
        "users": {},
        "mem": {},
        "system": {}
    }

    last_update = 0
    last_error = ""

    while True:

        # ====================================================
        # KEYBOARD
        # ====================================================

        try:

            key = stdscr.getch()

            if key in (
                ord("q"),
                ord("Q"),
                27
            ):
                break

        except Exception:
            pass

        # ====================================================
        # UPDATE DATA
        # ====================================================

        now = time.time()

        if now - last_update >= REFRESH_SECONDS:

            if not connected:
                connected = initialize_ssh()

            if connected:

                raw = ssh_command(
                    REMOTE_SCRIPT
                )

                if raw is not None:

                    data = parse_data(raw)
                    last_error = ""
                    connected = True

                else:

                    connected = False
                    last_error = "Connection lost"

            last_update = now

        # ====================================================
        # SCREEN SIZE
        # ====================================================

        height, width = stdscr.getmaxyx()

        # Minimum terminal size
        if width < 90 or height < 25:

            stdscr.erase()

            safe_add(
                stdscr,
                1,
                2,
                "Terminal too small.",
                curses.color_pair(3) | curses.A_BOLD
            )

            safe_add(
                stdscr,
                3,
                2,
                f"Current: {width}x{height}   Required: 90x25",
                curses.color_pair(6)
            )

            safe_add(
                stdscr,
                5,
                2,
                "Resize the terminal window.",
                curses.color_pair(1)
            )

            stdscr.noutrefresh()
            curses.doupdate()

            time.sleep(0.1)
            continue

        # ====================================================
        # DRAW FRAME
        # ====================================================

        stdscr.erase()

        # ----------------------------------------------------
        # HEADER
        # ----------------------------------------------------

        meta = data["meta"]

        host = meta.get(
            "host",
            SERVER_HOST
        )

        gpu_name = meta.get(
            "gpu_name",
            "NVIDIA GPU"
        )

        gpu_util = meta.get(
            "gpu_util",
            0
        )

        gpu_total = meta.get(
            "gpu_total",
            0
        )

        gpu_used = meta.get(
            "gpu_used",
            0
        )

        temp = meta.get(
            "temp",
            0
        )

        power = meta.get(
            "power",
            0
        )

        power_limit = meta.get(
            "power_limit",
            0
        )

        live = live_users(data)

        live_count = len(live)

        gpu_users = len(
            set(
                x["user"]
                for x in data["gpu"]
            )
        )

        jupyter_users = len(
            set(
                x["user"]
                for x in data["jupyter"]
            )
        )

        # ----------------------------------------------------
        # TOP BORDER
        # ----------------------------------------------------

        safe_add(
            stdscr,
            0,
            0,
            "╭" + "─" * (width - 2) + "╮",
            curses.color_pair(1)
        )

        title = "◉  AI LAB COMMAND CENTER"

        safe_add(
            stdscr,
            1,
            3,
            title,
            curses.color_pair(1) | curses.A_BOLD
        )

        status_text = (
            "● ONLINE"
            if connected
            else "● OFFLINE"
        )

        status_attr = (
            curses.color_pair(2) | curses.A_BOLD
            if connected
            else curses.color_pair(4) | curses.A_BOLD
        )

        safe_add(
            stdscr,
            1,
            width - 20,
            status_text,
            status_attr
        )

        safe_add(
            stdscr,
            2,
            3,
            f"{host}  •  {gpu_name}",
            curses.color_pair(6) | curses.A_BOLD
        )

        safe_add(
            stdscr,
            3,
            0,
            "├" + "─" * (width - 2) + "┤",
            curses.color_pair(7)
        )

        # ----------------------------------------------------
        # GPU METRICS
        # ----------------------------------------------------

        safe_add(
            stdscr,
            4,
            3,
            "GPU",
            curses.color_pair(5) | curses.A_BOLD
        )

        safe_add(
            stdscr,
            5,
            3,
            f"UTIL   {gpu_util:5.1f}%",
            color_for_percent(gpu_util)
        )

        draw_bar(
            stdscr,
            5,
            18,
            gpu_util,
            100,
            min(35, width - 45),
            color_for_percent(gpu_util)
        )

        vram_percent = (
            (gpu_used / gpu_total) * 100
            if gpu_total > 0
            else 0
        )

        safe_add(
            stdscr,
            6,
            3,
            f"VRAM   {human_gb(gpu_used):5.1f} / "
            f"{human_gb(gpu_total):5.1f} GB",
            curses.color_pair(1) | curses.A_BOLD
        )

        draw_bar(
            stdscr,
            6,
            32,
            vram_percent,
            100,
            min(25, width - 60),
            color_for_percent(vram_percent)
        )

        safe_add(
            stdscr,
            7,
            3,
            f"TEMP   {temp:4.0f}°C",
            curses.color_pair(3) | curses.A_BOLD
        )

        safe_add(
            stdscr,
            7,
            20,
            f"POWER   {power:5.0f} / "
            f"{power_limit:5.0f} W",
            curses.color_pair(6)
        )

        # ----------------------------------------------------
        # LIVE COUNTERS
        # ----------------------------------------------------

        safe_add(
            stdscr,
            9,
            0,
            "├" + "─" * (width - 2) + "┤",
            curses.color_pair(7)
        )

        safe_add(
            stdscr,
            10,
            3,
            f"● LIVE USERS  {live_count}",
            curses.color_pair(2) | curses.A_BOLD
        )

        safe_add(
            stdscr,
            10,
            25,
            f"GPU USERS  {gpu_users}",
            curses.color_pair(1) | curses.A_BOLD
        )

        safe_add(
            stdscr,
            10,
            45,
            f"JUPYTER  {jupyter_users}",
            curses.color_pair(5) | curses.A_BOLD
        )

        # ----------------------------------------------------
        # LIVE USER TABLE
        # ----------------------------------------------------

        safe_add(
            stdscr,
            12,
            3,
            "LIVE USERS",
            curses.color_pair(1) | curses.A_BOLD
        )

        safe_add(
            stdscr,
            13,
            3,
            "USER",
            curses.color_pair(6) | curses.A_BOLD
        )

        safe_add(
            stdscr,
            13,
            20,
            "SESSION",
            curses.color_pair(6) | curses.A_BOLD
        )

        safe_add(
            stdscr,
            13,
            32,
            "GPU",
            curses.color_pair(6) | curses.A_BOLD
        )

        safe_add(
            stdscr,
            13,
            44,
            "VRAM",
            curses.color_pair(6) | curses.A_BOLD
        )

        safe_add(
            stdscr,
            13,
            59,
            "CPU",
            curses.color_pair(6) | curses.A_BOLD
        )

        safe_add(
            stdscr,
            13,
            69,
            "RAM",
            curses.color_pair(6) | curses.A_BOLD
        )

        safe_add(
            stdscr,
            14,
            3,
            "─" * min(80, width - 6),
            curses.color_pair(7)
        )

        row = 15

        if not live:

            safe_add(
                stdscr,
                row,
                3,
                "No active users",
                curses.color_pair(6)
            )

            row += 2

        else:

            for username in live:

                if row >= height - 8:
                    break

                info = user_info(
                    username,
                    data
                )

                # Admin label
                display_name = (
                    "ADMIN (root)"
                    if username == "root"
                    else username
                )

                # Session
                if info["jupyter"]:
                    session = "JUPYTER"
                    session_attr = (
                        curses.color_pair(5) |
                        curses.A_BOLD
                    )

                elif info["ssh"]:
                    session = "SSH"
                    session_attr = (
                        curses.color_pair(1) |
                        curses.A_BOLD
                    )

                else:
                    session = "GPU"
                    session_attr = (
                        curses.color_pair(2) |
                        curses.A_BOLD
                    )

                safe_add(
                    stdscr,
                    row,
                    3,
                    display_name[:15],
                    curses.color_pair(6) | curses.A_BOLD
                )

                safe_add(
                    stdscr,
                    row,
                    20,
                    session,
                    session_attr
                )

                # GPU indicator
                if info["gpu"]:
                    gpu_text = "● ACTIVE"
                    gpu_attr = (
                        curses.color_pair(2) |
                        curses.A_BOLD
                    )
                else:
                    gpu_text = "—"
                    gpu_attr = curses.color_pair(6)

                safe_add(
                    stdscr,
                    row,
                    32,
                    gpu_text,
                    gpu_attr
                )

                # VRAM
                if info["gpu_vram"] > 0:

                    safe_add(
                        stdscr,
                        row,
                        44,
                        f"{human_gb(info['gpu_vram']):.1f} GB",
                        curses.color_pair(1) |
                        curses.A_BOLD
                    )

                else:

                    safe_add(
                        stdscr,
                        row,
                        44,
                        "—",
                        curses.color_pair(6)
                    )

                # CPU
                cpu_attr = (
                    color_for_percent(
                        min(info["cpu"], 100)
                    )
                )

                safe_add(
                    stdscr,
                    row,
                    59,
                    f"{info['cpu']:.1f}%",
                    cpu_attr
                )

                # RAM
                safe_add(
                    stdscr,
                    row,
                    69,
                    f"{info['ram']:.0f} MB",
                    curses.color_pair(6)
                )

                row += 1

        # ----------------------------------------------------
        # GPU PROCESSES
        # ----------------------------------------------------

        if data["gpu"] and row < height - 7:

            row += 1

            safe_add(
                stdscr,
                row,
                3,
                "GPU PROCESSES",
                curses.color_pair(2) | curses.A_BOLD
            )

            row += 1

            safe_add(
                stdscr,
                row,
                3,
                "USER",
                curses.color_pair(6) | curses.A_BOLD
            )

            safe_add(
                stdscr,
                row,
                18,
                "PID",
                curses.color_pair(6) | curses.A_BOLD
            )

            safe_add(
                stdscr,
                row,
                28,
                "PROCESS",
                curses.color_pair(6) | curses.A_BOLD
            )

            safe_add(
                stdscr,
                row,
                53,
                "VRAM",
                curses.color_pair(6) | curses.A_BOLD
            )

            safe_add(
                stdscr,
                row,
                66,
                "CPU",
                curses.color_pair(6) | curses.A_BOLD
            )

            row += 1

            for proc in data["gpu"]:

                if row >= height - 5:
                    break

                process_name = proc["process"]

                if len(process_name) > 22:
                    process_name = (
                        process_name[:19] + "..."
                    )

                safe_add(
                    stdscr,
                    row,
                    3,
                    proc["user"][:14],
                    curses.color_pair(6)
                )

                safe_add(
                    stdscr,
                    row,
                    18,
                    proc["pid"],
                    curses.color_pair(6)
                )

                safe_add(
                    stdscr,
                    row,
                    28,
                    process_name,
                    curses.color_pair(6)
                )

                safe_add(
                    stdscr,
                    row,
                    53,
                    f"{human_gb(proc['vram']):.1f} GB",
                    curses.color_pair(1) |
                    curses.A_BOLD
                )

                safe_add(
                    stdscr,
                    row,
                    66,
                    f"{proc['cpu']:.1f}%",
                    color_for_percent(
                        min(proc["cpu"], 100)
                    )
                )

                row += 1

        # ----------------------------------------------------
        # FOOTER
        # ----------------------------------------------------

        footer_y = height - 3

        safe_add(
            stdscr,
            footer_y,
            0,
            "├" + "─" * (width - 2) + "┤",
            curses.color_pair(7)
        )

        load = data["system"].get(
            "load",
            "N/A"
        )

        uptime = data["system"].get(
            "uptime",
            "N/A"
        )

        safe_add(
            stdscr,
            footer_y + 1,
            3,
            f"LOAD {load}",
            curses.color_pair(6)
        )

        safe_add(
            stdscr,
            footer_y + 1,
            25,
            f"UPTIME {uptime}",
            curses.color_pair(6)
        )

        if last_error:

            safe_add(
                stdscr,
                footer_y + 1,
                max(45, width - 35),
                last_error,
                curses.color_pair(4) |
                curses.A_BOLD
            )

        safe_add(
            stdscr,
            footer_y + 2,
            3,
            f"● LIVE   Updated {time.strftime('%H:%M:%S')}   "
            f"Refresh {REFRESH_SECONDS}s   |   Q = Exit",
            curses.color_pair(2)
        )

        # ====================================================
        # DIFFERENTIAL UPDATE
        #
        # curses compares old/new screen and only changes
        # what actually changed.
        #
        # This is the key to avoiding flicker.
        # ====================================================

        stdscr.noutrefresh()
        curses.doupdate()

        time.sleep(0.05)


# ============================================================
# START
# ============================================================

def main():

    if not SERVER_HOST:
        print("Configuration required: set AI_LAB_SERVER_HOST before running.")
        print("Example: export AI_LAB_SERVER_HOST=YOUR_SERVER_HOST")
        return

    try:

        curses.wrapper(
            dashboard
        )

    except KeyboardInterrupt:

        pass

    finally:

        try:

            subprocess.run(
                SSH_BASE + ["-O", "exit"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3
            )

        except Exception:

            pass


if __name__ == "__main__":
    main()
