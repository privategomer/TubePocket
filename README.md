# TubePocket for Firefox

**[Download for Ubuntu](https://github.com/privategomer/TubePocket/releases/latest/download/TubePocket.deb)** · **[Download for Fedora](https://github.com/privategomer/TubePocket/releases/latest/download/TubePocket.rpm)**

Video downloads, simplified. Review a video, playlist, group of tabs or list of links in Firefox. Compare available qualities, check for duplicates and approve the files you want. The local helper verifies saved files and resumes accepted downloads after a restart. You can leave the panel closed.

## Get started

1. Open the package in your system software installer. On Fedora, check the signing key’s fingerprint against the owner’s independent release information before approving installation
2. Open **TubePocket** from Applications and choose **Set up TubePocket**
3. Follow the assistant to install Tampermonkey and copy your locally paired script into one Tampermonkey entry
4. Reload Firefox tabs, choose **Tampermonkey → Open TubePocket**, then check the connection, folder and permissions
5. Select a video and quality, check its filename and choose **Download**. Follow the transfer in **Queue** and find the file in **Completed**

[See installation and pairing with screenshots](docs/guide.md#get-started)

Use a supported Ubuntu or Fedora release with a systemd user session and a supported stable Firefox version. TubePocket supports the latest Ubuntu release and latest Ubuntu LTS, the latest two supported Fedora stable releases and the latest two Firefox stable major versions. Check [release support targets](docs/RELEASE.md#supported-versions). The package manager installs the helper dependencies. The setup assistant checks local codec support. Use a writable download filesystem that supports hard links.

Use TubePocket only where you have permission for automated access, downloading and retention. Keep your paired script and private installation files out of sync services and public reports.

## Common tasks

| I want to… | Start here |
| --- | --- |
| Save a video and choose its quality | [Download a video](docs/guide.md#download-a-video) |
| Download a playlist and check later for additions | [Download and maintain a playlist](docs/guide.md#download-and-maintain-a-playlist) |
| Gather open tabs or paste video links | [Collect open tabs](docs/guide.md#download-across-open-tabs) · [Paste links](docs/guide.md#download-pasted-links) |
| Work through a long list | [Manage large reviews](docs/guide.md#manage-large-reviews) |
| Find or upgrade files I already have | [Avoid duplicates](docs/guide.md#avoid-duplicates) |
| Choose names, folders and metadata | [Organize downloads](docs/guide.md#organize-downloads) |
| Pause, resume or troubleshoot a transfer | [Manage the queue](docs/guide.md#manage-the-queue) |
| Find, verify or delete saved videos | [Manage saved files](docs/guide.md#manage-saved-files) |
| Change the theme, panel or thumbnails | [Customize TubePocket](docs/guide.md#customize-tubepocket) |
| Check versions, update, repair or remove | [Maintain TubePocket](docs/guide.md#maintain-tubepocket) |

## Help and development

Use the [settings reference](docs/settings.md) for defaults and controls, and the [troubleshooting guide](docs/troubleshooting.md) for recovery. For [ordinary issues](https://github.com/privategomer/TubePocket/issues), include your TubePocket, Linux and Firefox versions, expected behavior and a synthetic example. Follow [SECURITY.md](SECURITY.md) for sensitive reports.

See [testing development builds](docs/development.md) for local kits, offline checks and returning to stable. See [build and publish](docs/RELEASE.md) for packages and corresponding source.

## License

TubePocket and its bundled themes are available under the [Freely Given License 1.0](LICENSE). See [NOTICE](NOTICE) for attribution and third-party terms. Releases provide matching editable source, build instructions and installation scripts. [GitHub Releases](https://github.com/privategomer/TubePocket/releases)
