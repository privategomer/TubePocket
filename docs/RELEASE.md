# Build and publish TubePocket

Build Ubuntu `.deb` and Fedora `.rpm` packages from the same runtime archive. The native packages install the desktop launcher, GTK setup assistant, initial runtime and trusted release public key. Setup creates the active runtime and pairing under the desktop user's account. Each release includes the matching editable source, [LICENSE](../LICENSE) and [NOTICE](../NOTICE).

## Supported versions

At each release, check the latest Ubuntu release and the latest Ubuntu LTS, the two latest supported Fedora releases, and the two latest Firefox stable major versions. Use the latest maintenance updates available for each supported version. For 1.10.0, verify Ubuntu 26.10 and 26.04 LTS, Fedora 45 and 44, and Firefox 162 and 161. [Ubuntu release cycle](https://ubuntu.com/about/release-cycle) · [Fedora FFmpeg Free releases](https://packages.fedoraproject.org/pkgs/ffmpeg/ffmpeg-free/) · [Firefox release history](https://product-details.mozilla.org/1.0/firefox_history_major_releases.json)

Ubuntu resolves FFmpeg and FFprobe from `ffmpeg`. Fedora resolves them from `ffmpeg-free`. The setup assistant checks the installed decoders. Saves or processing can be limited by the codecs the distribution provides.

## Prepare artifacts

Build as a regular user on a machine with Python 3.10 or later, Git, `dpkg-deb`, `rpmbuild` and GnuPG. The build runs offline. `VERSION` supplies the application and package version. Use a clean checkout of the reviewed release commit and a new output directory outside the checkout.

Use the dedicated release signing key. Confirm its full fingerprint against the owner's independent key record. Export its public key to a private staging location. The following commands use absolute paths supplied through `RELEASE_PUBLIC_KEY` and `RELEASE_ASSETS`, and the reviewed commit in `RELEASE_REVISION`.

```sh
gpg --output "$RELEASE_PUBLIC_KEY" --export "$RELEASE_FINGERPRINT"
/usr/bin/python3 -B packaging/build.py \
  --release-key "$RELEASE_PUBLIC_KEY" \
  --fingerprint "$RELEASE_FINGERPRINT" \
  --revision "$RELEASE_REVISION" \
  --output "$RELEASE_ASSETS"
```

The builder verifies the public key and fingerprint, produces both package types and generates `TubePocket-runtime.tar.gz`, `TubePocket-release.json`, `TubePocket-source.tar.gz` and `SHA256SUMS`. The manifest binds the version, the source commit, the minimum launcher ABI and the size and checksum of the runtime. To rebuild a native package from the editable source archive, run the same build from the extracted source, omit `--revision` and select `--format deb` or `--format rpm`.

On the signing machine, use RPM 6 with `rpmsign` and GnuPG. Keep the secret key on that machine. After reviewing the assets, sign the RPM itself. Fedora 45 checks its embedded signature at installation. Signing changes the package bytes, so recreate the checksum list before signing it. The runtime manifest covers the unchanged runtime archive.

```sh
set -eu
cd "$RELEASE_ASSETS"
sha256sum -c SHA256SUMS
rpmsign --define "_openpgp_sign_id $RELEASE_FINGERPRINT" --addsign TubePocket.rpm
sha256sum TubePocket-release.json TubePocket-runtime.tar.gz TubePocket-source.tar.gz TubePocket.deb TubePocket.rpm > SHA256SUMS
sha256sum -c SHA256SUMS
gpg --local-user "$RELEASE_FINGERPRINT" --output TubePocket-release.json.sig --detach-sign TubePocket-release.json
gpg --local-user "$RELEASE_FINGERPRINT" --output SHA256SUMS.sig --detach-sign SHA256SUMS
gpgv --keyring "$RELEASE_PUBLIC_KEY" TubePocket-release.json.sig TubePocket-release.json
gpgv --keyring "$RELEASE_PUBLIC_KEY" SHA256SUMS.sig SHA256SUMS
```

Publish the public key in ASCII armor and its full fingerprint through the owner’s independent release channel. In each disposable Fedora desktop, confirm that fingerprint before trusting the key in the system package manager. With the key trusted, run `rpmkeys --define '_pkgverify_level all' --checksig TubePocket.rpm` and require successful digest and signature verification before installation.

Native package installation starts the trust relationship for automatic updates. Use the official release assets and compare the public key's fingerprint with the value the owner published through an independent channel before relying on a signature. If a release requires a new launcher, package the updated verifier and runtime before publishing its higher minimum launcher ABI.

## Verify the packages

Use disposable Ubuntu and Fedora desktops with Firefox and a systemd user session. Confirm the assets carry the expected version, launcher, trusted verifier and public key, initial runtime, update timer, desktop entry, icon, license and notices. Use synthetic media and separate profiles.

1. Open the native package in the system software installer and approve the installation. Check that the package manager resolves Python, GTK, FFmpeg, FFprobe, GnuPG verification and systemd dependencies
2. Open TubePocket from the applications menu and choose **Set up TubePocket**. Confirm the paired script is in the user's private installation, the local socket is ready for on-demand startup and the daily update timer is enabled. The timer wakes periodically to retry a verified update waiting for the helper to go idle. Release discovery is limited to one automatic check per day
3. Follow the assistant to pair in Tampermonkey. Reload a fixture page and open TubePocket. Confirm the helper connection, selected download folder and permissions, then save a fixture video
4. Open the assistant again and repair the installation. Confirm pairing, history, saved choices and startup mode still match. Repeating setup or reinstalling the same native package should preserve the active installation
5. Present a signed newer runtime through the release test fixture. Check the timer and on-launch fallback, idle activation, paused-queue preservation, blocked updates during active work, and recovery after a failed activation. Confirm Settings guides you to replace the existing Tampermonkey entry
6. Choose **Remove TubePocket** in the assistant. Check that the local helper and update timer are disabled and the runtime, pairing, history and downloads remain available. Remove the native package from the software installer. Install it again and choose **Set up again** to verify the retained data can be reused

If an activation is interrupted, use **Repair installation** before attempting another update. Repair reinstalls the bundled runtime when it matches the active stable version and regenerates the paired script. Repair can replace missing helper modules from the matching package. Keep the version record and private pairing key intact. If the installed version is newer than the package, obtain a matching package first. To remove the helper before uninstalling without a desktop window, run `/usr/bin/tubepocket --remove` as the desktop user.

## Publish

The repository owner checks third-party permissions and attribution for the material in the release, verifies the protected merge, signs the assets, creates the version tag on the reviewed commit and prepares a draft on [GitHub Releases](https://github.com/privategomer/TubePocket/releases). Attach these exact files.

- `TubePocket.deb`
- `TubePocket.rpm`
- `TubePocket-runtime.tar.gz`
- `TubePocket-release.json`
- `TubePocket-release.json.sig`
- `TubePocket-source.tar.gz`
- `SHA256SUMS`
- `SHA256SUMS.sig`

Check the draft's target commit, version, release notes, attached files and corresponding source. The owner publishes it as the latest stable release after acceptance. Confirm Firefox setup instructions and the Ubuntu and Fedora links lead to the intended assets. Download the published assets independently and repeat the signature and checksum checks.
