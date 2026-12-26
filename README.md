# TubePocket for Firefox

Review a video, a playlist or a whole group of tabs without leaving Firefox. TubePocket compares direct files and unencrypted HLS streams, picks the best quality it can confirm, and selects audio when available. **You decide what to download.**

- Spot possible duplicates in your history and folders. Inspect matching paths before saving another copy
- Preview filenames, edit tags for a batch or a single video, and send tagged videos to different folders
- Let the local Linux helper finish the queue even after Firefox closes. It verifies each file before saving and numbers new copies to keep existing files intact

[Install](#install) · [Update](#update) · [Common tasks](#common-tasks) · [Reference](docs/guide.md) · [Troubleshooting](docs/troubleshooting.md)

**Use TubePocket only where you have permission for automated access, downloading and retention.** TubePocket cannot verify a provider’s permission for you.

## Review and save

<table>
<tr>
<td width="48%" valign="top"><a href="docs/review.png"><img src="docs/review.png" alt="Videos review with two travel videos selected for Trips, a similar filename in Archive and a 200 MiB estimate"></a></td>
<td valign="top">
<p><strong>1. Review the selection</strong></p>
<p>Open TubePocket on a video page or use <strong>Paste links</strong> for a batch. Check the quality, audio, filename and destination in <strong>Videos</strong>.</p>
<p>The <code>travel</code> tag sends both videos to Trips. TubePocket found a similar filename in Archive. Expand <strong>Folder candidates</strong> to see the matching path or uncheck that video to skip it.</p>
<p><strong>2. Download the checked videos</strong></p>
<p>Click <strong>Download</strong> to approve the selection. Follow each transfer in <strong>Queue</strong>.</p>
<a href="docs/progress.png"><img src="docs/progress.png" alt="Queue showing both transfers to Trips at 60% and 40%, with speed, time remaining and pause controls"></a>
<p><strong>3. Find your saves</strong></p>
<p>Check <strong>Completed</strong> for the final filenames and whether TubePocket embedded your tags.</p>
<a href="docs/saved.png"><img src="docs/saved.png" alt="Completed showing Ridge walk at 720p and Lake at sunrise at 1080p, both saved with tags embedded"></a>
</td>
</tr>
</table>

## Install

You need Linux, Firefox with [Tampermonkey](https://addons.mozilla.org/firefox/addon/tampermonkey/), Python 3.10 or newer at `/usr/bin/python3` and `/usr/bin/ffprobe`. Install `/usr/bin/ffmpeg` for HLS or embedded metadata. Choose a download filesystem that supports hard links.

1. Extract TubePocket into a private, writable folder you intend to keep. Open a terminal there as your regular user
2. For on-demand startup with a systemd user session, run `/usr/bin/python3 pocket.py enable` once. For manual startup, run `/usr/bin/python3 pocket.py start` each session. Both prepare the paired script
3. Open `private/TubePocket.user.js` in a text editor. In Tampermonkey, choose **Create a new script**, replace the template with the entire file and save
4. Reload an authorized HTTPS page and choose **Tampermonkey → Open TubePocket**. In **Settings**, check for **Connected**, confirm your download folder and acknowledge permission. Return to **Videos** to review

Keep `private/` and the installed script out of sync services and public reports. They contain your pairing key. The helper listens on `127.0.0.1:38647`. The script can run on all HTTPS sites. By default you open it on each page. See [automatic checks and privacy](docs/guide.md#automatic-checks-and-privacy).

## Update

1. Let the queue finish. When idle, close the panels and run `/usr/bin/python3 pocket.py stop` from the installation folder
2. [Back up the stopped installation](docs/troubleshooting.md#updating-and-restoring-a-backup) securely. Update the program files together in the same folder, **keeping `private/` intact**
3. Run `/usr/bin/python3 pocket.py prepare`. Replace the contents of the existing Tampermonkey entry with the regenerated `private/TubePocket.user.js` and save
4. For manual startup, run `/usr/bin/python3 pocket.py start`. Reload the tabs and open TubePocket. Check the version, connection and folder. [Review any unfinished choices](docs/guide.md#queue-and-recovery) and resume the queue when ready

## Common tasks

| Goal | What to do |
| --- | --- |
| Review several pages | Open TubePocket in each loaded tab, then choose **Collect tabs**. Or use **Paste links** on the same site or **Review playlist** when offered |
| Skip likely copies | Add folders in **Settings → Check for duplicates in**. Use **Needs attention** to inspect matches or **Uncheck matches** to skip them together |
| Name files consistently | Under **Videos → Filename pattern**, try `{author\|\|site} - {title} [{quality}]`. If the author is blank, the site fills in |
| Sort by tag | In **Settings → Route downloads by tag**, map `travel` to an existing `Trips` subfolder. In **Edit review tags**, merge `travel`, click **Apply tags** and check each destination |
| Revisit a video | In **Completed**, choose a remembered address and click **Open source page** when available |

## Help and development

See the [control reference](docs/guide.md) and [troubleshooting guide](docs/troubleshooting.md). For [ordinary issues](https://github.com/privategomer/TubePocket/issues), include your TubePocket, Linux and Firefox versions, expected behavior and a synthetic example. Follow [SECURITY.md](SECURITY.md) for sensitive reports.

Run offline tests with `/usr/bin/python3 -B -m unittest discover -s tests` and `/usr/bin/python3 -B tests/browser_check.py`. Firefox checks use geckodriver, FFmpeg and disposable profiles. Edit `pocket.template.js` for script changes. [VERSION](VERSION) sets the release number.

## License

You may use, modify and share the source under the [noncommercial source license](LICENSE). The separate artwork notice applies to images and icons. Display the artwork only within TubePocket. Exclude it from redistribution unless you have separate permission.
