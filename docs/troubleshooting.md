# TubePocket troubleshooting

[Install and common tasks](../README.md) · [Settings reference](settings.md)

## Installation and codecs

- Install the package for your distribution through its software installer. Check [supported Ubuntu, Fedora and Firefox versions](RELEASE.md#supported-versions)
- Open **TubePocket** from Applications and choose **Set up TubePocket**. If the setup check identifies a missing decoder, check the FFmpeg codecs available for your distribution and repeat setup after installing the needed support
- If downloading works but saving fails, check **Queue → Transfer details** for the failed stage. Check free space on the temporary processing and download filesystems. The download folder must also support hard links

## Helper connection

- For **Offline**, open **TubePocket** from Applications and check the installation status. Choose **Repair installation** if reported. Make sure the only enabled TubePocket entry in Tampermonkey contains the local script from **Copy paired script**, then reload the affected tabs
- For **Download folder unavailable**, mount the drive or network share and choose **Settings → Connection & permissions → Check download folder again**. For more about a rejected route or comparison folder, see [Folders and files](#folders-and-files)
- The native installation starts the helper on demand. A listening user socket and an idle helper service are normal. For a manually managed installation, use `python3 pocket.py status` in its installation folder. **Suspended** means you need `python3 pocket.py start`
- If there are two installations, check which path is registered before generating another paired script or changing the service. For a diagnosis, `systemctl --user cat tubepocket.service tubepocket.socket` identifies the registered executable and listener. Keep both folders until you have identified the installation with your history and pending choices

## Updates and repair

| What you see | What to do |
| --- | --- |
| **Ready when idle** | Let active transfers, reviews and processing finish. Check for paused transfers with partial data or outstanding retries before resuming the update |
| **Native package required** | Install the current [Ubuntu or Fedora package](../README.md) through your software installer, then open the assistant |
| **Browser update required** | Open **TubePocket** from Applications, choose **Copy paired script**, replace the entire existing Tampermonkey entry and reload Firefox tabs |
| **Update failed** | Read the details in **Settings → Updates** and check the last entry in **Update history**. Fix the reported issue, confirm the current installation is connected and choose **Check now** |
| Interrupted setup or repair | Open the desktop assistant and choose **Repair installation**. When it finishes, check the helper connection and installed version before resuming work |
| **Development build** | Use **Return to stable** when ready, or [restore a protected snapshot](development.md#restore-the-original-snapshot) if you need the exact earlier runtime and private data |

For complete update, browser replacement and removal instructions, see [Maintain TubePocket](guide.md#maintain-tubepocket).

## Development builds

- [Build a fresh kit](development.md) from the development checkout. The short development ID identifies the runtime contents, including local edits. Checksums detect damage. Obtain the entire kit from a trusted source
- Run `python3 -I /path/to/new-kit/deploy.py` from the existing paired installation. The command checks the selected folder against any registered systemd units. A conflict leaves both copies alone. An older on-demand helper has up to 90 seconds to go idle. An older manual helper must be stopped using its own command after jobs finish. The script never kills an unidentified listener
- Leave the installed files in place before deploying. The verified backup includes the exact program files present before replacement. If the original had no updater, rollback removes the added tools. Keep the kit until you have checked the restored installation
- If the installation already has the updater, the standalone archive commands `python3 update.py package TubePocket-dev.tar.gz` in the development source and `python3 update.py apply TubePocket-dev.tar.gz` in the paired folder remain available
- [Apply or roll back](development.md#deploy-to-your-paired-installation) with a healthy queue and space for the original runtime, private data and temporary staging. Private data must be local ordinary files and folders on the same filesystem. Keep linked files and media collections outside these directories
- If interrupted, leave the folder and `.tubepocket/` intact. Fix space or permission errors and repeat the kit command with `--recover` from the same folder. This works even if the installed updater is missing. With a complete installed updater you can also use `python3 update.py recover`. Incomplete replacements are undone. A verified replacement resumes startup restoration. Check the resulting version and paired script before reopening panels. Keep the protected backup until restoration has been verified
- The protected original is in `.tubepocket/original/`. A successful rollback retires it after verification and keeps the newer private data under `.tubepocket/recovered-…/`. Keep these folders out of reports, shared storage and sync services. Never merge private directories or unpack a development archive over an installation

### Git status after testing

Deployment replaces runtime files in place and leaves the branch, Git index and `.gitignore` alone. A branch can be up to date with its remote while the installed files differ from that branch.

| What Git shows | What to do |
| --- | --- |
| `.tubepocket/` or `DEV_BUILD` | These are local recovery data and the build marker. Keep both in place. Older installations may lack the current ignore rules |
| Modified `pocket.py`, `pocket.template.js` or other tracked runtime files | Compare the changes with the kit and any work present before testing. Git still reports tracked files even when a pattern matches them |
| Untracked `engine.py` and `update.py` | A kit can add these modules to an older installation. They are required source files. Leave them visible and in place |

Run `git check-ignore -v -- .tubepocket/original/sha256 DEV_BUILD` to see which rules apply. If the installed checkout predates those rules, the two entries are `.tubepocket/` and `DEV_BUILD`, each on its own line in `.gitignore`. Preserve existing rules. The kit never updates that file.

Keep development commits in the source checkout. Avoid blanket staging, forced cleanup or restoring individual runtime files in the paired folder. Those operations can expose private state, lose edits or leave the helper and script on different builds. Use [the updater's rollback](development.md#restore-the-original-snapshot) to end a test series. It restores the files present before the first deployment, including any original local changes. Preserve any edits made since then separately before rolling back.

## Stopping with a paused queue

**Finish any retries or partial downloads you need first.** Both an explicit stop and an idle exit discard partial data and retry tickets. Leave the queue intact to keep your choices.

1. Choose **Pause queue**. Let active reviews, submissions, verification and saving finish. Run `python3 pocket.py status` from the installation folder. Look for **Queue paused** and **0 active**. Resolve any save warning before closing the panels
2. Run `python3 pocket.py stop`. Older helpers count waiting and held jobs as unfinished even when paused. If yours refuses for that reason, leave the queue paused, quit Firefox completely and allow at least 60 idle seconds. Confirm **Idle** or **Stopped** with `python3 pocket.py status`. If still running, leave the installation intact. For a manual file update, run `python3 pocket.py stop` again once idle to disable on-demand startup
3. For a development kit, repeat `deploy.py --check` and proceed only when it passes. After [updating](guide.md#maintain-tubepocket), run `python3 pocket.py start` if the helper stayed stopped
4. Choose **Queue → Resolve issues (N)**. [Check recovered choices](guide.md#queue-and-recovery), verify destinations and permanent removals, then choose **Start selected**. An unfinished Videos draft stays separate

## Review and missing choices

- If a value shows as **Unsaved**, choose **Fix setting** beneath **Settings → Connection & permissions** to open its group and focus the field. Read the validation hint and enter a value within the stated limits. Other valid changes can still save
- If selected videos seem to be missing, read the count beside **Download** and choose **Show selected**. **Select visible** applies only to the current filter. While collection runs, **Download N ready** includes only the checked videos ready when you click
- If a group download stops partway, choose **Queue → Resolve issues (N)**. The helper checks accepted submissions even if the reply never reached Firefox. Check **Completed** before manually repeating a download
- If **Make optional** reports invalid syntax, select a complete field fragment and its punctuation, then apply the action again. Optional groups use `{? ... }`, cannot nest, and are included only when all their fields have values. A bad edit does not replace the saved valid pattern
- If a local panel theme is missing, check that its three files are under the paired runtime's `private/themes/<id>/` folder and that its ID differs from the bundled themes. Open **Settings → Tabs & appearance** again or refresh the tab. [Check the file format and naming rules](settings.md#local-themes)
- If video artwork does not appear, check **Settings → Tabs & appearance → Show video thumbnails**. It defaults off, and no artwork requests are made while off. When enabled, missing artwork does not prevent download review
- If **View video** offers several tabs, choose the one you want. A suspended or closed tab may require **Open in new tab**. Confirm Tampermonkey granted `window.focus` after updating
- Use **Redetect** if the page changed. If a batch misses a source that requires playback, open TubePocket on the original page. Open **Needs attention** and use **Copy URLs** to keep the outstanding links before leaving the review
- **Public page gone · HTTP 410** means the host returned Gone for the page itself. Check the original link number. Choose **Open source** on the error card to visit a validated public page. A media link failure happens later and may be recoverable with a new stream
- **Source list incomplete** means that higher qualities may still be unchecked. **Recheck quality** refreshes that card without starting the whole playlist over. A listed resolution alone cannot confirm a working download
- An increasing seconds counter means the review is still waiting on that item. TubePocket automatically retries a transient page failure once. If the card still reports a timeout, use **Retry**. Choose **Open source** when the page needs interaction. **Settings → Video quality & review → Advanced → Same-site lookup delay (seconds)** spaces actual page reads across tabs. If the site returns HTTP 429, wait for the rate limit to clear before starting another review
- **Collect tabs** stays above the scrolling list. In a tab review, use **Refresh** or **Back to page**. Private windows show a disabled control. If it is missing in an ordinary Firefox container, update the paired script and reload the tab
- For a saved choice with an unavailable link, open its source page when offered and choose **Retry** in **Resolve issues (N)**. Use **Forget saved choice** to remove just that choice
- If a playlist reports 398 but returns 392 unique links, the remaining six have no confirmed public addresses. The counter alone cannot establish why they are missing. Raise **Settings → Video quality & review → Advanced → Maximum videos per review** to at least the reported total. Keep the original review open for automatic retry
- If **Collect tabs** reports live tabs only, check that one normal Firefox profile is running and has written its session checkpoint. Leave Videos open for an automatic update or choose **Refresh**. You can also paste a public video link
- If the launcher has disappeared, choose **Open TubePocket** in Tampermonkey. Check the hostname exclusion if the panel stays hidden on later visits
- **Close ineligible (0)** means no eligible row has a live tab link. A Firefox session address can identify a video, but the same address can be open in several containers. Unloaded tabs and some loaded HLS-only pages supply no close token. Unavailable links and pages awaiting manual review do not count. Review those tabs in Firefox
- For a linked tab that stayed open after saving, check its panel, confirm the script has the Tampermonkey tab-close grant, and keep the tab loaded. Reloading the page drops the existing link to that transfer

## Automatic download recovery

Open the message at the bottom of the panel. **Status** shows which site is waiting and whether you need to act. Avoid submitting the same video again. Leave the helper running to keep partial data and the countdown.

| Response during download | What happens next |
| --- | --- |
| **401 or 403** | The site cools down. When possible, TubePocket checks the approved public page once for a different media link. A refusal alone does not prove the link expired. Without a suitable replacement, that download fails and the next distinct video can try. A refusal on the page itself or three distinct refused videos requires manual review |
| **404 or 410** | Only this download waits. TubePocket can check for new media after 5 to 10, 10 to 20, 20 to 40 and 40 to 80 seconds. The five-minute limit includes requests. Recovery stops early if the public page is gone, the video changes or you withdraw permission |
| **412** | The existing [site name retry](#stream-checks-and-transfers) applies. It also covers a qualifying first video segment returning 410 |
| **429 or 503** | TubePocket retries the interrupted download first. The four waits range from 30 to 60 seconds, 1 to 2 minutes, 2 to 4 minutes and 4 to 8 minutes. A fifth consecutive failure requires manual review |

For a manual hold, check the site's availability and your permission to download. If both are in order, choose **Resume site** in **Status**. A longer server-requested wait still applies. Use **Resume queue** separately if you paused the whole queue. Check **Resolve issues** for individual failures. Restarting the helper ends the current cooldowns and requires confirmation of saved choices again.

## Stream checks and transfers

- For a slow download, expand the Queue row and open **Diagnostics**. Check the shared bandwidth limit and active readers. Compare a single transfer with concurrent ones. Request setup includes connecting and waiting for response headers. Network reads measure time waiting for data. Pacing shows the delay imposed by the application. Disk writes and reader coordination have separate counters. Compare how the counters change over the same interval
- A stream can receive data between segment completions. Watch the byte count and rate alongside the segment count. A large setup time alone cannot identify which network or server component is responsible. [Read the progress figures](guide.md#reading-transfer-progress)
- If **Resolve issues** is missing, there are no outstanding failures or saved choices to confirm. Use **Resume queue** or **Resume** on an individually paused job

- **Refreshing availability** shows the position of a selection that needs another check. If a request times out, check **Queue** before retrying. Keep the group review open while editing tags so the helper can retain its confirmed stream choices locally
- Open **Queue** to see whether a failure occurred during a direct request, playlist check, segment transfer, assembly or verification
- **Refreshing expired link** keeps the same queue position. A replacement must match the video identity, minimum, repeat permission and any fixed resolution. Older explicit HLS audio approvals also need to remain available. If no recoverable page was retained, review the original public video page. An expired standalone media URL may be impossible to renew
- **No usable replacement** means the helper revisited the public video page but could not confirm another source. Expand **Transfer details** to compare the requested and initially selected qualities, the original failure and later checks. After a successful save, look for the measured dimensions under **Verified file**. For example, a 1080p stream can have an unavailable segment and the last replacement can be below your 720p minimum. At **0 B**, the quality shown is the selection. TubePocket has no downloaded file to measure yet. With **Settings → Privacy & diagnostics → Show private helper events in Status** enabled, **Status → Recent helper events** shows what triggered the refresh while that event is still available
- A fresh manifest can still contain missing segments. Check [automatic download recovery](#automatic-download-recovery) before requesting another copy
- If processing stops, check free space and permissions in both **Settings → Folders & filenames → Temporary processing folder** and the download folder. A local timeout can mean slow storage. Check the stage times before restarting
- After an abrupt shutdown, a hidden `.tube-copy-…` file can remain on a destination without anonymous temporary files. TubePocket cleans up only copies it can still identify safely. Leave uncertain files alone while checking the completed download and originals
- **Resume** can reuse data when the source and retained content still match. **Restart** starts over and automatically rechecks an expired stream against its saved public page. If all segments arrived but the save failed, **Restart** also checks for fresh links. The segment count alone cannot confirm a successful save
- A fixed quality or audio choice still has to match. Click **Open source** in the failed row to choose another option. The control is disabled if TubePocket has no verified page for that video. After a helper restart, use **Queue → Resolve issues (N)** and approve the refreshed selection
- **Settings → Privacy & diagnostics → Retry with the site name after HTTP 412 or 410** retries once after a playlist returns HTTP 412 or the first video segment on the same host returns HTTP 410 before sending any media. Only that host gets the page origin and site-root referrer on the retry and later requests for that stream. During an automatic refresh, the helper starts anonymously again and keeps this retry option only for the validated video site. Turn this setting off to prevent automatic sharing. The separate **Share** option sends the site name from the first request to selected HLS hosts
- For **Media link · HTTP 412** in **Collect tabs** or **Paste links**, check **Settings → Privacy & diagnostics → Retry with the site name after HTTP 412 or 410**. With retry enabled, a supported video page supplies its own HTTPS site name. For example, a PH video collected from XH retries with the PH site name. A second rejection leaves that item unavailable. Open the original page to check it in Firefox
- If **Queue** reports that an HLS reader could not start, lower **Settings → Queue & speed → Advanced → Stream segments per video**, then retry
- If storage cannot reserve space before a transfer, free space or turn off **Settings → Queue & speed → Advanced → Reserve disk space before each download** on filesystems that do not support reservation
- If assembly fails after all segments arrive, check the error category in **Queue**. Allow disk space for the segments and output. TubePocket tries to correct some timestamp errors locally. If local recovery and eligible alternatives fail, review the original page and choose another stream
- A duration error measures the difference from the playlist unless the message names the other track. Reaching 100% means the transfer finished. The helper still has to check the assembled file
- For a confirmed source timing difference, the tracks may start up to 100 ms apart and finish up to three seconds apart. TubePocket checks original continuity, frames, content, relative timing and decoding, then checks again after embedding. When audio runs longer, the whole extra interval must be quiet. Check the timing note for the measured difference
- An oversized packet or backward timestamp points to a timing problem. A missing audio track is a separate failure. Check the track and segment in **Queue**. Automatic recovery looks for another representation while respecting fixed choices, permissions and your minimum
- Check **Settings → Video quality & review → Playable unverified files**. **Save separately** lists the retained path in Queue. **Save normally with a warning** lists the file and reason in Completed and counts it as downloaded. Expand the notice for individual tickets. Closing the notice leaves the warning on the result. Incomplete or undecodable transfers do not qualify. [See the retention choices and the 720p example](guide.md#playable-unverified-files)
- For portrait HLS, TubePocket uses the player's label when it matches the pixel height of the only resolution in the master playlist. A 500 × 1080 stream labeled 1080p passes a 720p minimum. Without that match, TubePocket uses the shorter side. A 1080 × 1920 stream labeled 1080p still gives `1080p` for `{quality}` and `1920` for `{height}`

## Folders and files

- Local checks expire independently after **Settings → Duplicates & upgrades → Advanced → File review lifetime (minutes)** (120 minutes by default). Use **Review upgrades** to recheck missing or expired measurements. Changing approved folders or permissions invalidates existing approvals. A source quality recheck alone cannot verify a local file
- If a draft cannot be saved, check free space and whether another tab changed it. Preserve an unreadable or newer `private/review-draft.json` before trying a compatible helper and script
- A similar filename still needs a quality check and confirmation. If several videos match the same path, compare the public source with the file and confirm on the correct card. Use **Needs attention** for unreadable copies and unresolved destinations
- If **Queue upgrade** or **Queue selected upgrades** reports a missing receipt, check **Queue** and **Completed** before retrying. The helper may have received the request even if Firefox missed the response
- If **Check quality**, **Add source tags** or **Upgrade** is missing, [update the helper and the Tampermonkey script](guide.md#maintain-tubepocket), reload the tab and confirm permission in **Settings → Connection & permissions**. Check that FFprobe and FFmpeg are installed. A filename match needs measurement before an upgrade can be offered
- If an upgrade keeps an older file, expand **Upgrade results** on the matching **Completed** card. Compare the tracks and metadata before removing anything yourself. A successful new download can coexist with a retained original

- Reconnect an unavailable download folder and choose **Settings → Connection & permissions → Check download folder again**. Confirm the correct network share is mounted before reselecting **Settings → Folders & filenames → Download folder**
- If a matching tag destination changes or disappears, restore the intended folder or edit **Settings → Folders & filenames → Route downloads by tag**. Use **Check destination again** when offered. Review the path for each video before submitting
- If a player shows only your new tag, check the tags in **Tags & metadata** before downloading. Merge can only preserve labels that were available during review. Updating the helper and script leaves previously saved files unchanged
- If a duplicate candidate no longer opens, choose **Settings → Duplicates & upgrades → Refresh** and inspect the new result
- If an upgrade is still listed in **Completed → Finish upgrades**, open **Upgrade results** before clearing the card. Restore access to the original share and check the approved folder and subfolder settings. A different NFS export or a changed original will stay protected even if the name is unchanged. If the result says **Outcome uncertain**, preserve the named staging folder and both files. Retry only after checking which copies remain. Never replace a missing original with another file to force a match
- For partial duplicate checks, read the affected folder’s status under **Settings → Duplicates & upgrades**. A depth or entry notice gives the cutoff. Raise **Settings → Duplicates & upgrades → Advanced → Maximum scan depth** or **Settings → Duplicates & upgrades → Advanced → Maximum entries per folder scan**, or add a smaller folder as its own root
- An approved NFS export can remount with a changed device number. For an older approval, TubePocket also checks the saved folder inode and a matching system mount entry that predates pairing. If the folder still shows as changed, confirm the export and folder before removing and re-adding that comparison root. Recheck its subfolder and metadata options
- If **Settings → Duplicates & upgrades** reports **Cache unavailable**, checks can still inspect files. Stop the idle helper before moving `private/comparison-index.sqlite3` to secure backup storage. Restart and let the helper rebuild it
- Free space for transfers, assembly and optional embedding. **Settings → Queue & speed → Clear partial downloads…** frees retained partial data. Retry affected items afterward
- **Session not saved** can indicate a full disk or unwritable private folder. Check permissions and free space, then back up `private/` before stopping the helper

## Saved file verification and history

- If a warned save disappears from **Completed**, open **Download history → Review unverified**. Use **Download history → Finish upgrades** for older copies that still need a decision. Clearing recent results keeps the history records
- If **Open file** reports that the file moved or changed, locate the intended file in your file manager. TubePocket requires the original recorded file identity to apply verification or remove older copies
- Open and watch each saved file before marking it verified. In **Review unverified**, clear outstanding copies you want to keep and check the permanent removal count. Use **Finish upgrades** to compare originals, where available, and approve any additional removals
- If TubePocket reports changed evidence, check the current file and older copies before selecting them again. Use **Refresh** if you need to update the review. An older authorization cannot approve a replacement file
- A file saved with **Save separately** appears in Queue with its path. Use the file manager to find it. **Review unverified** applies to saves listed in Completed or Download history

## Record a problem locally

1. In the affected tab, enable **Settings → Privacy & diagnostics → Save troubleshooting log for this page**
2. Repeat the issue on material you have permission to access. Start recording before the review, submission or retry you want to capture
3. Choose **Logging this page · Stop**. Read the JSON lines in `TubePocket-debug.log` next to `pocket.py`. Follow entries with the same `session` and, for transfers, the same `attempt`
4. Look for the review outcome or HTTP status, transfer stage, verification category, or `tab_close` result. The log is local and omits credentials, raw addresses and titles. Keep it private and describe the problem with a synthetic example when reporting it

Recording stops on navigation or when the log reaches 64 KiB. Use **Settings → Privacy & diagnostics → Clear troubleshooting log** to delete the local file after stopping any recordings. See [ordinary help](../README.md#help-and-development) or [SECURITY.md](../SECURITY.md) for sensitive reports.
