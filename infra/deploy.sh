#!/usr/bin/env bash
# Deploy the app to the Lightsail instance created by this Terraform stack.
#
#   infra/deploy.sh            # from the repo root, in Git Bash / Linux / macOS
#
# Copies the code (no venv, .git, .env, infra or reports), writes the OpenAI key
# from the local .env to /etc/tfadvisor/env (root only, over SSH, never into
# Terraform), installs requirements.txt into the server's venv, restarts the
# service and checks it. Run it again after every code change.
set -euo pipefail

cd "$(dirname "$0")/.."

HOST=$(terraform -chdir=infra output -raw static_ip)
SITE=$(terraform -chdir=infra output -raw url)
KEY=${SSH_KEY:-$HOME/.ssh/id_rsa}
SSH=(ssh -i "$KEY" -o StrictHostKeyChecking=accept-new "ubuntu@$HOST")

echo "==> Waiting for first-boot setup on $HOST"
"${SSH[@]}" 'cloud-init status --wait >/dev/null || true; test -f /var/lib/tfadvisor/bootstrap-done'

echo "==> Writing the OpenAI key to /etc/tfadvisor/env"
KEY_LINE=$(grep -E '^OPENAI_API_KEY=.+' .env) || { echo "OPENAI_API_KEY missing from .env" >&2; exit 1; }
printf '%s\n' "$KEY_LINE" | "${SSH[@]}" 'sudo install -m 600 -o root -g root /dev/stdin /etc/tfadvisor/env'

echo "==> Copying the code"
tar -czf - \
  --exclude=./venv --exclude=./.git --exclude=./.env --exclude=./infra \
  --exclude=./reports --exclude=./screenshots --exclude='__pycache__' --exclude='*.pyc' \
  . | "${SSH[@]}" 'set -e
    sudo rm -rf /opt/tfadvisor/app.new
    sudo install -d -o tfadvisor -g tfadvisor /opt/tfadvisor/app.new
    sudo tar -xzf - -C /opt/tfadvisor/app.new --no-same-owner
    sudo install -d -o tfadvisor -g tfadvisor /opt/tfadvisor/app.new/reports
    sudo chown -R tfadvisor:tfadvisor /opt/tfadvisor/app.new
    sudo rm -rf /opt/tfadvisor/app.old
    if [ -d /opt/tfadvisor/app ]; then sudo mv /opt/tfadvisor/app /opt/tfadvisor/app.old; fi
    sudo mv /opt/tfadvisor/app.new /opt/tfadvisor/app'

echo "==> Installing requirements and restarting"
"${SSH[@]}" 'set -e
  sudo -u tfadvisor /opt/tfadvisor/venv/bin/pip install --quiet --upgrade pip
  sudo -u tfadvisor /opt/tfadvisor/venv/bin/pip install --quiet -r /opt/tfadvisor/app/requirements.txt
  sudo systemctl restart tfadvisor
  for i in $(seq 1 30); do
    if curl -fsS http://127.0.0.1:8000/ >/dev/null; then echo "app is up"; break; fi
    sleep 1
  done
  curl -fsS http://127.0.0.1:8000/ >/dev/null || { sudo journalctl -u tfadvisor -n 50 --no-pager; exit 1; }
  sudo rm -rf /opt/tfadvisor/app.old'

echo "==> Checking $SITE"
for i in $(seq 1 30); do
  if curl -fsS -o /dev/null "$SITE"; then echo "Live: $SITE"; exit 0; fi
  sleep 10
done
echo "The app runs, but $SITE is not reachable yet (DNS or the HTTPS certificate may still be on the way)." >&2
echo "Check later, or look at: ssh ubuntu@$HOST 'sudo journalctl -u caddy -n 50'" >&2
exit 1
