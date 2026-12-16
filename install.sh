#!/usr/bin/env bash
# macOS/Linux installer; all application dependencies remain inside Docker.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
[[ -f compose.yaml ]] || { echo "Extract the whole Penny Protocol ZIP first." >&2; exit 1; }
fail() { echo "$*" >&2; exit 1; }
ask() { read -r -p "$1 [y/N] " answer; [[ "$answer" == [yY] || "$answer" == [yY][eE][sS] ]]; }

if [[ "$(uname -s)" == Darwin ]]; then
    export PATH="$HOME/.docker/bin:/usr/local/bin:/opt/homebrew/bin:$PATH"
    if ! command -v docker >/dev/null && [[ ! -d /Applications/Docker.app ]]; then
        ask "Download and install Docker Desktop from Docker's official site?" || exit 1
        case "$(uname -m)" in
            arm64) arch=arm64 ;;
            x86_64) arch=amd64 ;;
            *) fail "Unsupported Mac architecture." ;;
        esac
        work=$(mktemp -d)
        mount="$work/mount"
        mkdir "$mount"
        cleanup() { hdiutil detach "$mount" >/dev/null 2>&1 || true; rm -rf "$work"; }
        trap cleanup EXIT
        curl --fail --location --proto '=https' --proto-redir '=https' --output "$work/Docker.dmg" "https://desktop.docker.com/mac/main/$arch/Docker.dmg"
        hdiutil attach "$work/Docker.dmg" -nobrowse -readonly -mountpoint "$mount"
        # Verify the downloaded app is accepted by macOS Gatekeeper before installing.
        spctl --assess --type execute "$mount/Docker.app"
        sudo "$mount/Docker.app/Contents/MacOS/install"
        cleanup
        trap - EXIT
    fi
    if [[ -d /Applications/Docker.app ]]; then
        open -a Docker
        export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
    fi
    echo "Finish Docker Desktop's first-run setup and read/accept its terms if prompted."
    for ((i=0; i<60; i++)); do
        if command -v docker >/dev/null && docker info >/dev/null 2>&1; then break; fi
        sleep 5
    done
    command -v docker >/dev/null || fail "Docker CLI not found. Finish Docker Desktop setup and rerun."
    docker info >/dev/null 2>&1 || fail "Docker is not ready. Finish setup in Docker Desktop and rerun."
    runner=(docker)
elif [[ "$(uname -s)" == Linux ]]; then
    if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
        ask "Install Docker Engine and Compose using the system package manager?" || exit 1
        if command -v pacman >/dev/null; then
            sudo pacman -S --needed docker docker-compose
        elif command -v apt-get >/dev/null; then
            sudo apt-get update
            if apt-cache show docker-compose-v2 >/dev/null 2>&1; then
                sudo apt-get install docker.io docker-compose-v2
            elif apt-cache show docker-compose-plugin >/dev/null 2>&1; then
                sudo apt-get install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
            else
                fail "Compose v2 package not found. Follow https://docs.docker.com/engine/install/ then rerun."
            fi
        elif command -v dnf >/dev/null; then
            sudo dnf install moby-engine docker-compose
        else
            fail "Install Docker Engine and Compose v2 from https://docs.docker.com/engine/install/ then rerun."
        fi
        sudo systemctl enable --now docker
    fi
    runner=(docker)
    if ! docker info >/dev/null 2>&1; then
        echo "Docker is not accessible to this user; trying the system service with sudo."
        runner=(sudo docker)
        "${runner[@]}" info >/dev/null || fail "Start Docker (sudo systemctl start docker), then rerun."
    fi
else
    fail "Use install.cmd on Windows or install.sh on macOS/Linux."
fi

"${runner[@]}" compose version || fail "Docker Compose v2 is required."
[[ "$("${runner[@]}" info --format '{{.OSType}}')" == linux ]] || fail "Switch Docker to Linux containers."
"${runner[@]}" compose up --build -d
for ((i=0; i<30; i++)); do
    if curl --fail --silent --max-time 3 http://localhost:8080/api/state >/dev/null; then
        echo "Penny Protocol is ready at http://localhost:8080"
        if [[ "$(uname -s)" == Darwin ]]; then open http://localhost:8080; fi
        exit 0
    fi
    sleep 2
done
fail "Container started but API not responding. Run docker compose logs penny (with sudo if needed)."
