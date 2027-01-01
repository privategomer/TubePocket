#!/bin/bash
# Provision dependencies, then perform the full rehearsal with networking disabled.
set -euo pipefail
if [[ $# != 1 ]]; then
    echo "Usage: bash tests/platform_check.sh DISTRIBUTION_IMAGE" >&2
    exit 2
fi

image=$1
case "$image" in
    docker.io/library/ubuntu:26.04|docker.io/library/ubuntu:26.10)
        format=deb
        provision='apt-get -o Acquire::Retries=2 update && DEBIAN_FRONTEND=noninteractive apt-get -y --no-install-recommends install python3 python3-gi gir1.2-gtk-3.0 ffmpeg gpg gpg-agent gpgv ca-certificates systemd dbus-user-session git passwd'
        ;;
    registry.fedoraproject.org/fedora:44|registry.fedoraproject.org/fedora:45)
        format=rpm
        provision='dnf -y --setopt=install_weak_deps=False install python3 python3-gobject gtk3 gobject-introspection ffmpeg-free gnupg2 /usr/bin/gpgv ca-certificates systemd dbus-broker git rpm-build rpm-sign shadow-utils'
        ;;
    *)
        echo "Unknown platform image $image. Select an Ubuntu or Fedora image from tests/checks.py." >&2
        exit 2
        ;;
esac

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
if [[ -n $(git -C "$root" status --porcelain=v1 --untracked-files=all) ]]; then
    echo 'Run platform acceptance from a clean checkout of the revision to test.' >&2
    exit 1
fi
revision=$(git -C "$root" rev-parse --verify HEAD)
scratch=$(mktemp -d -t tube-ci-platform.XXXXXXXX)
tag="localhost/tubepocket-ci:${scratch##*.}"
container=
cleanup() {
    if [[ -n "$container" ]]; then
        podman stop --time 8 "$container" >/dev/null || true
        podman rm --force "$container" >/dev/null || true
    fi
    podman image rm "$tag" >/dev/null 2>&1 || true
    if [[ -f "$scratch/source.bundle" ]]; then rm -- "$scratch/source.bundle"; fi
    if [[ -d "$scratch/media" ]]; then
        for fixture in "$scratch"/media/*; do
            if [[ -f "$fixture" ]]; then rm -- "$fixture"; fi
        done
        rmdir -- "$scratch/media"
    fi
    rmdir -- "$scratch"
}
trap cleanup EXIT

# The dependency image has an empty build context and no project credentials.
printf 'FROM %s\nRUN %s\n' "$image" "$provision" |
    podman build --file - --pull=missing --tag "$tag" "$scratch"
/usr/bin/python3 -I -B "$root/tests/platform_check.py" media-fixtures "$scratch/media"
git -C "$root" bundle create "$scratch/source.bundle" HEAD
container=$(podman run --detach --pull=never --network none --systemd=always "$tag" /sbin/init)
podman cp "$scratch/source.bundle" "$container:/tmp/source.bundle"
podman exec "$container" mkdir /fixture
podman cp "$scratch/media" "$container:/fixture/media"
podman exec --interactive "$container" /bin/bash -es -- "$revision" "$format" <<'CONTAINER'
set -euo pipefail
revision=$1
format=$2
chmod -R a+rX /fixture/media
git clone --no-checkout /tmp/source.bundle /fixture/source
git -C /fixture/source checkout --detach "$revision"
source=/fixture/source
assets=/fixture/assets
/usr/bin/python3 -I -B "$source/tests/platform_check.py" prepare "$assets" "$format"
chmod -R a+rX "$assets"
timeout 45 systemctl is-system-running --wait || systemctl --failed
if [[ "$format" == deb ]]; then
    install_package() { dpkg -i "$assets/packages/TubePocket.deb"; }
    remove_package() { dpkg -r tubepocket; }
else
    # Only this disposable container trusts the temporary test signing key.
    rpmkeys --import "$assets/fixture-public.asc"
    rpmkeys --define '_pkgverify_level all' --checksig "$assets/packages/TubePocket.rpm"
    install_package() { rpm -Uvh --replacepkgs "$assets/packages/TubePocket.rpm"; }
    remove_package() { rpm -e tubepocket; }
    # Fedora's systemd user manager inside a container needs this session variable.
    mkdir -p /run/systemd/system/user@1201.service.d
    printf '[Service]\nEnvironment=XDG_RUNTIME_DIR=/run/user/1201\n' \
        >/run/systemd/system/user@1201.service.d/fixture.conf
    systemctl daemon-reload
fi
install_package
useradd --uid 1201 --user-group --create-home --shell /bin/bash fixture
systemctl start user@1201.service || { journalctl -u user@1201.service -n 30; exit 1; }
cd /home/fixture

as_user() {
    /usr/bin/python3 -I -B -c '
import os
import sys
os.setgroups([])
os.setgid(1201)
os.setuid(1201)
os.execvp("env", ["env", "-i", "PATH=/usr/bin:/bin", "LANG=C.UTF-8", *sys.argv[1:]])
' HOME=/home/fixture USER=fixture LOGNAME=fixture XDG_RUNTIME_DIR=/run/user/1201 \
        DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1201/bus "$@"
}
rehearse() {
    as_user /usr/bin/python3 -I -B "$source/tests/platform_check.py" installed "$assets" "$1" ||
        { journalctl -n 30; exit 1; }
}
rehearse fresh
install_package
rehearse reinstall
remove_package
test ! -e /usr/bin/tubepocket
install_package
rehearse restore
remove_package
test ! -e /usr/bin/tubepocket
CONTAINER
