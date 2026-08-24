# Project overview

Two independent terminal applications:

- `dashboard/gpu-dashboard.py`
- `user-management/ai-lab-user-manager.py`

The first is a read-only monitoring interface over SSH.
The second performs administrative Linux account operations over SSH.

Both are configured through environment variables so that the repository does
not contain a site-specific server address.
