# Run Voraxend on a Linux VPS

This is a migration guide for the current customized checkout. The VPS needs
Python 3.11 or newer, SSH access, systemd user services, and enough memory and
disk space. A 512 MB VPS is untested and may not be sufficient. The provider
must allow outgoing connections to your mail server's SMTP and IMAP ports.

The dashboard remains private on the VPS and is accessed through an SSH tunnel.
The steps below deliberately keep sending paused until you have reviewed the
queue and decide to resume. AI, discovery, and inbox checks can still consume
provider quota or read messages while the engine is running.

## Before transferring anything

1. Provision the VPS and confirm its SSH address, login user, and port. Log in
   using the provider's instructions. Use an unprivileged user with a home
   directory; do not expose port 5555 publicly.
2. On the VPS, confirm `python3 --version` is at least 3.11, `systemctl --user
   status` can reach a user manager, and there is sufficient free space. Install Python's venv
   support and `pip` using your distribution's package manager if needed.
3. On your PC, in this checkout, run `sellbird sending pause`. Stop **both** the
   local engine and dashboard and confirm neither will automatically restart.
   Keep them stopped throughout the transfer: two copies can send duplicates,
   and copying a live database can produce an inconsistent snapshot. Save an
   independent private backup before moving. Avoid sharing the backup, since it
   contains credentials, email and contact data, and dashboard access tokens.

## Copy this checkout and its data

The customized code and settings may not be committed to Git. Cloning the
public repository would miss those changes. On your PC, set the SSH destination
to your actual VPS user and address (and add `-p PORT` to SSH commands if the
provider uses a non-default SSH port). From the checkout root:

```bash
VPS_USER_HOST='your-user@your-server'
tar --exclude=./.git --exclude=./.venv --exclude=./.agents \
    --exclude=./.codex --exclude=./.aws --exclude=./.pytest_cache \
    --exclude=./sellbird.local.yaml.bak --exclude='*/__pycache__' \
    --exclude=./data/sellbird.pid --exclude=./data/sellbird.lock \
    --exclude=./data/dashboard.json -czf - . | \
    ssh "$VPS_USER_HOST" 'umask 077; mkdir "$HOME/voraxend" && tar -xzf - -C "$HOME/voraxend"'
```

The destination must not already exist. This encrypted SSH transfer includes
`.env`, local settings, knowledge files, database and dashboard token; do not
post its contents or put the archive in a public location. Verify your SSH
host key according to the VPS provider's instructions. Transient lock and
dashboard instance files are regenerated on the VPS.

On the VPS, log in over SSH and install dependencies from the copied checkout:

```bash
cd ~/voraxend
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/sellbird sending status
.venv/bin/sellbird status --check
.venv/bin/sellbird smtp diagnose
```

Confirm sending says **PAUSED** before starting the engine. If not, run
`.venv/bin/sellbird sending pause` and check again. `status --check` verifies
configuration, not live AI access. If ports 465 and 993 are reachable, run
`.venv/bin/sellbird smtp test` to test logins without sending a message. If
the VPS cannot reach either port, contact the VPS provider before continuing.

## Start the private dashboard and agent

These user-level systemd templates assume the checkout is `~/voraxend`. Enable
user lingering so services continue after SSH disconnects; this may require
administrator privileges and may be unavailable on some providers:

```bash
loginctl enable-linger "$USER"
mkdir -p ~/.config/systemd/user
cp deploy/systemd/voraxend-*.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now voraxend-dashboard.service
systemctl --user enable --now voraxend-engine.service
systemctl --user status voraxend-dashboard.service voraxend-engine.service
```

Leave sending paused until you have reviewed all previously approved emails.
The dashboard may also be able to control the engine; avoid starting a second
copy and use the service to manage this installation.

On your PC, open a tunnel and keep the terminal open:

```bash
ssh -N -L 15555:127.0.0.1:5555 your-user@your-server
```

Visit `http://127.0.0.1:15555/` in your PC's browser. In a separate SSH
session on the VPS, run `cd ~/voraxend && .venv/bin/sellbird dashboard --url`.
Use the token from the printed URL to unlock the page; do not share that URL
or token. Port 15555 avoids a conflict if port 5555 is in use on your PC.

Check agent logs with `journalctl --user -u voraxend-engine -n 100`; treat logs
as private. Disconnect the tunnel when finished. The services remain running if
lingering is enabled. Stop or restart a service with `systemctl --user stop` or
`restart` followed by its service name. Continue backing up the database,
configuration and credentials securely. Only one copy of the engine should
run against the mailbox at a time.
