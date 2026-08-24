# AI Lab Command Center

A lightweight terminal-based toolkit for a shared AI/GPU lab running on Linux.

This repository contains two independent Python applications:

1. **AI Lab Command Center** — live NVIDIA GPU, Jupyter, process and active-user monitoring.
2. **AI Lab User Management** — Linux account lifecycle management for users whose home directories live under `/scratch/home/`.

> Built for a shared AI/GPU server environment using NVIDIA L40S and Rocky Linux.

## What problem does it solve?

When multiple students/researchers share a GPU server, an administrator needs to answer:

- Who is currently using the server?
- Which users have Jupyter sessions?
- Which process is consuming GPU VRAM?
- How much GPU memory is being used?
- What is the GPU temperature and power draw?
- Which Linux accounts are active or expired?
- When does a temporary account expire?
- Can an account be created, activated, deactivated, reset, or removed without repeatedly typing administration commands?

These tools provide a simple terminal UI for those tasks.

## Features

### AI Lab Command Center

- Live NVIDIA GPU utilization
- VRAM used / total
- GPU temperature
- GPU power draw / limit
- Active users
- Jupyter sessions
- GPU compute processes
- Per-process VRAM
- Per-process CPU usage
- Per-user CPU usage
- Per-user RAM usage
- SSH session visibility
- Automatic refresh
- Flicker-resistant `curses` UI
- SSH connection reuse using ControlMaster

### AI Lab User Management

- Lists managed Linux users under `/scratch/home/`
- Displays username and person name
- Shows account creation/first-seen metadata
- Shows expiry date and status
- Create a normal Linux user
- Generate a strong random password
- Set account duration
- Edit name and expiry
- Activate/deactivate accounts
- Generate a new password
- Delete a managed user
- Permanently remove the user's managed home directory on deletion
- Protects `root` from deletion
- Refuses deletion when a user's home is outside `/scratch/home/`
- Stores management metadata in a protected root-owned location

## Architecture

```text
                     Workstation
                          |
              +-----------+-----------+
              |                       |
       GPU Command Center       User Management
              |                       |
              +---------- SSH --------+
                          |
                    Rocky Linux
                    AI/GPU Server
                          |
              +-----------+-----------+
              |                       |
          NVIDIA L40S            Linux users
              |                  /scratch/home/
        nvidia-smi
              |
      Jupyter / Python jobs
```

## Requirements

### Workstation

- Python 3
- Linux/macOS terminal with `curses`
- OpenSSH client
- SSH key authentication to the server is recommended

### Server

For GPU monitoring:

- NVIDIA driver
- `nvidia-smi`
- `ps`, `who`, `free`, `uptime`

For user management:

- root/admin SSH access
- `useradd`
- `usermod`
- `userdel`
- `passwd`
- `chage`
- `groupdel`
- `getent`
- Python 3
- `/scratch/home/`

No third-party Python packages are required by these two scripts.

## Security / privacy

The public version of this repository intentionally does **not** contain a real server IP, password, SSH private key, API key, token, or other secret.

Both scripts read the server connection from environment variables:

```bash
export AI_LAB_SERVER_HOST="YOUR_SERVER_HOST_OR_IP"
export AI_LAB_SERVER_USER="root"
```

The host value is deliberately not hard-coded in the repository.

### Important

Do not commit:

- SSH private keys
- passwords
- API tokens
- `.env` files containing real credentials
- internal server addresses if they are considered private
- user databases containing sensitive personal information

SSH key authentication is recommended instead of storing passwords in the scripts.

## Quick start

Clone the repository:

```bash
git clone https://github.com/YOUR_USERNAME/ai-lab-command-center.git
cd ai-lab-command-center
```

Configure the target server in the current shell:

```bash
export AI_LAB_SERVER_HOST="YOUR_SERVER_HOST_OR_IP"
export AI_LAB_SERVER_USER="root"
```

Verify Python syntax:

```bash
python3 -m py_compile dashboard/gpu-dashboard.py
python3 -m py_compile user-management/ai-lab-user-manager.py
```

Run the GPU monitor:

```bash
python3 dashboard/gpu-dashboard.py
```

Run the user manager:

```bash
python3 user-management/ai-lab-user-manager.py
```

Press `Q` to exit the terminal applications.

## SSH authentication

The applications use the normal system `ssh` command.

For a passwordless administration workflow, configure an SSH key on the workstation and install its public key for the administrative account on the server.

Example:

```bash
ssh-keygen -t ed25519
ssh-copy-id root@YOUR_SERVER_HOST_OR_IP
```

After that, verify:

```bash
ssh root@YOUR_SERVER_HOST_OR_IP
```

The applications themselves do not store or generate SSH passwords.

## User home directory model

The user manager intentionally manages only accounts whose home directory is directly under:

```text
/scratch/home/<username>
```

New users are created as normal Linux users with:

```text
home: /scratch/home/<username>
shell: /bin/bash
```

The user's home directory is assigned to that user and created with restrictive permissions.

This is designed so that a normal user can own and work inside their own home directory and install user-level Python/Jupyter packages without requiring administrator ownership of the directory.

## Deletion warning

The **DELETE** operation is intentionally destructive.

When a managed user is deleted, the tool:

1. Stops that user's running processes.
2. Deletes the Linux account.
3. Removes the user's primary group when safe.
4. Permanently removes the user's managed home directory.
5. Removes the user's management metadata.

Do not use DELETE for accounts whose data must be retained.

## Screenshots

### AI Lab Command Center

![AI Lab Command Center](screenshots/command-center-live.png)

### AI Lab User Management

![AI Lab User Management](screenshots/user-management.png)

### GPU Processes / VRAM

![GPU Processes](screenshots/command-center-gpu-processes.png)

## Demo video

Add your screen-recording/demo video to your LinkedIn post or GitHub release.

## Project status

This is a practical lab-infrastructure project and is still open to improvements such as:

- historical GPU usage
- alerts
- audit logs
- role-based administration
- web dashboard
- multi-GPU support
- Prometheus/Grafana integration
- safer account deletion workflows
- centralized authentication

## License

MIT License. See `LICENSE`.
