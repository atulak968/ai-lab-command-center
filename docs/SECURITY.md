# Security Notes

This repository is intended to be safe to publish as an example project.

## Never publish

- SSH private keys
- passwords
- API tokens
- real credentials
- private user databases
- private infrastructure addresses if your organization treats them as confidential

## SSH

The applications call the system `ssh` client and do not store SSH passwords.

Use SSH public-key authentication for administration.

## User deletion

The user manager has a deliberately destructive delete operation. It removes
the Linux account and the managed home directory under `/scratch/home/`.

Review the code and your backup policy before using it in production.

## Scope

The user manager is designed to operate only on accounts whose home path is
directly under `/scratch/home/`. It refuses deletion outside that managed
path and protects the root account.
