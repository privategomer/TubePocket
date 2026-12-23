# TubePocket for Firefox

*is that a tube in your pocket, or …?*

TubePocket is a Tampermonkey userscript with a local Linux helper. Review videos from a page, playlist or group of tabs. Choose what to save. The helper queues, verifies and names each file, even if you close Firefox.

**Use only with permission for automated access, downloading and retention.** Provider permission is unverified. Leave review and transfers on hold until you have permission. The acknowledgement is a reminder. This independent project has been tested offline with synthetic pages and generated video.

[Illustrated guide](docs/guide.md) · [Keep your queue when updating](#upgrading-to-120) · [Restart a session](#restarting-a-session)

## Install

You need Firefox with [Tampermonkey](https://addons.mozilla.org/firefox/addon/tampermonkey/), Linux, Python 3.10 or newer at `/usr/bin/python3` and FFprobe at `/usr/bin/ffprobe`. HLS and optional tag embedding also require `/usr/bin/ffmpeg`. The destination filesystem must support hard links.

1. Extract the whole project into a private, writable folder you intend to keep. For **automatic startup** on Linux with a systemd user session, open a terminal there and run this once as your regular user

   ```sh
   /usr/bin/python3 pocket.py enable
   ```

   For **manual startup** instead, run `/usr/bin/python3 pocket.py start` each session. Both commands prepare the paired script

2. Open the generated **`private/TubePocket.user.js`** in a text editor. Leave `pocket.template.js` in the project folder. It has no pairing key
3. In Tampermonkey choose **Create a new script**, replace the template with the entire generated file and save with **Ctrl+S**. Review the grants for the local connection, tab information, preferences and tab closure
4. Reload the relevant tabs. On an HTTPS page where you have permission, choose **Tampermonkey → Open TubePocket**. Check **Settings** for **Connected** and your intended destination

**Keep the entire `private/` folder and installed script private.** Each installation generates its own key. Do not sync the paired script, upload it or paste it into an issue. The helper listens only on `127.0.0.1:38647`.

The script matches all HTTPS sites. By default it registers the menu command and checks the sticky panel preference. It waits for **Open TubePocket** before scanning the page, adding a launcher, sharing tab details or contacting Python. Once opened, TubePocket follows changes in that document and shows a launcher when minimized. A reload or new document requires the menu again unless you enable sticky mode.

**Settings → Sticky panel across windows** opens new HTTPS pages on **Videos**, even if other panels are minimized. Those panels stay minimized. Leave one tab on Settings, open another on Videos and return to find Settings where you left it. Reloading a page starts a fresh review. Resizing, minimizing and restoring still affect existing panels across windows. Each window fits the shared size to the available space.

Use sticky mode only if you want those pages scanned and available for tab collection. It can wake Python. Video selections remain local to each review. Turning sticky mode off removes panels opened only by that setting and restores menu activation for new pages.

Open **Panel** to see queue activity and what happens when Firefox exits. **Minimize to launcher** keeps the page active. **Close on this page** removes the launcher, stops scanning and disconnects this page from tab collection and automatic closure. Both leave the queue running. Choose **Queue → Pause queue** to hold transfers.

With sticky mode on, **Hide on example.org** hides TubePocket across tabs and reloads on that exact hostname. Tampermonkey remembers this preference without page paths or queries. **Tampermonkey → Open TubePocket** brings it back for this visit. Choose **Panel → Allow auto-open on example.org** to enable future automatic opening there. Other hosts, including subdomains, keep their own settings.

Automatic startup enables a [systemd user socket](https://man7.org/linux/man-pages/man5/systemd.socket.5.html) at login. Opening TubePocket connects to the socket and starts Python as needed. A local connection can wake the helper, but queue access still requires your pairing key. Empty panels and badges stop polling in automatic mode. Downloads still require approval.

### Restarting a session

The helper exits 60 seconds after the last job leaves the queue. With Firefox closed it also exits after 60 seconds if nothing is running, even when paused. Active transfers under **Keep running**, verification and saving can finish first. Paused jobs and retries stay available while Firefox is open.

1. With automatic startup, open TubePocket. With manual startup, first run `/usr/bin/python3 pocket.py start` from the project folder
2. On the original site, choose **Queue → Review saved queue**. TubePocket checks up to 250 saved choices at a time, starting with tabs where you opened the panel. With **Choose quality per video** off, you get the best available direct file. Turn it on to keep a saved resolution or choose a replacement if that resolution is gone
3. Click **Select ready** to check eligible direct files together, or pick individual rows. Check the folder and click **Download**. Only files added to the queue leave the saved list. **Needs attention** shows items you may want to inspect
4. For an unavailable choice, use **Open source page** when available, or identify it by its saved title and reference. A reference alone cannot reconstruct a missing page address. Opening TubePocket in a candidate tab may let it match the page on another review. **Forget item** drops just that saved choice. If an older helper has multiple saved choices, restart the updated helper when idle to enable individual removal. **Forget list** clears the saved choices. Both leave running downloads and files alone
5. For HLS, return to the original page and review the playlist and audio again

If Firefox crashed and Queue says **awaiting review**, the choices are already saved. You can upgrade without submitting them again. A restored Firefox tab may be unloaded until you visit it. If a page is unavailable, visit that tab, open TubePocket and repeat the saved review. Review alone keeps the list intact.

**Completed** keeps the latest 100 saved results across helper restarts. Restored results are labeled **previous session**. Removing them leaves files and history intact. The queue keeps unfinished jobs as choices for review. It never starts them automatically after a helper restart.

Keep `private/` secure. The session file can contain titles, filenames, resolutions, sizes, times and video IDs. The restart list in `pending.json` holds IDs and chosen heights. Temporary media addresses, partial transfer progress, unsent selections, tab links and recent diagnostic events do not carry over. If you see **Session not saved**, check free space and permissions and keep a backup of `private/session.json` before restarting. A forced shutdown can still lose the latest change.

### Upgrading to 1.2.0

From 1.1.0, the queue and Completed already persist automatically. The one-time capture below is only for a running 1.0.1 helper.

1. Finish transfers whose progress you want to keep, or pause the queue and let active verification and saving settle. Check for individually resumed transfers. Note the displayed pending or unfinished choice count, Completed count and unique remembered history count before quitting Firefox. Quit Firefox and allow the idle helper to exit. If no work remains, use `/usr/bin/python3 pocket.py stop`
2. Back up the entire installation, including `private/` and the paired userscript, in secure storage while stopped
3. Update the project files together, preserving `private/`. For automatic startup run `/usr/bin/python3 pocket.py prepare`. For manual startup run `/usr/bin/python3 pocket.py start`
4. Replace the existing Tampermonkey entry with the new paired script, keep one enabled copy and reload relevant tabs. Check the version, connection, destination, settings and counts. Use [Restarting a session](#restarting-a-session) to review unfinished choices before submitting them
5. Optionally install the [Firefox tab companion](#optional-firefox-tab-companion) or enable embedded-tag comparisons for selected folders. Existing comparison folders keep their options

**Returning to 1.1.0** While idle, turn off **Check embedded tags** in every comparison folder, wait for **Comparison folders saved** and confirm the boxes remain off, then stop the helper. The 1.1.0 helper rejects settings containing the enabled embedded option. Archive the entire newer installation privately. Restore the matching 1.1.0 helper and script with the idle pre-upgrade backup, or retain current private state after disabling the option if you accept that older writers can discard newer history details, source locators and settings. Keep both backup generations. Reconcile downloads made since the backup before restoring or upgrading again. Check queue, Completed, history, destination and pairing before resuming. Revoke or remove the optional companion if you no longer want it.

#### Changes since 1.1.0

- Scroll through long Queue and Completed lists to see the full proportional artwork at the end. Open the current validated download folder from Completed
- See selected videos first and yellow reasons for exclusions during review
- Retain individual save details privately until history is cleared, including older saves outside the latest 100 Completed entries. Safe remembered source pages can be reopened during review. Legacy save quality remains unknown
- Automatically select a higher quality when it exceeds the highest verified prior save and meets the minimum. Equal, lower, unknown and conflicting matches need individual selection. Automatic upgrades must verify at a higher quality before saving
- Keep distinct meaningful page queries in tab and pasted link reviews. Opaque or sensitive queries withhold retained addresses
- Choose Detailed metadata, Keywords only or Off. Detailed is the default for an unset preference. Earlier explicit on/off settings migrate to Keywords only or Off. The effective setting at embedding time applies to waiting and recovered work too. Source URL export starts off
- Optionally build and load the Firefox tab companion to select loaded or discarded tabs across windows and groups, copy links, focus or reopen known pages. Tab access is optional and temporary installation must be repeated after Firefox restarts
- Enable embedded-tag comparisons per folder to identify renamed videos and see quality suggestions. Basic filename and JSON checks still appear first. Large folders may stay partial, and helper restart rebuilds the in-memory probe cache. Use smaller roots and refresh as needed

### Upgrading to 1.1.0

**Before the older helper exits**, capture its visible queue and Completed list. Earlier versions keep these results in memory. You cannot recover that display from history alone after exit. This first upgrade needs a one-time step.

1. Finish transfers whose progress you want to keep, or pause the queue and wait for active work to settle. Check for individually resumed transfers. Keep Firefox and the old helper open
2. Back up your installation privately. Update the project files in place, including `pocket.py`, `hls.py` and `VERSION`. Preserve the entire `private/` folder. Leave the installed script and running helper alone for now
3. From that installation run `/usr/bin/python3 pocket.py save-session`. Check the reported choices and completed count against the old panel. If the command fails or counts differ, keep the old helper running and investigate before continuing. Avoid further queue changes
4. Quit Firefox. With paused work, allow at least 60 seconds for the idle helper to save and exit. If you have no work left, you can use `/usr/bin/python3 pocket.py stop`. Avoid forcing a shutdown
5. With automatic startup, run `/usr/bin/python3 pocket.py prepare`. With manual startup, use `/usr/bin/python3 pocket.py start`. Replace the existing Tampermonkey entry with the generated copy, keep one enabled copy and reload the relevant tabs
6. Check the version beside TubePocket, then check **Queue**, **Completed** and your download folder. Follow [Restarting a session](#restarting-a-session) for unfinished choices. Resume the queue when ready

**Later upgrades** save changes to the queue and Completed automatically. Keep `private/` and update the existing Tampermonkey entry so its preferences carry over. Let wanted transfers finish first or plan to review them again after the restart.

**Returning to 1.0.1** Finish outstanding work and back up the whole installation while idle. With the helper stopped, move `private/session.json` to a secure backup outside the installation before using the matching older helper and script. Older versions cannot display this file or maintain your comparison folders. If you upgrade again, repeat the one-time capture from the running older helper. Keep the archived session separate so old choices do not reappear. If capture finds a different session file, check and archive that file privately before trying again.

#### Changes since 1.0.1

- Keep unfinished queue choices and the last 100 Completed entries across helper restarts. Review restored choices before restarting downloads. Follow the one-time capture steps above when upgrading from 1.0.1
- Check selected folders for similar video filenames. Each folder can include subfolders and compare TubePocket JSON metadata for renamed videos. **Needs attention** shows possible matches. The batch estimate totals known selected sizes and counts unknown sizes without adding a confirmation step
- See why a slow or disconnected library was skipped. An unavailable download folder blocks new downloads to that location. Custom destinations in TubePocket or Firefox must already exist
- Keep distinct video links that used to collapse into one entry on some sites
- Recover older video IDs from open tabs first. A saved page can redirect to its full address on the same origin. **Select ready** checks the available new files that meet your minimum, even when other pages need attention
- With **Choose quality per video** off, use the best available direct file during saved review. Turn it on to retain a saved quality or choose another
- For an unavailable saved choice, use **Open source page** if TubePocket can identify the page, or use **Forget item** to drop that choice. Earlier helpers can forget a single remaining choice from this view
- See the current panel position in the header and open its menu to change it. The **Panel** menu, minimized badge and `pocket.py status` show queue activity
- See one elapsed time under Completed for new downloads. Older results have no recorded time
- Keep the same browser permissions. Filename checks start with no folders selected

### Updating and troubleshooting

<details>
<summary>Earlier versions</summary>

**Upgrading to 1.0.1** Update the helper and replace the paired userscript while idle. Your settings, pairing and history carry over from 1.0.0.

- Fixed a Firefox extension error that could mark every fetched page unreadable while already loaded tabs still worked
- **Paste group links** and playlist reviews keep going when a page has multiple videos or only a stream. Open those pages individually to choose a video
- A broken link in **Paste group links** stays unchecked. Use **Review manually → Copy URLs** to keep unsupported, unavailable and unreviewed links together
- **Collect loaded tabs** includes HLS-only pages in **Review manually**. Their temporary Tampermonkey snapshots contain the page address without query or fragment and an HLS-only flag. The optional troubleshooting log records review counts and reasons for early stops

**Upgrading to 1.0.0** Update both the helper and userscript. From 0.9.0, your pairing, settings and history carry over. There are no new permissions or settings.

- Choose between files at the same resolution from one player. **Collect loaded tabs** keeps those choices and recognizes earlier saves that match a known file address
- If the downloaded container family disagrees with the selected extension, the queue now reports a failure before saving. Review the page and select another file
- Parallel HLS downloads share the speed limit more evenly with direct downloads. Reserving disk space no longer counts an in-flight reservation twice
- Open panels reuse unchanged history. Long playlists with a shared directory use less memory, and oversized review pages stop loading once they exceed the limit
- Rapid settings changes save in order. If temporary file cleanup fails, the queue can continue. Check the helper output for the staging folder and verify the disk is available before retrying

Since 0.8.0, you can dismiss sticky mode for a whole hostname. **Expand** opens the details and shows the playback summary. TubePocket filters linked preview cards and lets you check skipped direct files individually. An optional troubleshooting log stays on your computer and starts off. No new userscript permissions are required. Before returning to 0.8.0, finish or forget pending HLS and unknown-height choices, then restore the matching helper and script while idle.

**New network behavior in 0.9.0** After permission acknowledgement, a visible Videos panel can check the best HLS playlist automatically, including in sticky mode. The helper can retry with the site name after a playlist returns HTTP 412 or the first segment on that same host returns HTTP 410. Automatic checks and site retries start on. You can turn either off under **Settings → HLS streams**. See [which hosts receive the site name](#site-name-retries-for-http-412-and-410). Direct downloads can follow up to three public HTTPS redirects, including to another host.

Videos lists direct files and HLS streams together. With one active player and no listed playlist, automatic checks can use an address seen during playback. HLS downloads request up to two segments per video at once by default. Set **HLS segments per video** to 1 for sequential requests. The speed limit covers all downloads together. Interrupted transfers can keep several GiB for **Resume** while the helper runs. Use **Settings → Clear partial downloads** to free that space.

</details>

- Check automatic startup with `systemctl --user status tubepocket.socket tubepocket.service`. A listening socket with an inactive service is normal while idle. `/usr/bin/python3 pocket.py status` makes a connection and can wake Python
- To return to manual startup, finish transfers and retries, close activated tabs and run `systemctl --user disable --now tubepocket.socket`, then `/usr/bin/python3 pocket.py stop`. Stopping Python alone leaves automatic startup enabled
- The generated `tubepocket.service` points to this installation. Before moving or removing it, disable automatic startup as above. Move the generated `tubepocket.socket` and `tubepocket.service` out of `~/.config/systemd/user/` (or `$XDG_CONFIG_HOME/systemd/user/`) and run `systemctl --user daemon-reload`. For a move, run **enable** from the new folder. For uninstall, remove the script from Tampermonkey

To reload a whole window, [right-click a Firefox tab](https://support.mozilla.org/en-US/kb/tab-context-menu), choose **Select All Tabs**, then right-click a selected tab and choose **Reload Tabs**. Save work first. This can wake unloaded tabs and breaks pending auto-close links. **Paste links** usually avoids the need to reload.

### Record a problem locally

1. In the affected tab, turn on **Settings → Save troubleshooting log for this page**. It starts off on every page. Check that Settings says **Saved locally**. If the control is unavailable, check the helper connection and update the helper and userscript together while idle
2. Return to **Videos**. Use **Redetect** and repeat the failing check on material you have permission to access. Recording never requests a stream by itself
3. Choose **Logging this page · Stop** when done. Dismissing the panel, navigating or reloading also stops recording. Minimizing keeps the page active. The setting stays local to the tab
4. Read `TubePocket-debug.log` next to `pocket.py`. It contains one JSON record per line. For example, `tail -n 10 TubePocket-debug.log` shows the most recent ten entries. **Clear troubleshooting log** deletes this shared local file after confirmation. Stop any other recording tabs first

Group entries by `session`, a random number for one recording, then read `step` in order. **Start** includes the current check result if available. The log records source and quality changes, automatic and manual checks, sharing, exceptions and queue submissions. It includes UTC times, version, detection counts, heights, source and variant numbers, playback and preload indicators, disk reservation, check duration in milliseconds and the number of 412 retries. A refusal can include an HTTP status, compression type, line number and recognized HLS tag or attribute name. Unrecognized names appear as `unknown`.

For a short batch, start recording before collecting or pasting. Look for `collect_tabs` or `review_group`. Compare `reviewed` with `total` for a paste. Check `outcome` and any HTTP `status` for an early stop. Counts include HLS-only pages, multiple videos, missing files and reused tabs. The log omits pasted links and titles.

Start recording **before** clicking Download or retrying from this page. Keep the panel open until Queue shows the result. The log includes player counts and up to 16 direct choices with row number, source type, height, codec hint and selection. Match `transfer_direct` or `transfer_hls` to the submission or retry by `attempt`. For tab closure look for `tabLink` on submission and `tab_close` afterward. A request to close a tab can be refused by the browser.

For a batch of files, `attempt` on submission is the first number and `added` gives the count. A failed transfer records whether it can resume and the HTTP error status if available. Direct transfers can report the redirect count and whether the host changed. An HLS failure can identify the stage, track, segment number, whether the request sent the site name, whether the host changed, whether each address had a query, or the property that failed verification. A playlist check can flag a known unavailable media link with `gone`. Look for `retried410` for a site retry, `timingRetry` for a local timestamp correction attempt and measured width and height when available. Assembly failures include the input formats, an error category and the FFmpeg exit code when available. Raw FFmpeg output stays out of the log. Only results observed during the recording are available. Closing the page ends recording.

For a timestamp failure, `segment` and `deltaMs` can identify the first backward step. A later error can be larger. When available, `timingMode` identifies the attempted correction, `aacRateHz` gives the declared audio sample rate, and `aacPeakMs` and `aacEndMs` give the largest and final deviations from that clock. Negative means early. If the declared rate disagrees with the video, `aac48PeakMs` can show the largest deviation at 48 kHz.

The log omits URLs, hostnames, titles, video IDs, raw headers, attribute values, playlist contents and credentials. Nothing from the log is uploaded. Keep it private because timestamps can reveal activity. Only your user account has file permissions. At 64 KiB recording stops until you clear the file and turn it back on.

## Review and save

[See a batch with a possible duplicate](docs/guide.md#review-a-batch). Selected videos appear first and reasons to check excluded videos appear in yellow. The estimate beside Download adds known sizes and counts unknown ones separately. **Needs attention** filters the display. Checked items stay selected even when hidden.

- **Videos** picks the highest labeled file meeting your minimum for each player. Review the selected rows and media hosts. Different players can share a page title. On a recognized playlist, manually opening Videos after acknowledgement checks links already on the page. Automatically opened panels wait for **Review playlist**. Scroll to load more and choose **Review again**. No automatic pagination. Each review handles up to 250 items
- **Videos → Redetect** checks the current page again without reloading or starting playback. TubePocket also checks the page when a player changes its source or video dimensions. It keeps checks and quality choices for matching videos
- Links with a common filename and different resolution or codec suffixes can share one row, including a matching page metadata file. Turn on **Choose quality per video** to choose between versions at the same resolution. A codec in a link is a filename hint. If your choice disappears, choose again
- **Listed size** comes from the page for that direct file and can vary by quality. TubePocket makes no extra requests to measure it. During a download, the queue shortcut shows bytes received and the total if known. For HLS, the progress bar tracks completed segments
- TubePocket can group versions of a video from embedded encoding lists, quality menus with file addresses and ready video assets. An automatic stream stays unlabeled until its own playlist or video provides a resolution
- When one download on this page is queued or running and nothing else is selected, **View in Queue** replaces Download. It shows the current position among active and waiting items. Click to highlight that exact download even if you added others later
- **Show details** shows the playback summary and opens all details, including **Detection details**, **Filename pattern** and **Metadata**. **Hide details** hides the summary and closes the details. You can still open any section individually. Redetect leaves it as you set it
- **Detection details** numbers the players. A player can decode 1080p through a blob while the only direct file is a 360p MP4. Menu labels describe playback. **Metadata → Direct resolutions** lists only direct file heights
- **Select new** includes eligible files and higher-quality upgrades. Check a previous download individually to repeat it, or to choose a file with unknown height or below your minimum. **Choose quality per video** lets you pick a lower resolution before checking it. The exception applies only to that source. A changed file or minimum needs a fresh check. Missing files, unavailable choices and active queue entries stay disabled
- Check the source beside the filename. **Player** means a video element, **Player list** means an embedded list of files, and **Open Graph** and **JSON-LD** identify page metadata. A **Link** or **Page script** may point to a separate file. TubePocket resolves relative links using the page’s base address and skips recognizable preview cards, ads and related lists in player settings. **Close ineligible** skips low-quality cleanup when a playback label or decoded height meets the minimum
- **Collect tabs** combines [Tampermonkey snapshots](https://www.tampermonkey.net/documentation.php?locale=en&q=GM_tabs) by video ID. Open TubePocket in each tab first. Containers may limit visible tabs. **Paste links** handles recognized video links from the current site. Paste only intended links. The clipboard may retain them
- **Refresh** updates a loaded-tab review after you open or close tabs. It keeps the order, checks and quality choices for remaining videos, removes absent ones and adds each new video once, unchecked. If a chosen quality disappears, choose again. Refresh leaves downloads alone. **Back to page** ends this review
- Playlist and pasted-link reviews request missing pages individually on the current origin without cookies. Selected files appear first. When private history has verified quality, review checks for an upgrade. Unknown or ambiguous history can leave a saved row unchecked with a **Load details** action. **Dismiss** hides it for this review
- Pages without a single direct video stay unchecked. Review streams on their original tabs. HTTP 404 and 410 leave an unavailable row and continue. Other HTTP errors, including access denials and rate limits, stop the review. Pasted groups skip failed requests, redirects, timeouts and unreadable pages. Playlist reviews stop on these failures
- **Review saved queue** can look up an older short video ID on the original site without cookies or a referrer. Only this lookup follows page redirects. It stays on the same origin and requires the same video ID at the destination. A different video, a blocked redirect or an unreadable page stays unchecked and review continues
- **Review manually** lists links in input order, including pages left after an early stop. Pasted HTTP and HTTPS links from other sites appear without being requested. Invalid text and links with embedded credentials are omitted. Copy before starting another review, returning to the page or navigating away. Original links can include private query parameters. The list stays in this tab until you copy it to the clipboard
- Check the selection and click **Download** to submit. The helper checks file length, positive duration and height with FFprobe before saving. With an exception, the selected lower height becomes the floor. Unlabeled files still need a measurable positive height. Existing files are kept and collisions numbered
- TubePocket looks for direct MP4, WebM and M4V files and HLS playlists in the top page’s video elements, links and metadata. The helper requires an HTTPS hostname on port 443 with public addresses. Private networks, embedded frames, blob URLs, encrypted streams, DASH, HLS redirects, required logins and missing media lengths are unsupported. Respect denials and rate limits
- Direct downloads follow up to three validated HTTPS redirects. Each destination can see your IP address and the link supplied by the preceding server. TubePocket sends no browser cookies, credentials or page headers. The optional troubleshooting log records the redirect count and whether the host changed. Partial downloads resume only at the exact final address with a matching validator. A new link requires the full file

### Optional Firefox tab companion

For a temporary unsigned install, run `python3 companion/build.py` from the checkout. In Firefox open `about:debugging#/runtime/this-firefox`, choose **Load Temporary Add-on**, and select the generated `companion/TubePocket-companion.zip`. Open **TubePocket Tab Companion** from the extensions menu. Firefox removes temporary add-ons on restart.

Choose **Allow tab access** to list loaded and discarded pages under numbered windows and groups. Private windows, direct media links and addresses with credentials or unrecognized query fields are omitted. Select individual pages, a group or a window, then **Copy selected links**. In TubePocket on the same site, confirm download permission, choose **Paste links**, review the selection and click **Download** when ready. If Firefox declines the clipboard write, copy the selected text manually.

**Focus** activates the listed tab and can load a discarded page. **Reopen if missing** opens its known address in the companion's window only if the exact address is absent. Refresh after a tab moves or navigates. Close the companion page to discard its list, or revoke tab access in Firefox Add-ons Manager. Links already copied can remain on the system clipboard.

### Download an unencrypted HLS video

1. Open **Videos**. TubePocket checks the first listed playlist and the highest labeled quality, including a separate audio playlist if needed. These checks fetch playlists only. If the top quality has several audio options, choose one and check it
2. Review the selected row, media hosts, filename and metadata. The HLS row and direct files appear in one list with a shared selection count. Changing the stream or quality checks that choice. If a check fails, the reason appears beside the controls
3. Click the bottom **Download** button. Its label identifies the current selection. Selecting a stream clears direct selections and choosing a direct file clears the stream. No media downloads start until you click

For a stream below your minimum, a previous download or a complete stream of **Unknown resolution**, check the row individually to allow that choice. A playlist without a resolution can contain audio alone or a lower quality than expected. TubePocket verifies the assembled video before saving it. An unlabeled stream uses the measured height for its quality. For a labeled stream, TubePocket checks the selected height and accounts for [portrait video](#hls-quality-and-portrait-video).

With automatic checks off, choose the host, click **Find qualities** or **Check** and confirm the selected quality and audio. Check the desired row and use the same **Download** button.

For an unlabeled download, **Queue** can show the height and audio detected in the first segment. This uses bytes already downloaded. A segment count tells you how much of the playlist is left. Equal counts can describe different resolutions or even separate audio. The first segment is a preview of the file properties. Only the final check determines what gets saved.

**Page link** identifies a playlist the page asks Firefox to preload. When this is the only listed stream and there is one player, TubePocket can remember the stream separately from an independent file link and close the submitting tab after a verified save. The player association remains unconfirmed.

With one active blob player and no listed stream, automatic checks can find the first suitable HTTPS `.m3u8` address in this page’s recent resource timings. Open **Videos** and start playback if necessary. TubePocket checks that playlist and its best unambiguous quality. It skips separate seeking tracks. Only a master playlist with declared qualities can link that playback source to the page for history and verified tab closure. Check the hosts before downloading because the player association is inferred.

In manual mode or after a failed check, try **Redetect** during playback. Choose **Playback** from the menu or use **Select Playback #2** when offered. Other playback addresses can belong to different players. They remain separate and leave the tab open. Remote player lists stay unloaded.

#### Site name retries for HTTP 412 and 410

With retry enabled, the userscript gives the local helper the page’s HTTPS origin along with the playlist check. The helper first contacts each host without site headers. After a 412 it retries that playlist once with the site name. For example, a page at `https://watch.example.org/item?private=1` adds `Origin: https://watch.example.org` and `Referer: https://watch.example.org/`. This tells the host which site you visited. The headers contain no page path, query, cookies or credentials. The media request still uses its own address, which can contain a signed query.

With retries enabled, the first video segment can also trigger a retry after you click **Download**. The segment must be on the host that served the video playlist. If the helper requested it without site headers and gets HTTP 410 before any media bytes arrive, it retries once with the site name before starting parallel downloads. Queue shows when the site name was sent. A 410 on another host, an initialization file or a later segment never triggers sharing.

Only the host that needed a retry gets those headers on later media requests for that choice. A new media host never receives them automatically during transfer. Redirects, denials and rate limits do not trigger sharing. Direct files are unaffected.

The separate manual **Share** checkbox starts off. When available, it sends the site name from the first request to all selected HLS hosts on that page. Changing either setting clears the review. Manual sharing resets on navigation, reload and dismissal. Already queued jobs keep their decision in memory for rechecks, downloads and retries. A restored queue requires a fresh review.

#### Download speed and disk space

The helper rechecks the playlists before fetching media. One queue entry covers both tracks. **Queue** shows the transfer rate, segment progress and the limit in effect. Concurrent requests can reduce time spent waiting for a response. At a shared limit of 2048 KiB/s, two equally fast videos can each use about 1024 KiB/s. Shares vary with response times, segment boundaries and how many requests are still active.

With **Reserve disk space before each download** on, the helper reserves space for each initialization file and segment as the server reports its size. Allow additional space for the assembled MP4. The progress bar counts complete segments across both tracks. Assembly and verification still have to finish after 100%.

This trial accepts complete on-demand H.264, HEVC, AV1 and VP9 video with included or separate AAC audio. Inputs can be MPEG-TS or fragmented MP4 with one fixed initialization map per track. FFmpeg copies the tracks into an MP4 without transcoding. Your player must support the original codec. The helper checks the chosen height, declared video codec, audio, timing and packet continuity before saving. Live, keyed, partial, discontinuous, byte-range and nested master playlists are unsupported. Highly variable frame timing may fail verification.

#### If a queued stream fails

**Resume** appears after a connection interruption, short segment, HTTP 408 or server error when the helper kept complete segments. It keeps only the consecutive segments before the first gap in each track. For example, if segment 2 fails after segment 3 completes, Resume starts with 2. The helper rechecks all original playlists and verifies the retained bytes before appending. Changed playlists or partial files prevent reuse. Resuming a retained attempt can outlast the ten-minute initial choice, but temporary links can expire and a change in permission requires another review.

**Restart** starts over using the original addresses. Recheck the stream if the choice has expired. For **HTTP 404** or **HTTP 410**, Queue identifies the direct file, playlist, initialization file or numbered segment when available. A 404 never triggers site sharing. A 410 can trigger [one optional retry with the site name](#site-name-retries-for-http-412-and-410) on the first HLS video segment.

**HTTP 410** means the host reports that a link is gone. A playlist can still load while a segment it lists is unavailable. Reload the video page and start playback for fresh links, or choose another version. In the original tab, **Review in Videos** looks for available options on the page. For HLS with automatic checks enabled, **Recheck in Videos** can fetch the original playlist again and check its best quality. A known unavailable media link stays unchecked. You can still select it manually. Checking a playlist never downloads segments.

If all segments arrive but assembly fails, check Queue for the FFmpeg error category. For a timestamp error TubePocket tries one more local copy using the downloaded tracks. It can correct duplicate packet times or a shared clock reset at an MPEG-TS segment boundary. If only AAC audio jumps back, TubePocket can use the sample rate to correct brief timing errors while preserving the original audio start. This requires every packet to be within 100 ms of its expected time and the last within 10 ms.

Some MPEG-TS streams label 48 kHz audio as 44.1 kHz. When the audio falls at least one second behind its declared duration, TubePocket checks whether all the audio timestamps and the video duration agree with 48 kHz within 100 ms. It can correct matching AAC-LC headers in a temporary audio copy without re-encoding. The helper verifies the rate and frame count before saving and reports the correction in Completed.

For missing audio, choose another stream with audio. For insufficient space, free space for the downloaded tracks, the output MP4 and any temporary audio copy before restarting. The file must pass the resolution, codec and timing checks before it appears in Completed.

Limits include 2 MiB per playlist both before and after gzip decompression, 8192 characters per address, 64 choices, 16 media hosts, 10000 segments and 12 hours per track, and 32 GiB of downloaded media. Only playlists can use gzip. Review has a 40-second budget and transfer has a 24-hour budget, checked between reads. The queue also applies the shared speed limit.

#### HLS quality and portrait video

Some 1080p streams use portrait video at 1080 × 1920. TubePocket accepts this when the measured width matches the selected quality and the long edge matches any declared landscape width. In filename patterns, `{quality}` keeps the verified 1080p label and `{height}` uses the actual 1920 pixels. Metadata preserves both dimensions.

## Settings

Settings save automatically. Reset the acknowledgement in Settings to stop future reviews. Use **Clear queue** to cancel outstanding work.

Use the illustrated guide to [choose quality and bandwidth](docs/guide.md#quality-and-bandwidth), [manage storage](docs/guide.md#folder-and-storage), [check for duplicates](docs/guide.md#check-for-duplicates), [adjust panel and tab behavior](docs/guide.md#panel-and-tabs) and [decide what keeps running when Firefox closes](docs/guide.md#when-firefox-closes).

**Videos → Filename pattern** defaults to `{title}`. Try `{date} - {author} - {title} [{quality}]`. Click a field in Metadata to insert it. Missing values become Unknown. Expand Filename to see the whole preview. Filesystem maximum reserves bytes for extensions and collision numbers. Optional shorter limits are 64, 128 or 220 UTF-8 bytes. The `{quality}` field uses the verified HLS label when available and the measured height otherwise.

If a background tab misses the close message, TubePocket checks the queue again when you return to it. The helper must still have a matching receipt for that download and tab. A reloaded tab loses its link. If a linked tab stays open, check the message in its panel and the installed script’s [Tampermonkey window.close grant](https://www.tampermonkey.net/documentation.php?locale=en&q=window.close). Tampermonkey restricts closing the last tab in a window.

**Close ineligible** asks before closing linked tabs already saved or below the minimum. Check the count because tabs may span windows. Unloaded tabs cannot receive close requests. Pasted links must match a unique loaded page.

### Read embedded tags

Choose **Settings → Embedded metadata**.

- **Detailed metadata** is the default for a new installation or an unset preference. It writes available title, artist, description, date, genre, language and keywords, plus structured TubePocket metadata
- **Keywords only** writes the detected keywords, including QuickTime Keywords for MP4 and M4V
- **Off** keeps the verified original video without a TubePocket metadata remux

The helper uses the current setting when embedding begins, including waiting, paused, recovered and retried downloads. Previous explicit or persisted on/off preferences migrate to Keywords only or Off. Older paired helpers support Keywords only and Off. Update the helper and userscript together while idle. Before downgrading, finish outstanding transfers, stop the helper and securely back up the entire private/ folder. Restore the matching older helper and generated script. An older helper reads Detailed as on (keywords only) and may discard newer preference or history fields when it saves. Restore the matching backup while stopped if returning to this version, and reconcile downloads made since the backup separately.

Metadata travels with shared files. **Include source page URLs in saved JSON and detailed embedded metadata** is off by default. Both the submitted permission and current permission must allow exporting validated source page addresses. Revocation during a URL-bearing remux retains the verified original. TubePocket preserves compatible pre-existing media metadata. Inspect that metadata separately before sharing. Completed says **tags embedded** on success or reports that the verified original was kept if embedding fails. No re-encoding is performed.

In VLC 3 on Linux, open a new tagged MP4 or M4V and choose **Tools → Media Information → Metadata**. Look for **Keywords**, artist, description, date and genre when available. VLC 3 can display the filename as the title for these MP4/M4V files. For all supported containers, use FFprobe with the saved file's path to read the full set.

```bash
ffprobe -v error -show_entries format_tags -of json "/path/to/video.mp4"
```

The custom format tag `com.tubepocket.metadata` contains a JSON object with integer `version: 1`. FFprobe can report WebM tag names in upper case. Compare container tag names case-insensitively and JSON keys case-sensitively. Version 1 includes bounded available page fields (`id`, `title`, `headline`, `description`, `author`, `published`, `genre`, `language`, `playlist`, `duration`, `license`, `site`, `tags`, `categories`, `heights`, `views`, `likes`, `comments`), validated `sourceId` and optional `multiple`, `selectedHeight` (nullable), `measuredHeight`, `measuredWidth`, and `verifiedQuality`. Source URLs `sourcePage` and `originalPage` require opt-in. Other fields are omitted. Readers should ignore unknown versions, reject malformed values or JSON larger than 128 KiB, and treat source identity involving multiple videos as advisory. Actual quality should be corroborated with media probing.

## Queue and history

- Scroll to the end of Queue or Completed to see the selected artwork. In Completed, **Open download folder** opens the currently displayed, validated destination in your Linux file manager. If the folder has changed or is unavailable, check Settings and try again
- A failed reservation pauses the queue and leaves the video waiting at the front. Check the message in Queue. Free space or resolve the storage issue, then click **Resume queue**. If storage does not support reservations, turn off the setting first. An interrupted transfer releases any unwritten space. Embedding tags may still need space for a second file
- New submissions scroll into view. **Show new** jumps back to the highlighted items. The first waiting item says **Next up**
- Drag a waiting row by **⠿** and release at the insertion line. Hold near the top or bottom to scroll. Click the handle or right-click a waiting row for **Move to top** and **Move to bottom**. Only waiting items move
- Right-click a transfer to pause, resume or retry when available. **Remove from queue** asks before discarding one attempt and its partial download. Saved files stay on disk
- **Download… → Next** moves a waiting item to the front. **Now** starts that one item even if regular slots are full or the queue is paused. It shares the speed cap. **Now + pause others** holds other transfers until this one finishes, fails or is cancelled. **Resume others** ends that hold early
- **Pause queue** holds current transfers and prevents regular starts. Click **Resume** on one paused row to run just that transfer while the queue stays paused. Browser and priority holds still apply. **Pause** on a row holds that transfer even after **Resume queue**. Pauses take effect at the next read. Verification and saving can finish. Long pauses can cause the server to disconnect
- The helper checks for Firefox about once per second when needed for a close policy or idle exit. Closing a tab or minimizing Firefox does not count as exiting. If detection is unavailable, the selected hold applies. The minimized badge counts active, held and waiting transfers. Each file contributes equally to overall progress
- **Resume** uses a matching validator and range for direct files or [verified complete segments for HLS](#if-a-queued-stream-fails). **Retry** and **Restart** start fresh. **Cancel** drops partial data. The queue, pause state and retry data survive Firefox restarts while the helper runs. After automatic exit use **Review saved queue**
- **Clear queue → Keep active downloads** removes waiting and failed attempts. **Cancel active downloads too** includes running and paused transfers. Both discard partial data for removed attempts after confirmation. Use **Remove** on a failed row for just that attempt
- In **Completed**, **Remove** hides one result and keeps its files and history. **Delete…** permanently deletes that video, its matching JSON if written and that save’s history entry after confirmation. Other saves remain. Only recent results from the running helper have this action. The helper refuses deletion if it cannot identify the original files
- **Downloaded before** shows the last save date. TubePocket compares a reviewed choice with the highest verified resolution across prior saves. A higher choice that meets your minimum is selected automatically. If the downloaded file fails that comparison, the helper stops before saving it. Select a row individually to repeat a save. Unknown quality or conflicting source evidence requires individual review
- **Clear completed** clears the recent display. **Clear history** removes save times and their private metadata for the last hour, last 24 hours or all time. Your exported files remain in their download folders
- Private history keeps each save until cleared, including saves beyond the 100 shown in Completed. It records the filename, save time, transfer measurements, selected and measured quality, video and source identifiers, and available title, author, description and publication date. Older entries keep unknown quality. In Completed, choose a remembered page and click **Open source page**. Ordered numeric page selectors such as `id=42` and language selectors such as `lang=en` can be retained. An unrecognized, repeated or opaque query parameter withholds the entire address. The page identity can still support individual review. Source page addresses are private by default. Enable source URL export in Settings to include validated addresses in new JSON sidecars
- Before downgrading, stop the helper while idle and make a private backup of `private/history.json`, `private/session.json` and `private/pending.json` when present. Version 1.1.0 reads save timestamps and pending heights, and its next write can discard newer metadata. To restore the backup, stop the helper again and keep a separate copy of any saves made since the backup

## Help and changes

For ordinary issues, include the version, Linux and Firefox versions, expected behavior and a synthetic example. Keep private data out of issues and pull requests. See [SECURITY.md](SECURITY.md) for sensitive reports.

Changes use feature branches and pull requests to main. Update `VERSION` for a new version. The helper reads it when generating the script. Run the offline checks with `/usr/bin/python3 -B -m unittest discover -s tests`. For UI changes, `/usr/bin/python3 -B tests/browser_check.py` uses Firefox, geckodriver, FFmpeg, temporary profiles and simulated Tampermonkey APIs.

## License

[Noncommercial source license](LICENSE). You may use, modify and share the
source for noncommercial purposes under the same terms. Sales, business use
and commercial hosting are prohibited. Artwork is excluded from the source
license and may only be displayed in TubePocket. See the artwork notice
before sharing a copy.
