# TubePocket for Firefox

Review a video, a playlist or a whole group of tabs without leaving Firefox. TubePocket compares direct files and unencrypted HLS streams, picks the best quality it can confirm, and selects audio when available. **You decide what to download.** Choose a resolution in one picker or leave it on **Best available**. Manual controls remain available for ambiguous streams.

- Spot possible duplicates in your history and folders. Check qualities together and [approve upgrades in one review](docs/guide.md#check-and-upgrade-several-duplicates)
- Remove tags across a review, preview filenames and choose a destination once for videos that match the same folders
- Resume an approved batch from Queue without disturbing the videos you are reviewing
- Let the local Linux helper finish the queue even after Firefox closes. It checks each file and numbers new copies to keep existing files intact

[Install](#install) · [Update](#update) · [Common tasks](#common-tasks) · [Reference](docs/guide.md) · [Troubleshooting](docs/troubleshooting.md)

**Use TubePocket only where you have permission for automated access, downloading and retention.** TubePocket cannot verify a provider’s permission for you.

## Review and save

<table>
<tr>
<td width="48%" valign="top"><a href="docs/review.png"><img src="docs/review.png" alt="Videos review with Time and Money selected for the Pink Floyd folder and a 200 MiB estimate"></a></td>
<td valign="top">
<p><strong>1. Review the selection</strong></p>
<p>Open TubePocket on a video page or use <strong>Paste links</strong> for a batch. Review each video card, quality, filename and destination in <strong>Videos</strong>.</p>
<p>Expand <strong>Filename &amp; destination</strong> to see where each file will go. Here the <code>Pink Floyd</code> tag sends both videos to the same folder. The combined estimate is 200 MiB.</p>
<p><strong>2. Download the checked videos</strong></p>
<p>While collection continues, click <strong>Show selected</strong> to see checked videos across filters. <strong>Download N ready</strong> queues the ready selection you approved at that moment. Later results appear in <strong>Videos</strong> while transfers run in <strong>Queue</strong>.</p>
<a href="docs/progress.png"><img src="docs/progress.png" alt="Queue showing direct and HLS transfers at 60% and 40% with aligned byte counts, speeds and ETAs"></a>
<p><strong>3. Find your saves</strong></p>
<p>Check <strong>Completed</strong> for the final filenames, tag results and verification warnings.</p>
<a href="docs/saved.png"><img src="docs/saved.png" alt="Completed showing Time at 1080p with tags embedded and a verification warning for Money at 720p"></a>
</td>
</tr>
</table>

## Install

You need Linux, Firefox with [Tampermonkey](https://addons.mozilla.org/firefox/addon/tampermonkey/), Python 3.10 or newer at `/usr/bin/python3` and `/usr/bin/ffprobe`. Install `/usr/bin/ffmpeg` for HLS, embedded metadata and upgrades. Choose a download filesystem that supports hard links.

1. Extract TubePocket into a private, writable folder you intend to keep. Open a terminal there as your regular user
2. For on-demand startup with a systemd user session, run `/usr/bin/python3 pocket.py enable` once. For manual startup, run `/usr/bin/python3 pocket.py start` each session. Both prepare the paired script
3. Open the full userscript path printed by the command in a text editor. The file is named `TubePocket.user.js` in the `private` subfolder of your TubePocket installation. In Tampermonkey, choose **Create a new script**, replace the template with the entire file and save
4. Reload an authorized HTTPS page and choose **Tampermonkey → Open TubePocket**. Open **Settings → Connection & permissions** to check the destination and acknowledge permission. Return to **Videos** to review

Keep `private/` and the installed script out of sync services and public reports. They contain your pairing key. The helper listens on `127.0.0.1:38647`. The script can run on all HTTPS sites. By default you open it on each page. See [automatic checks and privacy](docs/guide.md#automatic-checks-and-privacy).

## Engine controls

Run these commands from the installation folder. The browser uses the same loopback port in both modes.

| Command | Result |
| --- | --- |
| `python3 pocket.py status` | Shows the version, engine, startup mode and rollback availability without waking an idle engine |
| `python3 pocket.py stop` | Waits for shutdown, disables the on-demand socket across logins and checks that the port is free |
| `python3 pocket.py start` | Starts the helper and restores on-demand startup if you previously used `enable` |
| `python3 pocket.py restart` | Checks shutdown and port release before starting again |

During normal on-demand use the helper can exit when idle and the socket stays available. After an explicit stop, opening a panel cannot restart it. A manual installation stays manual.

To stop or restart with unfinished downloads, choose **Pause queue**. Wait for reviews, submissions, verification and saving to finish. Check that `python3 pocket.py status` shows **Queue paused**, **0 active** and no save warning. Waiting, held and failed jobs can stay in the queue.

**Stopping discards partial downloads and retry tickets.** Finish any transfers whose progress you need first. TubePocket saves [one choice per video ID](docs/guide.md#queue-and-recovery) separately from your review draft. Recovered downloads start over after you check destinations and approve them again.

## Update

1. Finish or [pause the queue](#engine-controls), close the panels and run `/usr/bin/python3 pocket.py stop` from the installation folder. If [an older helper refuses to stop](docs/troubleshooting.md#stopping-with-a-paused-queue), leave the files in place until shutdown succeeds
2. Replace the program files in the same folder, **keeping `private/` intact**
3. Run `/usr/bin/python3 pocket.py prepare`. Open the file at the full path printed by the command, copy its contents into the existing Tampermonkey entry and save
4. Run `/usr/bin/python3 pocket.py start` to resume. Reload the tabs and open TubePocket. Check the version, connection and folder. [Review any unfinished choices](docs/guide.md#queue-and-recovery) and resume the queue when ready

### Upgrading from 1.8.0 to 1.9.0

Update the helper and the Tampermonkey entry together. Your settings and transfer limits stay the same. Expand **Advanced** in **Video quality & review**, **Duplicates & upgrades** or **Queue & speed** for lookup, scan and stream options.

- **Queue → Resolve issues (N)** replaces **Review & resume**. Only failures and interrupted or saved choices needing attention appear. Use **Resume queue** or the individual controls for deliberately paused work
- Direct files and HLS streams show bytes, speed and ETA in the same columns. Expand a transfer and open **Diagnostics** to see where it spends time. **Open source** is available throughout Queue when the helper has a verified page
- In **Videos**, use **Dismiss** on an unavailable card or **Actions → Dismiss → Unavailable** across filters. **Undo** restores the last dismissal

Before returning to 1.8.0, finish your reviews or discard drafts you no longer need. Some 1.9.0 drafts contain extra fields for unavailable videos and attention links. While such a draft is present, 1.8.0 cannot load or save reviews. Reinstall 1.9.0 to reopen the draft.

### Test a development build in place

Ask the lead agent for a [verified test kit](docs/development.md) or prepare one yourself. Keep the same installation and Tampermonkey entry. The kit handles shutdown, replacement and startup for you. The only file you copy is the generated userscript, after deployment.

Keep the trusted build kit outside the installation. Finish jobs and retries or [stop with a paused queue](docs/troubleshooting.md#stopping-with-a-paused-queue) first. Close the panels and run this command **from the existing paired TubePocket folder**. Substitute the path to the kit.

```bash
python3 -I /path/to/kit/deploy.py
```

The script checks the kit checksums, pairing and systemd registration. It also works with older paired installations that have no updater. It leaves the service registration and pairing key in place. Add `--check` for a read-only preview.

The updater verifies the package, checks for unfinished work, stops the engine, protects the original runtime and all of `private/`, and prepares the paired script. It verifies the installed files and restores the previous engine mode. If the helper stayed stopped, run `/usr/bin/python3 pocket.py start` after deployment. The panel and `python3 pocket.py status` show a short development ID alongside the release number.

Open the full userscript path printed by the deployment command. Copy the file’s contents into the **existing** Tampermonkey entry, save and reload the tabs. You can find the path again with `python3 pocket.py status`. Check the version, destination and history. Keep using this folder and entry for subsequent builds. Each application keeps the same original backup.

Keep the kit for recovery. If deployment is interrupted, repeat the same command with `--recover`.

To return to the original, finish jobs and retries, close panels and run `python3 update.py rollback`. Replace the same Tampermonkey entry again. Rollback restores the original private directory as a unit. Newer data stays in the printed recovery directory. Downloaded media and Tampermonkey preferences are outside the backup. Use disposable media for tests.

Keep `.tubepocket/` as private as `private/`. If the installation is a Git checkout, [check which files deployment changes](docs/troubleshooting.md#git-status-after-testing) before doing any Git work there. See [development build troubleshooting](docs/troubleshooting.md#development-builds) for older installations, interruptions and service conflicts.

## Common tasks

| Goal | What to do |
| --- | --- |
| Review several pages | Choose **Collect tabs** for normal Firefox windows or **Paste links** for mixed public video links. Open a playlist in its own tab and choose **Videos** |
| Skip likely copies | Add folders with **Settings → Duplicates & upgrades → + Add folder**. Check **Needs attention** for uncertain matches. Use **Actions → Dismiss → Up-to-date** for confirmed duplicates or **Already queued** for active and waiting jobs. **Undo** restores the last dismissal |
| Upgrade a local video | In **Folder candidates**, click **Check quality**, then **Upgrade to 1080p** if offered. By default, TubePocket removes selected older copies after verifying the upgrade. Uncheck the removal option to keep both versions. When you verify a playable save later, the same choice applies. Check the permanent count first and use **Completed → Finish upgrades** for exceptions. [See the safeguards](docs/guide.md#upgrade-an-existing-video) |
| Check and upgrade several copies | Choose **Videos → Actions → Review upgrades** to start missing checks. Confirm the matches you recognize, check destinations and the permanent removal count, then choose **Queue selected upgrades** |
| Link an existing file to its page | In **Folder candidates**, choose [Add source tags](docs/guide.md#add-source-tags-to-an-existing-video). Confirm one file to replace it with a verified tagged copy. No backup is kept |
| Name files consistently | Under **Videos → Actions → Filename pattern**, try `{author\|\|uploader\|\|site} - {title}{? ({date})} [{quality}]`. Missing dates omit their parentheses and spacing |
| Sort by tag | In **Settings → Folders & filenames → Route downloads by tag**, map `Pink Floyd` to an existing `Pink Floyd` subfolder. In **Edit review tags**, merge `Pink Floyd`, click **Apply tags** and check each destination |
| See artwork | Turn on **Settings → Tabs & appearance → Show video thumbnails** to request images for visible and nearby cards. It starts off |
| Return to the player | Choose **View video** or click the thumbnail. If several matching tabs are open, select one |
| Resume an interrupted review | In **Videos**, choose **Resume review** to recover progress and edits. Recheck sources and grant any replacement approval again |
| Keep a playable file that failed verification | Under **Settings → Video quality & review → Playable unverified files**, choose **Save separately** for a copy listed in Queue or **Save normally with a warning** for a regular save listed in Completed. [Compare the three choices](docs/guide.md#playable-unverified-files) |
| Resume unfinished downloads | Choose **Queue → Resolve issues (N)**, check the selection and permanent removal count, then **Start selected**. [See what carries over](docs/guide.md#queue-and-recovery) |
| Choose where downloads are processed | In **Settings → Folders & filenames**, check **Temporary processing folder** and available space. Clear the field for automatic selection |
| Retry a failed review | Choose **Retry** on a recoverable video card. Use **Open source** if the page needs playback or another action in Firefox |
| Retry a failed stream | In **Queue**, choose **Restart**. TubePocket can [refresh expired streams](docs/guide.md#queue-and-recovery) with the original tab closed |
| Revisit a video | Choose **Open source** on a **Queue** or **Completed** row when a verified page is available. Right-click for **Copy URL** |

## Help and development

See the [control reference](docs/guide.md) and [troubleshooting guide](docs/troubleshooting.md). For [ordinary issues](https://github.com/privategomer/TubePocket/issues), include your TubePocket, Linux and Firefox versions, expected behavior and a synthetic example. Follow [SECURITY.md](SECURITY.md) for sensitive reports.

Run offline tests with `node tests/filename_contract.cjs`, `node tests/review_contract.cjs`, `/usr/bin/python3 -B -m unittest discover -s tests` and `/usr/bin/python3 -B tests/browser_check.py`. Firefox checks use geckodriver, FFmpeg and disposable profiles. Edit `pocket.template.js` for script changes. [VERSION](VERSION) sets the release number.

## License

You may use, modify and share the source under the [noncommercial source license](LICENSE). The separate artwork notice applies to images and icons. Display the artwork only within TubePocket. Exclude it from redistribution unless you have separate permission.
