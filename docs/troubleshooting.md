# TubePocket troubleshooting

[Install and common tasks](../README.md) · [Settings and controls](guide.md)

## Helper connection

- If **Settings → Connection & permissions** shows **Offline**, confirm the paired script came from this installation. Run `/usr/bin/python3 pocket.py status` in the project folder. This can start the helper when on-demand startup is enabled
- Check on-demand startup with `systemctl --user status tubepocket.socket tubepocket.service`. A listening socket and idle service are normal. For manual startup, run `/usr/bin/python3 pocket.py start`
- To switch to manual startup, finish queued work, close activated panels, run `systemctl --user disable --now tubepocket.socket`, then run `/usr/bin/python3 pocket.py stop`
- Before moving an on-demand installation, switch to manual startup. Move the generated `tubepocket.socket` and `tubepocket.service` out of `~/.config/systemd/user/` (or `$XDG_CONFIG_HOME/systemd/user/`), run `systemctl --user daemon-reload`, then run `/usr/bin/python3 pocket.py enable` from the new installation folder

## Updating and restoring a backup

- If `stop` refuses to exit, check Queue for active, paused or waiting jobs. Let them finish. Stopping discards partial data for failed jobs. Finish any retries you need before [updating](../README.md#update)
- For a rollback option, back up the stopped installation, including `private/`, in secure storage before replacing the program files
- If you need to roll back, stop while idle and back up the newer installation separately. Before restoring the earlier program files, change **Videos → Filename pattern** to a pattern supported by that version, save it, and regenerate the paired script. Then restore the earlier program files and their matching `private/` backup together. Replace the Tampermonkey entry with that backup’s paired script and reload the tabs. New review preferences such as thumbnail display and fixed resolution may not be used by an older helper. Keep the newer backup if you need its settings later
- Check the pairing, destination, history and pending choices before resuming. Account for files saved since the backup. Keep the newer backup to restore its settings and edits later

## Review and missing choices

- If a value shows as **Unsaved**, choose **Fix setting** beneath **Settings → Connection & permissions** to open its group and focus the field. Read the validation hint and enter a value within the stated limits. Other valid changes can still save
- If a group download stops partway, return to **Videos** for the unaccepted videos. Check **Queue** and **Completed** before retrying a submission with a missing receipt. A helper can accept a video even when the reply fails to reach Firefox
- If **Make optional** reports invalid syntax, select a complete field fragment and its punctuation, then apply the action again. Optional groups use `{? ... }`, cannot nest, and are included only when all their fields have values. A bad edit does not replace the saved valid pattern
- If video artwork does not appear, check **Settings → Browser & appearance → Show video thumbnails**. It defaults off, and no artwork requests are made while off. When enabled, missing artwork does not prevent download review
- If **View video** offers several tabs, choose the one you want. A suspended or closed tab may require **Open in new tab**. Confirm Tampermonkey granted `window.focus` after updating
- Use **Redetect** if the page changed. If a batch misses a source that requires playback, open TubePocket on the original page. Open **Needs attention** and use **Copy URLs** to keep the outstanding links before leaving the review
- **Public page gone · HTTP 410** means the host returned Gone for the page itself. Check the original link number. Choose **View video** to visit a validated public page. A media link failure happens later and may be recoverable with a new stream
- An increasing seconds counter means the review is still waiting on that item. **Public page timed out** means it ran out of time. If the site returns HTTP 429, wait for the rate limit to clear before starting another review
- **Collect tabs** stays above the scrolling list. In a tab review, use **Refresh** or **Back to page**. Private windows show a disabled control. If it is missing in an ordinary Firefox container, update the paired script and reload the tab
- For a saved choice with an unavailable link, open its source page when offered and try **Review saved queue** again. Use **Forget item** to remove just that choice
- If a playlist reports 398 but returns 392 unique links, the remaining six have no confirmed public addresses. The counter alone cannot establish why they are missing. Raise **Settings → Performance → Advanced review and transfer limits → Maximum videos per review** to at least the reported total. Keep the original review open for automatic retry
- If **Collect tabs** reports live tabs only, check that one normal Firefox profile is running and has written its session checkpoint. Leave Videos open for an automatic update or choose **Refresh**. You can also paste a public video link
- If the launcher has disappeared, choose **Open TubePocket** in Tampermonkey. Check the hostname exclusion if the panel stays hidden on later visits
- **Close ineligible (0)** means no eligible row has a live tab link. A Firefox session address can identify a video, but the same address can be open in several containers. Unloaded tabs and some loaded HLS-only pages supply no close token. Unavailable links and pages awaiting manual review do not count. Review those tabs in Firefox
- For a linked tab that stayed open after saving, check its panel, confirm the script has the Tampermonkey tab-close grant, and keep the tab loaded. Reloading the page drops the existing link to that transfer

## Stream checks and transfers

- **Refreshing availability** shows the position of a selection that needs another check. If a request times out, check **Queue** before retrying. Keep the group review open while editing tags so the helper can retain its confirmed stream choices locally
- Open **Queue** to see whether a failure occurred during a direct request, playlist check, segment transfer, assembly or verification
- **Refreshing expired link** keeps the same queue position. A replacement must match the video identity, minimum, repeat permission and any fixed resolution. Older explicit HLS audio approvals also need to remain available. If no recoverable page was retained, review the original public video page. An expired standalone media URL may be impossible to renew
- **No usable replacement** means the helper revisited the public video page but could not confirm another source. The message gives the last failed check, such as HTTP 410, or says whether the page listed no streams or no measurable quality. With **Settings → Privacy & troubleshooting → Show private event log in Queue** enabled, **Recent helper events** shows what triggered the refresh while that event is still available
- A fresh manifest can still contain missing segments. HTTP 404 or 410 can trigger a bounded refresh. A denial or rate limit stops the request. Respect the host’s access decision
- **Resume** can reuse data when the source and retained content still match. **Restart** starts over and automatically rechecks an expired stream against its saved public page. If all segments arrived but the save failed, **Restart** also checks for fresh links. The segment count alone cannot confirm a successful save
- A fixed quality or audio choice still has to match. Click **Open source page** in the failed row to choose another option. This link appears only when TubePocket could keep a verified public page for one video. After a helper restart, use **Queue → Review saved queue** and approve the refreshed selection
- **Settings → Privacy & troubleshooting → Retry with the site name after HTTP 412 or 410** retries once after a playlist returns HTTP 412 or the first video segment on the same host returns HTTP 410 before sending any media. Only that host gets the page origin and site-root referrer on the retry and later requests for that stream. During an automatic refresh, the helper starts anonymously again and keeps this retry option only for the validated video site. Turn this setting off to prevent automatic sharing. The separate **Share** option sends the site name from the first request to selected HLS hosts
- For **Media link · HTTP 412** in **Collect tabs** or **Paste links**, check **Settings → Privacy & troubleshooting → Retry with the site name after HTTP 412 or 410**. With retry enabled, a supported video page supplies its own HTTPS site name. For example, a PH video collected from XH retries with the PH site name. A second rejection leaves that item unavailable. Open the original page to check it in Firefox
- If **Queue** reports that an HLS reader could not start, lower **Settings → Performance → Advanced review and transfer limits → Stream segments per video**, then retry
- If storage cannot reserve space before a transfer, free space or turn off **Settings → Performance → Advanced review and transfer limits → Reserve disk space before each download** on filesystems that do not support reservation
- If assembly fails after all segments arrive, check the error category in **Queue**. Allow disk space for the segments and output. TubePocket tries to correct some timestamp errors locally. If local recovery and one eligible alternative fail, review the original page and choose another stream
- **Video timeline · duration off by -539 ms** means the video track is 539 ms shorter than the playlist says. The progress bar counts downloaded data, so it can reach 100% before the file passes verification. The helper can try one eligible alternative on the same public video. An explicit resolution requires the same quality. A second mismatch stops the job. Older choices with both quality and audio fixed stop at the first mismatch
- An audio track can end a little before the picture. A difference of 349 ms alone cannot show whether audio is missing. For a verified short ending of up to 500 ms, TubePocket checks that the starts align within 25 ms, the original packets are continuous and all audio frames survive without unexplained drift. Both tracks keep their original lengths. Check **Transfer details** for timing measurements. An interior gap can still make a file unusable
- Some playlists end on quiet AAC audio after the last picture. For a video ending more than 250 ms and at most 500 ms early, TubePocket checks the track starts, playlist end, final half second of audio, video cadence and packet continuity. A qualifying file keeps both tracks intact. Audible endings or gaps still fail this check
- For portrait HLS, TubePocket uses the player's label when it matches the pixel height of the only resolution in the master playlist. A 500 × 1080 stream labeled 1080p passes a 720p minimum. Without that match, TubePocket uses the shorter side. A 1080 × 1920 stream labeled 1080p still gives `1080p` for `{quality}` and `1920` for `{height}`

## Folders and files

- A file review lasts ten minutes after **Check quality**. Background filename checks can refresh during that time. If the review expires, choose **Refresh matches** and check the file again. A helper restart or a change to approved folders also requires a fresh review
- A similar filename still needs a quality check and confirmation. If several videos match the same path, compare the public source with the file and confirm on the correct card. Use **Needs attention** for unreadable copies and unresolved destinations
- If **Queue upgrade** or **Queue selected upgrades** reports a missing receipt, check **Queue** and **Completed** before retrying. The helper may have received the request even if Firefox missed the response
- If **Check quality**, **Add source tags** or **Upgrade** is missing, [update the helper and the Tampermonkey script](../README.md#update), reload the tab and confirm permission in **Settings → Connection & permissions**. Check that FFprobe and FFmpeg are installed. A filename match needs measurement before an upgrade can be offered
- If an upgrade keeps an older file, read its reason in **Queue** or **Completed**. Compare the tracks and metadata before removing anything yourself. A successful new download can coexist with a retained original

- Reconnect an unavailable download folder and choose **Settings → Connection & permissions → Check download folder again**. Confirm the correct network share is mounted before reselecting **Settings → Folders & organization → Download folder**
- If a matching tag destination changes or disappears, restore the intended folder or edit **Settings → Folders & organization → Route downloads by tag**. Use **Check destination again** when offered. Review the path for each video before submitting
- If a player shows only your new tag, check the tags in **Tags & metadata** before downloading. Merge can only preserve labels that were available during review. Updating the helper and script leaves previously saved files unchanged
- If a duplicate candidate no longer opens, choose **Settings → Duplicate checks → Refresh** and inspect the new result
- For partial duplicate checks, read the affected folder’s status under **Settings → Duplicate checks**. A depth or entry notice gives the cutoff. Raise **Settings → Duplicate checks → Advanced folder scan limits → Maximum scan depth** or **Settings → Duplicate checks → Advanced folder scan limits → Maximum entries per folder scan**, or add a smaller folder as its own root
- An approved NFS export can remount with a changed device number. For an older approval, TubePocket also checks the saved folder inode and a matching system mount entry that predates pairing. If the folder still shows as changed, confirm the export and folder before removing and re-adding that comparison root. Recheck its subfolder and metadata options
- If **Settings → Duplicate checks** reports **Cache unavailable**, checks can still inspect files. Stop the idle helper before moving `private/comparison-index.sqlite3` to secure backup storage. Restart and let the helper rebuild it
- Free space for transfers, assembly and optional embedding. **Settings → Maintenance → Clear partial downloads…** frees retained partial data. Retry affected items afterward
- **Session not saved** can indicate a full disk or unwritable private folder. Check permissions and free space, then back up `private/` before stopping the helper

## Record a problem locally

1. In the affected tab, enable **Settings → Privacy & troubleshooting → Save troubleshooting log for this page**
2. Repeat the issue on material you have permission to access. Start recording before the review, submission or retry you want to capture
3. Choose **Logging this page · Stop**. Read the JSON lines in `TubePocket-debug.log` next to `pocket.py`. Follow entries with the same `session` and, for transfers, the same `attempt`
4. Look for the review outcome or HTTP status, transfer stage, verification category, or `tab_close` result. The log is local and omits credentials, raw addresses and titles. Keep it private and describe the problem with a synthetic example when reporting it

Recording stops on navigation or when the log reaches 64 KiB. Use **Settings → Maintenance → Clear troubleshooting log** to delete the local file after stopping any recordings. See [ordinary help](../README.md#help-and-development) or [SECURITY.md](../SECURITY.md) for sensitive reports.
