#!/usr/bin/env bash
# One-time setup of a fresh Ubuntu 24.04 VM for Sewa Setu. Run as your normal user:
#   bash setup-vm.sh
set -euo pipefail

echo "== Docker (official repository)"
if ! command -v docker >/dev/null; then
  sudo apt-get update -y
  sudo apt-get install -y ca-certificates curl git
  sudo install -m 0755 -d /etc/apt/keyrings
  sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  sudo chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
    | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
  sudo apt-get update -y
  sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  sudo usermod -aG docker "$USER"
fi
sudo systemctl enable --now docker

echo "== 2 GB swap (headroom while images build and the seed loads)"
if ! swapon --show | grep -q /swapfile; then
  sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
  sudo mkswap /swapfile >/dev/null && sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

echo "== Deploy key for the private GitHub repo (read-only)"
if [ ! -f ~/.ssh/sewasetu_deploy ]; then
  mkdir -p ~/.ssh && chmod 700 ~/.ssh
  ssh-keygen -t ed25519 -N "" -C "sewasetu-vm-deploy" -f ~/.ssh/sewasetu_deploy >/dev/null
  cat >> ~/.ssh/config <<'EOF'
Host github.com
  IdentityFile ~/.ssh/sewasetu_deploy
  IdentitiesOnly yes
EOF
  chmod 600 ~/.ssh/config
fi

echo
echo "Done. Next:"
echo "  1. Add this PUBLIC key on GitHub: repo Settings -> Deploy keys -> Add deploy key (leave 'write' unticked):"
echo
cat ~/.ssh/sewasetu_deploy.pub
echo
echo "  2. Log out and back in (so 'docker' works without sudo), then follow docs/DEPLOY.md."
