#!/usr/bin/env python3

import curses
import datetime
import json
import os
import secrets
import string
import subprocess
import time
from pathlib import Path
import re


# ============================================================
# AI LAB USER MANAGER
# ============================================================

SERVER_USER = os.getenv("AI_LAB_SERVER_USER", "root").strip() or "root"
SERVER_HOST = os.getenv("AI_LAB_SERVER_HOST", "").strip()

REMOTE_DIR = "/etc/ai-lab-user-manager"
REMOTE_DB = REMOTE_DIR + "/users.json"

REFRESH_SECONDS = 3

# Only users whose home starts with this path are managed.
MANAGED_HOME = "/scratch/home/"

USERNAME_RE = re.compile(
    r"^[a-z_][a-z0-9_-]{0,31}$"
)


# ============================================================
# SSH CONTROL SOCKET
# ============================================================

SSH_DIR = (
    Path.home()
    / ".ssh"
    / "ai-lab-user-manager"
)

SSH_DIR.mkdir(
    parents=True,
    exist_ok=True
)

try:
    SSH_DIR.chmod(0o700)
except Exception:
    pass


SSH_SOCKET = str(
    SSH_DIR /
    "control-%r@%h:%p"
)


SSH_BASE = [
    "ssh",

    "-o",
    "ControlMaster=auto",

    "-o",
    "ControlPersist=300",

    "-o",
    f"ControlPath={SSH_SOCKET}",

    "-o",
    "ConnectTimeout=6",

    "-o",
    "ServerAliveInterval=10",

    "-o",
    "ServerAliveCountMax=3",

    f"{SERVER_USER}@{SERVER_HOST}"
]


# ============================================================
# REMOTE COMMAND
# ============================================================

def remote_run(
    script,
    timeout=30
):

    try:

        result = subprocess.run(
            SSH_BASE + [
                "bash",
                "-s"
            ],
            input=script,
            text=True,
            capture_output=True,
            timeout=timeout
        )

        return (
            result.returncode,
            result.stdout,
            result.stderr
        )

    except Exception as exc:

        return (
            255,
            "",
            str(exc)
        )


# ============================================================
# SHELL QUOTE
# ============================================================

def shell_quote(value):

    return (
        "'"
        + str(value).replace(
            "'",
            "'\"'\"'"
        )
        + "'"
    )


# ============================================================
# PASSWORD GENERATOR
# ============================================================

def generate_password():

    special = "@#%+=_-!"

    alphabet = (
        string.ascii_letters
        + string.digits
        + special
    )

    password = [
        secrets.choice(
            string.ascii_lowercase
        ),
        secrets.choice(
            string.ascii_uppercase
        ),
        secrets.choice(
            string.digits
        ),
        secrets.choice(
            special
        )
    ]

    for _ in range(12):

        password.append(
            secrets.choice(
                alphabet
            )
        )

    secrets.SystemRandom().shuffle(
        password
    )

    return "".join(password)


# ============================================================
# INITIALIZE SERVER
# ============================================================

def initialize_server():

    script = """
set -e

install -d -m 700 __REMOTE_DIR__

if [ ! -f __REMOTE_DB__ ]; then
    printf '{}\\n' > __REMOTE_DB__
fi

chmod 600 __REMOTE_DB__
"""

    script = script.replace(
        "__REMOTE_DIR__",
        REMOTE_DIR
    )

    script = script.replace(
        "__REMOTE_DB__",
        REMOTE_DB
    )

    return remote_run(
        script
    )


# ============================================================
# FETCH USERS
# ============================================================

def fetch_users():

    script = """
set -e

install -d -m 700 __REMOTE_DIR__

if [ ! -f __REMOTE_DB__ ]; then
    printf '{}\\n' > __REMOTE_DB__
fi

chmod 600 __REMOTE_DB__

python3 - <<'PY'
import json
import os
import subprocess
import datetime

DB = "__REMOTE_DB__"
MANAGED_HOME = "/scratch/home/"

try:

    with open(DB, "r") as f:
        metadata = json.load(f)

except Exception:

    metadata = {}


today = datetime.date.today()

users = []

metadata_changed = False


# ============================================================
# READ /etc/passwd
# ============================================================

try:

    passwd_output = subprocess.check_output(
        ["getent", "passwd"],
        text=True
    )

except Exception:

    passwd_output = ""


for line in passwd_output.splitlines():

    parts = line.split(":")

    if len(parts) < 7:
        continue


    username = parts[0]
    uid = parts[2]
    gid = parts[3]
    gecos = parts[4]
    home = parts[5]
    shell = parts[6]


    # --------------------------------------------------------
    # ONLY /scratch/home USERS
    # --------------------------------------------------------

    if not home.startswith(
        MANAGED_HOME
    ):
        continue


    if home == MANAGED_HOME:
        continue


    relative = home[
        len(MANAGED_HOME):
    ]


    # Prevent nested paths.
    if "/" in relative:
        continue


    # --------------------------------------------------------
    # METADATA
    # --------------------------------------------------------

    record = metadata.get(
        username
    )


    if not isinstance(
        record,
        dict
    ):

        record = {}

        metadata[username] = record

        metadata_changed = True


    # --------------------------------------------------------
    # NAME
    # --------------------------------------------------------

    if "name" not in record:

        name = (
            gecos.split(",")[0].strip()
        )

        record["name"] = name

        metadata_changed = True


    # --------------------------------------------------------
    # FIRST SEEN
    # --------------------------------------------------------

    if "first_seen" not in record:

        record["first_seen"] = (
            str(today)
        )

        metadata_changed = True


    # --------------------------------------------------------
    # EXISTING USER DATE
    #
    # Linux passwd itself does not normally contain exact
    # account creation date.
    # Try filesystem birth time, then mtime.
    # --------------------------------------------------------

    if (
        "existing_date"
        not in record
    ):

        existing_date = None


        try:

            result = subprocess.run(
                [
                    "stat",
                    "-c",
                    "%w",
                    home
                ],
                text=True,
                capture_output=True
            )

            value = (
                result.stdout.strip()
            )

            if (
                value
                and value != "-"
                and len(value) >= 10
            ):

                existing_date = (
                    value[:10]
                )

        except Exception:
            pass


        if not existing_date:

            try:

                result = subprocess.run(
                    [
                        "stat",
                        "-c",
                        "%y",
                        home
                    ],
                    text=True,
                    capture_output=True
                )

                value = (
                    result.stdout.strip()
                )

                if value:

                    existing_date = (
                        value[:10]
                    )

            except Exception:
                pass


        record[
            "existing_date"
        ] = existing_date

        metadata_changed = True


    # --------------------------------------------------------
    # READ SHADOW
    # --------------------------------------------------------

    shadow_password = ""
    expire_days = ""


    try:

        shadow_line = subprocess.check_output(
            [
                "getent",
                "shadow",
                username
            ],
            text=True
        ).strip()


        shadow_parts = shadow_line.split(":")


        if len(shadow_parts) >= 8:

            shadow_password = (
                shadow_parts[1]
            )

            expire_days = (
                shadow_parts[7]
            )

    except Exception:
        pass


    # --------------------------------------------------------
    # LOCK STATUS
    # --------------------------------------------------------

    locked = (
        shadow_password.startswith("!")
        or
        shadow_password.startswith("*")
    )


    # --------------------------------------------------------
    # EXPIRY DATE
    # --------------------------------------------------------

    expires_at = None


    if expire_days:

        try:

            expire_value = int(
                expire_days
            )

            expires_at = str(
                datetime.date(
                    1970,
                    1,
                    1
                )
                +
                datetime.timedelta(
                    days=expire_value
                )
            )

        except Exception:

            expires_at = None


    # --------------------------------------------------------
    # STATUS
    # --------------------------------------------------------

    status = "ACTIVE"


    if locked:

        status = "LOCKED"


    if expires_at:

        try:

            expiry_date = (
                datetime.date.fromisoformat(
                    expires_at
                )
            )

            if expiry_date < today:

                status = "EXPIRED"

        except Exception:
            pass


    # --------------------------------------------------------
    # DAYS
    # --------------------------------------------------------

    days = record.get(
        "days"
    )


    # --------------------------------------------------------
    # USER OBJECT
    # --------------------------------------------------------

    users.append({

        "user": username,

        "uid": uid,

        "gid": gid,

        "name": record.get(
            "name",
            ""
        ),

        "home": home,

        "shell": shell,

        "created_at": record.get(
            "created_at"
        ),

        "existing_date": record.get(
            "existing_date"
        ),

        "first_seen": record.get(
            "first_seen"
        ),

        "days": days,

        "expires_at": expires_at,

        "status": status

    })


# ============================================================
# SAVE METADATA
# ============================================================

if metadata_changed:

    temporary = (
        DB + ".tmp"
    )


    with open(
        temporary,
        "w"
    ) as f:

        json.dump(
            metadata,
            f,
            indent=2,
            sort_keys=True
        )


    os.chmod(
        temporary,
        0o600
    )


    os.replace(
        temporary,
        DB
    )


print(
    json.dumps(
        users
    )
)

PY
"""

    script = script.replace(
        "__REMOTE_DIR__",
        REMOTE_DIR
    )

    script = script.replace(
        "__REMOTE_DB__",
        REMOTE_DB
    )

    rc, output, error = remote_run(
        script,
        timeout=30
    )


    if rc != 0:

        return (
            None,
            error.strip()
            or
            "Unable to read users."
        )


    try:

        users = json.loads(
            output.strip()
        )

        users.sort(
            key=lambda item:
            item.get(
                "user",
                ""
            ).lower()
        )

        return (
            users,
            ""
        )

    except Exception:

        return (
            None,
            "Invalid response from server."
        )


# ============================================================
# CREATE USER
# ============================================================

def create_user(
    username,
    full_name,
    days
):

    password = (
        generate_password()
    )


    today = (
        datetime.date.today()
    )


    expiry = (
        today
        +
        datetime.timedelta(
            days=days
        )
    )


    created_str = (
        today.isoformat()
    )


    expiry_str = (
        expiry.isoformat()
    )


    script = """
set -e

USERNAME=__USERNAME__
FULLNAME=__FULLNAME__
PASSWORD=__PASSWORD__

# ------------------------------------------------------------
# CHECK USER
# ------------------------------------------------------------

if getent passwd "$USERNAME" >/dev/null 2>&1; then

    echo "USER_EXISTS" >&2

    exit 20

fi


# ------------------------------------------------------------
# HOME ROOT
# ------------------------------------------------------------

install -d -m 755 /scratch/home


# ------------------------------------------------------------
# CREATE LINUX USER
# ------------------------------------------------------------

useradd \
    -m \
    -d "/scratch/home/$USERNAME" \
    -s /bin/bash \
    -c "$FULLNAME" \
    "$USERNAME"


# ------------------------------------------------------------
# PASSWORD
# ------------------------------------------------------------

printf '%s:%s\\n' \
    "$USERNAME" \
    "$PASSWORD" |
    chpasswd


# ------------------------------------------------------------
# ACCOUNT EXPIRY
# ------------------------------------------------------------

chage \
    -E __EXPIRY__ \
    "$USERNAME"


# ------------------------------------------------------------
# NO PASSWORD AGE LIMIT
# ------------------------------------------------------------

chage \
    -M -1 \
    "$USERNAME"


# ------------------------------------------------------------
# HOME PERMISSIONS
# ------------------------------------------------------------

chown \
    "$USERNAME:$USERNAME" \
    "/scratch/home/$USERNAME"


chmod \
    700 \
    "/scratch/home/$USERNAME"


# ------------------------------------------------------------
# METADATA DIRECTORY
# ------------------------------------------------------------

install \
    -d \
    -m 700 \
    __REMOTE_DIR__


if [ ! -f __REMOTE_DB__ ]; then

    printf '{}\\n' > __REMOTE_DB__

fi


chmod 600 __REMOTE_DB__


# ------------------------------------------------------------
# SAVE METADATA
# ------------------------------------------------------------

python3 - <<'PY'

import json
import os

DB = "__REMOTE_DB__"

try:

    with open(DB) as f:
        data = json.load(f)

except Exception:

    data = {}


data[__USERNAME_JSON__] = {

    "name":
        __FULLNAME_JSON__,

    "created_at":
        __CREATED_JSON__,

    "existing_date":
        None,

    "first_seen":
        __CREATED_JSON__,

    "days":
        __DAYS__,

    "expires_at":
        __EXPIRY_JSON__

}


temporary = DB + ".tmp"


with open(
    temporary,
    "w"
) as f:

    json.dump(
        data,
        f,
        indent=2,
        sort_keys=True
    )


os.chmod(
    temporary,
    0o600
)


os.replace(
    temporary,
    DB
)

PY


echo "PASSWORD=$PASSWORD"
echo "EXPIRES=__EXPIRY__"
"""

    script = script.replace(
        "__USERNAME__",
        shell_quote(username)
    )

    script = script.replace(
        "__FULLNAME__",
        shell_quote(full_name)
    )

    script = script.replace(
        "__PASSWORD__",
        shell_quote(password)
    )

    script = script.replace(
        "__EXPIRY__",
        shell_quote(expiry_str)
    )

    script = script.replace(
        "__REMOTE_DIR__",
        REMOTE_DIR
    )

    script = script.replace(
        "__REMOTE_DB__",
        REMOTE_DB
    )

    script = script.replace(
        "__USERNAME_JSON__",
        json.dumps(username)
    )

    script = script.replace(
        "__FULLNAME_JSON__",
        json.dumps(full_name)
    )

    script = script.replace(
        "__CREATED_JSON__",
        json.dumps(created_str)
    )

    script = script.replace(
        "__EXPIRY_JSON__",
        json.dumps(expiry_str)
    )

    script = script.replace(
        "__DAYS__",
        str(days)
    )


    rc, output, error = remote_run(
        script,
        timeout=40
    )


    if rc != 0:

        return (
            False,
            error.strip()
            or
            "User creation failed.",
            None,
            None
        )


    return (
        True,
        "",
        password,
        expiry_str
    )


# ============================================================
# EDIT USER
# ============================================================

def edit_user(
    username,
    full_name,
    days
):

    expiry = (
        datetime.date.today()
        +
        datetime.timedelta(
            days=days
        )
    ).isoformat()


    script = """
set -e

USERNAME=__USERNAME__
FULLNAME=__FULLNAME__


# ------------------------------------------------------------
# CHANGE FULL NAME
# ------------------------------------------------------------

usermod \
    -c "$FULLNAME" \
    "$USERNAME"


# ------------------------------------------------------------
# UPDATE EXPIRY
# ------------------------------------------------------------

chage \
    -E __EXPIRY__ \
    "$USERNAME"


# ------------------------------------------------------------
# METADATA
# ------------------------------------------------------------

python3 - <<'PY'

import json
import os

DB = "__REMOTE_DB__"

try:

    with open(DB) as f:
        data = json.load(f)

except Exception:

    data = {}


data.setdefault(
    __USERNAME_JSON__,
    {}
)


data[
    __USERNAME_JSON__
]["name"] = (
    __FULLNAME_JSON__
)


data[
    __USERNAME_JSON__
]["days"] = (
    __DAYS__
)


data[
    __USERNAME_JSON__
]["expires_at"] = (
    __EXPIRY_JSON__
)


temporary = DB + ".tmp"


with open(
    temporary,
    "w"
) as f:

    json.dump(
        data,
        f,
        indent=2,
        sort_keys=True
    )


os.chmod(
    temporary,
    0o600
)


os.replace(
    temporary,
    DB
)

PY
"""

    script = script.replace(
        "__USERNAME__",
        shell_quote(username)
    )

    script = script.replace(
        "__FULLNAME__",
        shell_quote(full_name)
    )

    script = script.replace(
        "__EXPIRY__",
        shell_quote(expiry)
    )

    script = script.replace(
        "__REMOTE_DB__",
        REMOTE_DB
    )

    script = script.replace(
        "__USERNAME_JSON__",
        json.dumps(username)
    )

    script = script.replace(
        "__FULLNAME_JSON__",
        json.dumps(full_name)
    )

    script = script.replace(
        "__DAYS__",
        str(days)
    )

    script = script.replace(
        "__EXPIRY_JSON__",
        json.dumps(expiry)
    )


    rc, _, error = remote_run(
        script
    )


    return (
        rc == 0,
        error.strip()
    )


# ============================================================
# ACTIVATE
# ============================================================

def activate_user(
    username,
    days
):

    expiry = (
        datetime.date.today()
        +
        datetime.timedelta(
            days=days
        )
    ).isoformat()


    script = """
set -e

USERNAME=__USERNAME__


# Unlock password.
passwd \
    -U \
    "$USERNAME" \
    >/dev/null 2>&1 || true


# Set new account expiry.
chage \
    -E __EXPIRY__ \
    "$USERNAME"


# Update metadata.
python3 - <<'PY'

import json
import os

DB = "__REMOTE_DB__"

try:

    with open(DB) as f:
        data = json.load(f)

except Exception:

    data = {}


data.setdefault(
    __USERNAME_JSON__,
    {}
)


data[
    __USERNAME_JSON__
]["days"] = (
    __DAYS__
)


data[
    __USERNAME_JSON__
]["expires_at"] = (
    __EXPIRY_JSON__
)


tmp = DB + ".tmp"


with open(
    tmp,
    "w"
) as f:

    json.dump(
        data,
        f,
        indent=2,
        sort_keys=True
    )


os.chmod(
    tmp,
    0o600
)


os.replace(
    tmp,
    DB
)

PY
"""

    script = script.replace(
        "__USERNAME__",
        shell_quote(username)
    )

    script = script.replace(
        "__EXPIRY__",
        shell_quote(expiry)
    )

    script = script.replace(
        "__REMOTE_DB__",
        REMOTE_DB
    )

    script = script.replace(
        "__USERNAME_JSON__",
        json.dumps(username)
    )

    script = script.replace(
        "__DAYS__",
        str(days)
    )

    script = script.replace(
        "__EXPIRY_JSON__",
        json.dumps(expiry)
    )


    rc, _, error = remote_run(
        script
    )


    return (
        rc == 0,
        error.strip()
    )


# ============================================================
# DEACTIVATE
# ============================================================

def deactivate_user(
    username
):

    script = """
set -e

USERNAME=__USERNAME__


# Lock password.
passwd \
    -l \
    "$USERNAME" \
    >/dev/null


# Expire account immediately.
chage \
    -E 1 \
    "$USERNAME"


# Kill currently running sessions/processes.
pkill \
    -KILL \
    -u "$USERNAME" \
    2>/dev/null || true
"""

    script = script.replace(
        "__USERNAME__",
        shell_quote(username)
    )


    rc, _, error = remote_run(
        script
    )


    return (
        rc == 0,
        error.strip()
    )


# ============================================================
# CHANGE PASSWORD
# ============================================================

def change_password(
    username
):

    password = (
        generate_password()
    )


    script = """
set -e

printf '%s:%s\\n' \
    __USERNAME__ \
    __PASSWORD__ |
    chpasswd
"""

    script = script.replace(
        "__USERNAME__",
        shell_quote(username)
    )

    script = script.replace(
        "__PASSWORD__",
        shell_quote(password)
    )


    rc, _, error = remote_run(
        script
    )


    return (
        rc == 0,
        error.strip(),
        password
    )


# ============================================================
# DELETE USER + HOME
# ============================================================

def delete_user(
    username
):

    script = """
set -e

USERNAME=__USERNAME__


# ------------------------------------------------------------
# FIND USER
# ------------------------------------------------------------

ENTRY=$(getent passwd "$USERNAME" || true)


if [ -z "$ENTRY" ]; then

    echo "USER_NOT_FOUND" >&2

    exit 21

fi


# ------------------------------------------------------------
# ROOT PROTECTION
# ------------------------------------------------------------

if [ "$USERNAME" = "root" ]; then

    echo "REFUSED_ROOT" >&2

    exit 22

fi


# ------------------------------------------------------------
# GET HOME
# ------------------------------------------------------------

HOME_DIR=$(

    echo "$ENTRY" |
    cut -d: -f6

)


# ------------------------------------------------------------
# STRICT HOME SAFETY
# ------------------------------------------------------------

case "$HOME_DIR" in

    /scratch/home/*)
        ;;

    *)

        echo "REFUSED_HOME_NOT_IN_SCRATCH_HOME" >&2

        exit 23

        ;;

esac


if [ "$HOME_DIR" = "/scratch/home" ]; then

    echo "REFUSED_SCRATCH_ROOT" >&2

    exit 24

fi


# ------------------------------------------------------------
# STOP PROCESSES
# ------------------------------------------------------------

pkill \
    -KILL \
    -u "$USERNAME" \
    2>/dev/null || true


# ------------------------------------------------------------
# DELETE ACCOUNT
# ------------------------------------------------------------

userdel \
    "$USERNAME"


# ------------------------------------------------------------
# DELETE PRIMARY GROUP IF SAFE
# ------------------------------------------------------------

if getent group "$USERNAME" >/dev/null 2>&1; then

    MEMBERS=$(
        getent group "$USERNAME" |
        awk -F: '{print $4}'
    )

    if [ -z "$MEMBERS" ]; then

        groupdel \
            "$USERNAME" \
            2>/dev/null || true

    fi

fi


# ------------------------------------------------------------
# DELETE ENTIRE HOME
#
# This is intentionally permanent.
# ------------------------------------------------------------

if [ -d "$HOME_DIR" ]; then

    rm \
        -rf \
        --one-file-system \
        -- \
        "$HOME_DIR"

fi


# ------------------------------------------------------------
# REMOVE METADATA
# ------------------------------------------------------------

if [ -f __REMOTE_DB__ ]; then

    python3 - <<'PY'

import json
import os

DB = "__REMOTE_DB__"

try:

    with open(DB) as f:
        data = json.load(f)

except Exception:

    data = {}


data.pop(
    __USERNAME_JSON__,
    None
)


tmp = DB + ".tmp"


with open(
    tmp,
    "w"
) as f:

    json.dump(
        data,
        f,
        indent=2,
        sort_keys=True
    )


os.chmod(
    tmp,
    0o600
)


os.replace(
    tmp,
    DB
)

PY

fi


echo "DELETED=$USERNAME"
"""

    script = script.replace(
        "__USERNAME__",
        shell_quote(username)
    )

    script = script.replace(
        "__REMOTE_DB__",
        REMOTE_DB
    )

    script = script.replace(
        "__USERNAME_JSON__",
        json.dumps(username)
    )


    rc, _, error = remote_run(
        script,
        timeout=45
    )


    return (
        rc == 0,
        error.strip()
    )


# ============================================================
# CURSES COLORS
# ============================================================

def setup_colors():

    curses.start_color()

    try:
        curses.use_default_colors()
    except Exception:
        pass

    curses.init_pair(
        1,
        curses.COLOR_CYAN,
        -1
    )

    curses.init_pair(
        2,
        curses.COLOR_GREEN,
        -1
    )

    curses.init_pair(
        3,
        curses.COLOR_YELLOW,
        -1
    )

    curses.init_pair(
        4,
        curses.COLOR_RED,
        -1
    )

    curses.init_pair(
        5,
        curses.COLOR_MAGENTA,
        -1
    )

    curses.init_pair(
        6,
        curses.COLOR_WHITE,
        -1
    )

    curses.init_pair(
        7,
        curses.COLOR_BLUE,
        -1
    )


# ============================================================
# SAFE PRINT
# ============================================================

def put(
    screen,
    y,
    x,
    text,
    attr=0
):

    height, width = (
        screen.getmaxyx()
    )


    if y < 0 or y >= height:
        return


    if x < 0 or x >= width:
        return


    available = (
        width - x - 1
    )


    if available <= 0:
        return


    try:

        screen.addnstr(
            y,
            x,
            str(text),
            available,
            attr
        )

    except curses.error:
        pass


# ============================================================
# POPUP
# ============================================================

def popup(
    screen,
    title,
    lines
):

    height, width = (
        screen.getmaxyx()
    )


    box_height = max(
        8,
        len(lines) + 5
    )


    box_height = min(
        box_height,
        height - 2
    )


    box_width = min(
        82,
        width - 4
    )


    y = (
        height -
        box_height
    ) // 2


    x = (
        width -
        box_width
    ) // 2


    win = curses.newwin(
        box_height,
        box_width,
        y,
        x
    )


    win.keypad(True)

    win.erase()

    win.box()


    try:

        win.addnstr(
            1,
            2,
            title,
            box_width - 4,
            curses.color_pair(1)
            |
            curses.A_BOLD
        )

    except curses.error:
        pass


    for i, line in enumerate(
        lines[:box_height - 4]
    ):

        try:

            win.addnstr(
                3 + i,
                2,
                str(line),
                box_width - 4,
                curses.color_pair(6)
            )

        except curses.error:
            pass


    try:

        win.addnstr(
            box_height - 2,
            2,
            "Press any key...",
            box_width - 4,
            curses.color_pair(7)
        )

    except curses.error:
        pass


    win.refresh()

    win.getch()


# ============================================================
# YES / NO CONFIRM
# ============================================================

def confirm(
    screen,
    title,
    lines
):

    height, width = (
        screen.getmaxyx()
    )


    box_height = 10

    box_width = min(
        82,
        width - 4
    )


    y = (
        height -
        box_height
    ) // 2


    x = (
        width -
        box_width
    ) // 2


    win = curses.newwin(
        box_height,
        box_width,
        y,
        x
    )


    win.keypad(True)

    win.erase()

    win.box()


    win.addnstr(
        1,
        2,
        title,
        box_width - 4,
        curses.color_pair(4)
        |
        curses.A_BOLD
    )


    for i, line in enumerate(
        lines[:3]
    ):

        win.addnstr(
            3 + i,
            2,
            line,
            box_width - 4,
            curses.color_pair(6)
        )


    win.addnstr(
        7,
        2,
        "Y = confirm    N / ESC = cancel",
        box_width - 4,
        curses.color_pair(7)
    )


    win.refresh()


    key = win.getch()


    return key in (
        ord("y"),
        ord("Y")
    )


# ============================================================
# TEXT INPUT
# ============================================================

def input_box(
    screen,
    title,
    label,
    default=""
):

    height, width = (
        screen.getmaxyx()
    )


    box_height = 8

    box_width = min(
        78,
        width - 4
    )


    y = (
        height -
        box_height
    ) // 2


    x = (
        width -
        box_width
    ) // 2


    win = curses.newwin(
        box_height,
        box_width,
        y,
        x
    )


    win.keypad(True)


    value = str(
        default
    )


    curses.curs_set(1)


    while True:

        win.erase()

        win.box()


        win.addnstr(
            1,
            2,
            title,
            box_width - 4,
            curses.color_pair(1)
            |
            curses.A_BOLD
        )


        win.addnstr(
            3,
            2,
            label,
            box_width - 4,
            curses.color_pair(6)
        )


        win.addnstr(
            4,
            2,
            value,
            box_width - 4,
            curses.color_pair(2)
            |
            curses.A_BOLD
        )


        win.addnstr(
            6,
            2,
            "ENTER = save    ESC = cancel",
            box_width - 4,
            curses.color_pair(7)
        )


        win.move(
            4,
            min(
                2 + len(value),
                box_width - 3
            )
        )


        win.refresh()


        key = win.getch()


        if key == 27:

            curses.curs_set(0)

            return None


        if key in (
            10,
            13,
            curses.KEY_ENTER
        ):

            curses.curs_set(0)

            return value.strip()


        if key in (
            curses.KEY_BACKSPACE,
            8,
            127
        ):

            value = value[:-1]

        elif 32 <= key <= 126:

            value += chr(key)


# ============================================================
# SELECTED USER
# ============================================================

def selected_user(
    users,
    selected
):

    if not users:
        return None

    if selected < 0:
        return None

    if selected >= len(users):
        return None

    return users[selected]


# ============================================================
# MAIN DASHBOARD
# ============================================================

def dashboard(
    screen
):

    curses.curs_set(0)

    screen.keypad(True)

    screen.timeout(100)

    setup_colors()


    # --------------------------------------------------------
    # SERVER INITIALIZATION
    # --------------------------------------------------------

    rc, _, error = (
        initialize_server()
    )


    if rc != 0:

        popup(
            screen,
            "SERVER ERROR",
            [
                error
                or
                "Cannot connect to server."
            ]
        )

        return


    users = []

    selected = 0

    last_refresh = 0

    status = "Connecting..."


    # ========================================================
    # LOOP
    # ========================================================

    while True:

        # ----------------------------------------------------
        # FETCH
        # ----------------------------------------------------

        if (
            time.time()
            -
            last_refresh
            >=
            REFRESH_SECONDS
        ):

            fetched, fetch_error = (
                fetch_users()
            )


            if fetched is not None:

                users = fetched


                if users:

                    selected = min(
                        selected,
                        len(users) - 1
                    )

                else:

                    selected = 0


                status = (
                    f"{len(users)} managed users"
                )

            else:

                status = (
                    "ERROR: "
                    +
                    fetch_error
                )


            last_refresh = time.time()


        # ----------------------------------------------------
        # SIZE
        # ----------------------------------------------------

        height, width = (
            screen.getmaxyx()
        )


        screen.erase()


        if (
            width < 105
            or
            height < 24
        ):

            put(
                screen,
                2,
                3,
                "Terminal too small.",
                curses.color_pair(3)
                |
                curses.A_BOLD
            )


            put(
                screen,
                4,
                3,
                f"Current: {width}x{height}",
                curses.color_pair(6)
            )


            put(
                screen,
                5,
                3,
                "Minimum: 105x24",
                curses.color_pair(6)
            )


            screen.refresh()


            key = screen.getch()


            if key in (
                ord("q"),
                ord("Q"),
                27
            ):

                break


            continue


        # ----------------------------------------------------
        # HEADER
        # ----------------------------------------------------

        put(
            screen,
            0,
            0,
            "╭"
            +
            "─" * (width - 2)
            +
            "╮",
            curses.color_pair(1)
        )


        put(
            screen,
            1,
            3,
            "AI LAB • USER MANAGEMENT",
            curses.color_pair(1)
            |
            curses.A_BOLD
        )


        put(
            screen,
            1,
            width - 31,
            f"{SERVER_HOST}",
            curses.color_pair(6)
        )


        put(
            screen,
            2,
            0,
            "├"
            +
            "─" * (width - 2)
            +
            "┤",
            curses.color_pair(7)
        )


        # ----------------------------------------------------
        # SUMMARY
        # ----------------------------------------------------

        active_count = sum(
            1
            for u in users
            if u["status"] == "ACTIVE"
        )


        locked_count = sum(
            1
            for u in users
            if u["status"]
            in
            ("LOCKED", "EXPIRED")
        )


        put(
            screen,
            3,
            3,
            f"MANAGED USERS  {len(users)}",
            curses.color_pair(1)
            |
            curses.A_BOLD
        )


        put(
            screen,
            3,
            25,
            f"ACTIVE  {active_count}",
            curses.color_pair(2)
            |
            curses.A_BOLD
        )


        put(
            screen,
            3,
            42,
            f"INACTIVE  {locked_count}",
            curses.color_pair(4)
            |
            curses.A_BOLD
        )


        # ----------------------------------------------------
        # TABLE
        # ----------------------------------------------------

        headers = [
            (2, "USERNAME"),
            (18, "NAME"),
            (40, "CREATED"),
            (52, "DAYS"),
            (60, "EXPIRES"),
            (75, "STATUS"),
            (88, "HOME")
        ]


        for x, label in headers:

            put(
                screen,
                5,
                x,
                label,
                curses.color_pair(6)
                |
                curses.A_BOLD
            )


        put(
            screen,
            6,
            2,
            "─" * (width - 4),
            curses.color_pair(7)
        )


        # ----------------------------------------------------
        # ROWS
        # ----------------------------------------------------

        first_row = 7

        footer_top = (
            height - 5
        )

        max_rows = max(
            1,
            footer_top - first_row
        )


        start = 0


        if selected >= max_rows:

            start = (
                selected
                -
                max_rows
                +
                1
            )


        visible = users[
            start:
            start + max_rows
        ]


        for offset, user in enumerate(
            visible
        ):

            index = (
                start
                +
                offset
            )


            y = (
                first_row
                +
                offset
            )


            if index == selected:

                base_style = (
                    curses.color_pair(1)
                    |
                    curses.A_REVERSE
                    |
                    curses.A_BOLD
                )

            else:

                base_style = (
                    curses.color_pair(6)
                )


            username = (
                user["user"]
            )


            name = (
                user["name"]
                or
                "—"
            )


            created = (
                user["created_at"]
                or
                user["existing_date"]
                or
                "unknown"
            )


            days = (
                str(user["days"])
                if
                user["days"]
                is not None
                else
                "—"
            )


            expires = (
                user["expires_at"]
                or
                "—"
            )


            put(
                screen,
                y,
                2,
                username[:14],
                base_style
            )


            put(
                screen,
                y,
                18,
                name[:20],
                base_style
            )


            put(
                screen,
                y,
                40,
                created[:10],
                base_style
            )


            put(
                screen,
                y,
                52,
                days[:7],
                base_style
            )


            put(
                screen,
                y,
                60,
                expires[:10],
                base_style
            )


            # Status
            state = (
                user["status"]
            )


            if state == "ACTIVE":

                status_style = (
                    curses.color_pair(2)
                    |
                    curses.A_BOLD
                )

            elif state in (
                "LOCKED",
                "EXPIRED"
            ):

                status_style = (
                    curses.color_pair(4)
                    |
                    curses.A_BOLD
                )

            else:

                status_style = (
                    curses.color_pair(3)
                    |
                    curses.A_BOLD
                )


            put(
                screen,
                y,
                75,
                state[:10],
                status_style
            )


            put(
                screen,
                y,
                88,
                user["home"],
                base_style
            )


        # ----------------------------------------------------
        # EMPTY
        # ----------------------------------------------------

        if not users:

            put(
                screen,
                first_row + 1,
                3,
                "No /scratch/home users found.",
                curses.color_pair(3)
                |
                curses.A_BOLD
            )


        # ----------------------------------------------------
        # FOOTER
        # ----------------------------------------------------

        put(
            screen,
            footer_top,
            0,
            "├"
            +
            "─" * (width - 2)
            +
            "┤",
            curses.color_pair(7)
        )


        put(
            screen,
            footer_top + 1,
            2,
            "[N] New",
            curses.color_pair(1)
            |
            curses.A_BOLD
        )


        put(
            screen,
            footer_top + 1,
            13,
            "[E] Edit",
            curses.color_pair(1)
            |
            curses.A_BOLD
        )


        put(
            screen,
            footer_top + 1,
            24,
            "[P] Password",
            curses.color_pair(1)
            |
            curses.A_BOLD
        )


        put(
            screen,
            footer_top + 1,
            39,
            "[A] Activate",
            curses.color_pair(2)
            |
            curses.A_BOLD
        )


        put(
            screen,
            footer_top + 1,
            54,
            "[D] Deactivate",
            curses.color_pair(3)
            |
            curses.A_BOLD
        )


        put(
            screen,
            footer_top + 1,
            71,
            "[X] DELETE",
            curses.color_pair(4)
            |
            curses.A_BOLD
        )


        put(
            screen,
            footer_top + 2,
            2,
            "[↑↓] Select   [R] Refresh   [Q] Exit",
            curses.color_pair(6)
        )


        put(
            screen,
            footer_top + 2,
            width - 35,
            status[:32],
            (
                curses.color_pair(4)
                if status.startswith(
                    "ERROR"
                )
                else
                curses.color_pair(2)
            )
        )


        # ----------------------------------------------------
        # DIFFERENTIAL UPDATE
        # ----------------------------------------------------

        screen.noutrefresh()

        curses.doupdate()


        # ----------------------------------------------------
        # KEY
        # ----------------------------------------------------

        key = screen.getch()


        if key in (
            ord("q"),
            ord("Q"),
            27
        ):

            break


        # ----------------------------------------------------
        # UP
        # ----------------------------------------------------

        elif key in (
            curses.KEY_UP,
            ord("k"),
            ord("K")
        ):

            if users:

                selected = max(
                    0,
                    selected - 1
                )


        # ----------------------------------------------------
        # DOWN
        # ----------------------------------------------------

        elif key in (
            curses.KEY_DOWN,
            ord("j"),
            ord("J")
        ):

            if users:

                selected = min(
                    len(users) - 1,
                    selected + 1
                )


        # ----------------------------------------------------
        # REFRESH
        # ----------------------------------------------------

        elif key in (
            ord("r"),
            ord("R")
        ):

            last_refresh = 0


        # ----------------------------------------------------
        # NEW USER
        # ----------------------------------------------------

        elif key in (
            ord("n"),
            ord("N")
        ):

            username = input_box(
                screen,
                "NEW USER",
                "Username:"
            )


            if username is None:
                continue


            if not USERNAME_RE.fullmatch(
                username
            ):

                popup(
                    screen,
                    "INVALID USERNAME",
                    [
                        "Allowed:",
                        "a-z, 0-9, underscore, hyphen",
                        "Must start with a-z or underscore."
                    ]
                )

                continue


            full_name = input_box(
                screen,
                "NEW USER",
                "Person name:"
            )


            if full_name is None:
                continue


            if not full_name:

                popup(
                    screen,
                    "ERROR",
                    [
                        "Person name cannot be empty."
                    ]
                )

                continue


            days_text = input_box(
                screen,
                "NEW USER",
                "Active days:",
                "7"
            )


            if days_text is None:
                continue


            try:

                days = int(
                    days_text
                )

            except Exception:

                days = 0


            if not (
                1 <= days <= 3650
            ):

                popup(
                    screen,
                    "ERROR",
                    [
                        "Days must be between",
                        "1 and 3650."
                    ]
                )

                continue


            ok, error, password, expiry = (
                create_user(
                    username,
                    full_name,
                    days
                )
            )


            if ok:

                popup(
                    screen,
                    "USER CREATED",
                    [
                        f"Username : {username}",
                        f"Name     : {full_name}",
                        f"Home     : /scratch/home/{username}",
                        f"Duration : {days} days",
                        f"Expires  : {expiry}",
                        "",
                        f"PASSWORD : {password}",
                        "",
                        "SAVE THIS PASSWORD NOW.",
                        "This tool does not save it."
                    ]
                )


                last_refresh = 0

            else:

                popup(
                    screen,
                    "CREATE FAILED",
                    [
                        error
                    ]
                )


        # ----------------------------------------------------
        # EDIT
        # ----------------------------------------------------

        elif key in (
            ord("e"),
            ord("E")
        ):

            user = selected_user(
                users,
                selected
            )


            if not user:
                continue


            name = input_box(
                screen,
                f"EDIT {user['user']}",
                "Person name:",
                user["name"]
            )


            if name is None:
                continue


            if not name:

                popup(
                    screen,
                    "ERROR",
                    [
                        "Name cannot be empty."
                    ]
                )

                continue


            days_text = input_box(
                screen,
                f"EDIT {user['user']}",
                "Active days:",
                str(
                    user["days"]
                    or
                    7
                )
            )


            if days_text is None:
                continue


            try:

                days = int(
                    days_text
                )

            except Exception:

                days = 0


            if not (
                1 <= days <= 3650
            ):

                popup(
                    screen,
                    "ERROR",
                    [
                        "Days must be between",
                        "1 and 3650."
                    ]
                )

                continue


            ok, error = edit_user(
                user["user"],
                name,
                days
            )


            if ok:

                popup(
                    screen,
                    "UPDATED",
                    [
                        f"{user['user']} updated.",
                        f"Name: {name}",
                        f"Duration: {days} days"
                    ]
                )

                last_refresh = 0

            else:

                popup(
                    screen,
                    "UPDATE FAILED",
                    [
                        error
                    ]
                )


        # ----------------------------------------------------
        # PASSWORD
        # ----------------------------------------------------

        elif key in (
            ord("p"),
            ord("P")
        ):

            user = selected_user(
                users,
                selected
            )


            if not user:
                continue


            if not confirm(
                screen,
                "CHANGE PASSWORD",
                [
                    f"User: {user['user']}",
                    f"Name: {user['name'] or '—'}",
                    "Generate a new password?"
                ]
            ):

                continue


            ok, error, password = (
                change_password(
                    user["user"]
                )
            )


            if ok:

                popup(
                    screen,
                    "NEW PASSWORD",
                    [
                        f"User: {user['user']}",
                        "",
                        f"PASSWORD: {password}",
                        "",
                        "SAVE THIS PASSWORD NOW.",
                        "It is not stored by this tool."
                    ]
                )

            else:

                popup(
                    screen,
                    "PASSWORD FAILED",
                    [
                        error
                    ]
                )


        # ----------------------------------------------------
        # ACTIVATE
        # ----------------------------------------------------

        elif key in (
            ord("a"),
            ord("A")
        ):

            user = selected_user(
                users,
                selected
            )


            if not user:
                continue


            days_text = input_box(
                screen,
                f"ACTIVATE {user['user']}",
                "Active days:",
                str(
                    user["days"]
                    or
                    7
                )
            )


            if days_text is None:
                continue


            try:

                days = int(
                    days_text
                )

            except Exception:

                days = 0


            if not (
                1 <= days <= 3650
            ):

                popup(
                    screen,
                    "ERROR",
                    [
                        "Days must be between",
                        "1 and 3650."
                    ]
                )

                continue


            ok, error = (
                activate_user(
                    user["user"],
                    days
                )
            )


            if ok:

                popup(
                    screen,
                    "ACTIVATED",
                    [
                        f"{user['user']} is active.",
                        f"Duration: {days} days"
                    ]
                )

                last_refresh = 0

            else:

                popup(
                    screen,
                    "ACTIVATE FAILED",
                    [
                        error
                    ]
                )


        # ----------------------------------------------------
        # DEACTIVATE
        # ----------------------------------------------------

        elif key in (
            ord("d"),
            ord("D")
        ):

            user = selected_user(
                users,
                selected
            )


            if not user:
                continue


            if not confirm(
                screen,
                "DEACTIVATE USER",
                [
                    f"User: {user['user']}",
                    f"Name: {user['name'] or '—'}",
                    "This will lock the account and",
                    "terminate the user's running processes."
                ]
            ):

                continue


            ok, error = (
                deactivate_user(
                    user["user"]
                )
            )


            if ok:

                popup(
                    screen,
                    "DEACTIVATED",
                    [
                        f"{user['user']} is now inactive."
                    ]
                )

                last_refresh = 0

            else:

                popup(
                    screen,
                    "DEACTIVATE FAILED",
                    [
                        error
                    ]
                )


        # ----------------------------------------------------
        # DELETE
        # ----------------------------------------------------

        elif key in (
            ord("x"),
            ord("X")
        ):

            user = selected_user(
                users,
                selected
            )


            if not user:
                continue


            # ------------------------------------------------
            # FIRST CONFIRMATION
            # ------------------------------------------------

            confirmed = confirm(
                screen,
                "⚠ PERMANENT DELETE",
                [
                    f"User: {user['user']}",
                    f"Home: {user['home']}",
                    "Account + ALL home files will be deleted."
                ]
            )


            if not confirmed:
                continue


            # ------------------------------------------------
            # SECOND CONFIRMATION
            # ------------------------------------------------

            typed = input_box(
                screen,
                "FINAL DELETE",
                f"Type username '{user['user']}':"
            )


            if typed is None:
                continue


            if typed != user["user"]:

                popup(
                    screen,
                    "DELETE CANCELLED",
                    [
                        "Username did not match.",
                        "Nothing was deleted."
                    ]
                )

                continue


            # ------------------------------------------------
            # DELETE
            # ------------------------------------------------

            ok, error = (
                delete_user(
                    user["user"]
                )
            )


            if ok:

                popup(
                    screen,
                    "USER DELETED",
                    [
                        f"Account: {user['user']}",
                        f"Home: {user['home']}",
                        "",
                        "Account deleted.",
                        "Home directory deleted.",
                        "Metadata deleted."
                    ]
                )


                selected = max(
                    0,
                    selected - 1
                )


                last_refresh = 0

            else:

                popup(
                    screen,
                    "DELETE FAILED",
                    [
                        error
                    ]
                )


# ============================================================
# MAIN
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
                SSH_BASE
                +
                [
                    "-O",
                    "exit"
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3
            )

        except Exception:

            pass


if __name__ == "__main__":

    main()
