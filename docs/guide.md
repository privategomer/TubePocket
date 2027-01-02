# TubePocket illustrated guide

[Download TubePocket](../README.md) · [Settings reference](settings.md) · [Troubleshooting](troubleshooting.md)

The screenshots use a disposable installation and synthetic video fixtures. Use TubePocket only where you have permission for automated access, downloading and retention.

- [Get started](#get-started) · [Download a video](#download-a-video) · [Download and maintain a playlist](#download-and-maintain-a-playlist)
- [Download across open tabs](#download-across-open-tabs) · [Download pasted links](#download-pasted-links) · [Manage large reviews](#manage-large-reviews)
- [Avoid duplicates](#avoid-duplicates) · [Organize downloads](#organize-downloads) · [Manage the queue](#manage-the-queue) · [Manage saved files](#manage-saved-files)
- [Customize TubePocket](#customize-tubepocket) · [Maintain TubePocket](#maintain-tubepocket)

## Get started

1. [Download the package for Ubuntu or Fedora](../README.md). Open it with your system software installer. On Fedora, check the signing key’s full fingerprint against the owner’s independent release information before trusting it. Approve installation only when the package verifies
2. Open **TubePocket** from Applications and choose **Set up TubePocket**. The assistant checks the local media tools, prepares pairing and enables on-demand startup
3. Choose **Get Tampermonkey for Firefox** and install the extension. Choose **Copy paired script** in the assistant. In the Tampermonkey dashboard, create one script, replace the template with the clipboard contents and save
4. Reload your Firefox tabs. On a video page, choose **Tampermonkey → Open TubePocket**. In **Settings → Connection & permissions**, check the download folder and acknowledge permission
5. In **Videos**, check a video, review its quality and destination and choose **Download**. Follow the transfer in **Queue**, then open its saved result in **Completed**

![TubePocket setup assistant with Set up TubePocket and Choose existing installation](images/setup.png)

![Connect Firefox assistant with Get Tampermonkey for Firefox and Copy paired script](images/pairing.png)

![Connection and permissions group showing the helper connection, confirmation and download folder](images/permission.png)

The paired script contains a key for the local helper. Keep the script and private installation files local. If setup reports unavailable codecs, see [dependency and codec checks](troubleshooting.md#installation-and-codecs).

## Download a video

1. Open a video page and choose **Open TubePocket** from Tampermonkey. In **Videos**, check the identified video. Automatic checks may briefly start the visible player muted to find a stream
2. If a player needs interaction, play the video and choose **Redetect**. If several sources match, use the manual choices shown in Videos. Choose **Best available** or a listed **Quality**. Check a lower or unknown quality individually to override your configured minimum
3. Expand **Filename & destination** and check the output path. Choose **Download** and follow the resulting job in [Queue](#manage-the-queue)

![Videos panel with Coastal Lights, the quality control and the download action](images/video.png)

[Video detection, playback and quality reference](#review-and-media)

## Download and maintain a playlist

1. Open the playlist’s own page. Open TubePocket and choose **Videos** or **Review playlist** to begin collecting its current members
2. Review each result, check the files you want and choose **Download**. You can submit the ready selection while other items are still being checked
3. Later, reopen the playlist and review it again. With **Skip previously downloaded playlist videos** enabled, TubePocket uses unambiguous completed history to bypass individual checks. Check the counts of new and previously downloaded members
4. Choose **Review all videos** for a one-time full check when you moved or removed saved files outside TubePocket, or want to look for better qualities

![Initial playlist review reporting four results with quality controls and Download 4](images/playlist.png)

![Repeat playlist review reporting one previously downloaded video and three reviewed, with Review all videos available](images/playlist-return.png)

The helper checks membership each time. Failed saves and uncertain matches remain eligible. Repeat review uses completed history without checking whether the corresponding files still exist.

## Download across open tabs

1. Open the video pages in normal Firefox windows, including container tabs if applicable. Choose **Collect tabs** in Videos
2. Check the results. TubePocket can use Firefox’s session checkpoint for suspended tabs. If a video is missing, wait for the session checkpoint, choose **Refresh**, or open the tab and play the video before recollecting
3. Choose **View video** to inspect a specific page. Use **Back to page** to return to the original review. Enable **Settings → Tabs & appearance → Close video tabs after a verified save** before submitting if you want linked tabs closed after saving
4. To close linked tabs for earlier saves and unchecked videos below your minimum, inspect and confirm **Close ineligible**. Keep linked tabs loaded for close requests

![Collected-tab review with Refresh, Back to page and choices from the active Firefox session](images/tabs.png)

Private windows are excluded. See [tab collection troubleshooting](troubleshooting.md#review-and-missing-choices).

## Download pasted links

1. Choose **Paste links** in Videos and paste public single-video links, one per line. You can mix providers
2. While TubePocket checks the list, open **Needs attention** for unavailable pages, uncertain matches and unresolved destinations. Use **Open source** or **Copy URLs** to revisit links. A refusal on one provider may leave the others available
3. Check working cards and choose **Download** to submit the current selection. While checks are still running, use **Download N ready**. Use **Retry** on a recoverable card, or **Dismiss** to hide it for the current review

![Pasted link review showing available videos and an unavailable link](images/paste.png)

## Manage large reviews

1. Use the filter above the results to find **Needs attention**, **Upgrades**, **Up to date** or **Selected**. **Select visible** acts on eligible visible videos. **Show selected** reveals checked videos across filters
2. Open **Actions** to find quality and duplicate checks, selection controls, dismissal and editing. You can dismiss unchecked unavailable, below-minimum, up-to-date or already queued videos across filters. Choose **Undo** to restore the last dismissal
3. Choose **Stop review** to work with current results. **Resume review** continues unfinished checks. After a reload or restart, use **Resume review** to recover a saved draft and reapprove any replacements
4. Choose **Download N ready** to send the ready selection now. Use **Request download** to wait for checks on the current selection and resolve outstanding decisions. Cancel the request if you want to reconsider it

![Top of the Videos Actions menu showing duplicate checks, selection and dismissal](images/actions.png)

[Review controls and recovery](#review-and-media)

## Avoid duplicates

1. See prior saves on video cards. For files in existing libraries, open **Settings → Duplicates & upgrades**, enter an existing path and choose **+ Add folder**. Select subfolder and metadata options as needed
2. Return to **Videos** and open **Folder candidates**. Choose **Check quality** and confirm the identity of a similar or renamed file. Use **Add source tags** when you want to identify an existing file for future matching
3. Choose an offered **Upgrade**, or use **Actions → Review upgrades** for multiple files. Confirm the destination and any older copies you want removed. Read the permanent removal count before queuing

![Review showing comparison folder candidates for an existing video](images/candidates.png)

[Duplicate checks, approvals and verification](#duplicate-checks)

## Organize downloads

1. Open **Videos → Actions → Edit review tags**. Add `Pink Floyd` with **Merge**, or choose **Replace** or **Remove** as needed. Use **Tags & metadata** for individual edits
2. In **Settings → Folders & filenames → Route downloads by tag**, enter `Pink Floyd` as the tag and `Concerts/Pink Floyd` as a relative folder beneath your download directory. An absolute route names its full destination. Choose **Add route** to approve creation of missing folders
3. Try `{author||uploader||site} - {title}{? ({date})} [{quality}]` under **Actions → Filename pattern**. Expand **Filename & destination** to check the resolved path. If several tags match, select a destination on the card or use **Resolve destination conflicts**
4. Use **Settings → Tags & metadata** to choose a separate JSON file, embedded details or keywords, and whether to export the source page URL

![Edit review tags showing Pink Floyd, Merge and the confirmation Review tags applied](images/tags.png)

[Filename patterns, tag precedence and routing](#names-and-tags)

## Manage the queue

1. Open **Queue**. Check the ordering and use a waiting row’s reorder controls to move it. Use **Pause queue** to stop work temporarily or **Pause** for a single transfer
2. Expand the transfer details for more information about the selected quality, destination and HLS segments. Open **Diagnostics** for timing, source checks and refresh details when available. A tilde before the total indicates an estimate
3. Use **Resume** or **Resume queue** for paused work. Use **Restart** on a failed transfer when you want to start again. Use **Open source** to revisit the page when TubePocket has a verified address
4. Select the message at the bottom of any tab to open **Status**. Check the affected site, wait time and number of waiting downloads. Leave the queue running during automatic recovery
5. When a site needs manual review, check that you still have permission and the site is available. Choose **Resume site** in **Status**. For failed downloads or saved choices needing confirmation, choose **Queue → Resolve issues (N)**. Review destinations and any removals before choosing **Start selected**

![Queue showing bytes, speed and ETA on one line for direct and HLS transfers](images/queue.png)

![Expanded transfer details showing a previous link failure under Diagnostics](images/diagnostics.png)

![Status showing which site is waiting, when the helper will retry and where to resume a site after review](images/status.png)

[Queue ordering, retries and retained choices](#queue-and-recovery)

## Manage saved files

1. Open **Completed** and read the filename, measured quality and any verification warning. Choose **Open file** or the corresponding **Open folder** control where available
2. If TubePocket retained a playable file with a warning, read the reason. Watch the file before choosing any manual acceptance action. Check **Finish upgrades** for originals still needing attention
3. Expand **Download history** and choose **Review unverified** or **Finish upgrades** for older results or cleared cards. To delete a recent save, choose **Actions → Delete from disk…** and verify which media and sidecar will be removed. Use **Clear history** to forget records while keeping your files

![Completed showing Sky Study saved with tags embedded and Lake Study with an unverified warning](images/completed.png)

![Review unverified dialog with an unchecked save, an Open file button and the permanent removal count](images/verify.png)

[Completed, verification and history](#completed-and-history)

## Customize TubePocket

1. Open **Settings → Tabs & appearance** or click the header icon. Choose **Professional**, **Ooh la la**, **lololol** or an installed local theme. Choose **View poster** to see the full poster
2. Use the position menu to float the panel or pin it to the left or right. Drag or resize the floating panel
3. Turn on **Sticky panel across windows** if you want TubePocket open on new HTTPS pages. Turn on **Show video thumbnails** to load thumbnail images for visible and nearby video cards
4. Open the close menu for page, site or global visibility options. Choose **Open TubePocket** in Tampermonkey to bring the panel back

![Tabs and appearance showing the three bundled themes, with Ooh la la selected](images/theme.png)

[Install a local theme](settings.md#local-themes) · [Panel behavior and privacy](#automatic-checks-and-privacy)

## Maintain TubePocket

1. Open **Settings → Updates** to see the installed and available versions, last check and update history. Use **Check now** to check immediately. Automatic stable updates normally check daily and apply verified releases when the helper is safely idle
2. For **Ready when idle**, allow transfers, reviews or processing to finish. If **Native package required** appears, [download the current native package](../README.md) and approve it in your software installer
3. For **Browser update required**, open **TubePocket** from Applications, choose **Copy paired script**, replace the entire existing Tampermonkey entry, save and reload Firefox tabs
4. For an interrupted setup or update, choose **Repair installation** in the assistant and follow its messages. See [development builds](development.md) for verified local kits, **Return to stable** and snapshot recovery
5. To remove TubePocket, choose **Remove TubePocket…** in the assistant. Then remove its native package in the software installer and remove or disable the Tampermonkey entry. The assistant retains your pairing, settings, history and downloads so you can set up again later

![Updates settings showing the installed version, available version, automatic updates and Check now](images/updates.png)

[Updates, repair and removal troubleshooting](troubleshooting.md#updates-and-repair)

## Review and media

The selected artwork appears at the bottom of Videos, Queue, Completed and Settings. Click the header icon to choose artwork in Settings. **View poster** scrolls to the full image.

TubePocket looks for direct MP4, WebM and M4V files and complete, unencrypted on-demand HLS streams on public HTTPS hosts. HLS saves as MP4 without re-encoding. Live streams, DASH, embedded frames and media requiring login are outside this workflow.

| Control or result | What it means |
| --- | --- |
| **Best available** | Compares eligible direct files and HLS streams, favoring higher resolution. TubePocket chooses a supported audio track automatically, preferring the playlist default. **Best confirmed so far** means a potentially better choice remains unchecked |
| **Quality** | The same picker covers direct files and HLS. Choose **Best available** or a listed resolution. Automatic audio remains independent of an explicit resolution choice. Legacy stream diagnostics and manual audio controls remain available for ambiguous sources |
| **Settings → Video quality & review → Minimum video quality (p)** | Defaults to 720p. Select a smaller or unlabeled video individually to approve it. Bulk selection skips these videos. Changing the quality or minimum clears obsolete overrides |
| **Actions → Dismiss → Below configured minimum** | Uses the current minimum. Across all filters, hide unchecked videos whose best confirmed quality falls below it, even with an incomplete source list. Unknown qualities and checked overrides stay visible. Use **Undo** to restore the last dismissed group in the current review. Dismissals apply only to this review and its draft. A fresh review shows the videos again |
| **Collect tabs** / **Refresh** | Use the toolbar above the video list in a normal Firefox window, including grouped container tabs. **Refresh** updates a tab review. **Back to page** returns to the current page. A later session update can add missing tabs unchecked |
| **Paste links** / **Review playlist** | Paste mixed single-video links, including public ph, sb, xv and xh pages. Open TubePocket or select **Videos** on a playlist to begin. Paste and Collect skip playlists |
| **Settings → Video quality & review → Advanced → Maximum videos per review** | A positive whole number, initially 250. An oversized review stops before individual page lookups. Increase the limit on the same page to retry. A playlist reporting 398 requires at least 398 even if fewer links are visible |
| **All** / **Upgrades** / **Up to date** / **Selected** | The count beside **Download** includes checked videos hidden by the filter. Click **Show selected** to inspect them. **Select visible** changes only eligible videos in the current view. **Upgrades** has a separate selection and a **Review upgrades** button |
| **Needs attention** | Check failed videos, unresolved destinations and uncertain matches. Use **View video** on a card or **Copy URLs** for outstanding links, including unvisited pages. Copied addresses may contain private information |
| **Tags & metadata** / **Show details** | Expand **Tags & metadata** on one video and then **Diagnostics** to see its **Source**, including the media host and filename without the query string. **Show details** expands details across the review |
| **Close ineligible** | Confirm a request to close linked tabs for unchecked earlier saves and videos below the minimum. The count shows how many tabs can receive the request. Queued videos, errors and manual overrides are excluded |
| **Filename & destination** / **Est.** | Expand the filename preview to see the folder and any omitted or unavailable fields. The batch estimate adds listed sizes and counts unknown sizes separately |

The filter menu shows a count for each view. **Actions** opens four groups. Each shows the available commands, counts and reasons for disabled actions. **Quality & duplicates** checks files, reviews filename matches and starts upgrade review. **Selection → Uncheck matches** clears visible, checked comparison-folder matches that have no saved history. **Dismiss** hides eligible videos across filters. **Editing** contains review tags, the filename pattern and destination conflicts. Use the arrow keys to move through a menu, Enter to choose and Escape to close it. Progress, cancellation and Undo stay visible outside the menus. Review dialogs keep their actions, selection counts and warnings visible while you scroll through the choices.

Video cards keep the title, selection, thumbnail, quality and source action together. Status messages appear below those controls. Use **View video** or click the thumbnail to return to its matching source tab. If multiple tabs match, choose a tab. When no matching tab is available, TubePocket opens the validated source page in a new tab. If Firefox needs another click, choose **Open in new tab**. The review keeps its position and edits. Right-click the source action and choose **Copy URL** to copy the page address. If Firefox blocks clipboard access, press **Ctrl+C** on the selected address.

Thumbnails are controlled by **Settings → Tabs & appearance → Show video thumbnails**. The default is off, and TubePocket makes no thumbnail requests while it is off. When enabled, the helper fetches verified images for visible and nearby cards over HTTPS without sending browser cookies. Each review requests up to two images at once and reuses them while you work. An unavailable image does not make a video unavailable. Artwork is not stored persistently.

On a supported video page, open TubePocket, check the selected quality and click **Download**. The helper reads public player data and remote rendition lists. It follows public ph, sb and xv playlists without scrolling. xh support covers individual videos. Other sites, including rt and yj, rely on recognizable players, video cards and explicit page links. If the page shows a total, **Videos** can show `0/79 reviewed` while TubePocket gathers links. The counter then uses the number of unique links found. The final summary shows any difference from the reported total.

Each finished card appears immediately in source order. If the first page is slow, a later result can be the first card you see. **Download N ready** queues the selected videos that have passed their source, duplicate, permission and destination checks. The click fixes the selection for that submission. Later arrivals stay in Videos, where collection and editing can continue while the queue runs. Submissions are split into batches of up to 64.

Choose **Request download** to wait for checks and decisions on the current selection. **Download requested** shows progress. Use the action above the review to resolve destinations, confirm matches or review upgrades. An upgrade needs your approval even if the video is already checked. Once the requested videos are ready, TubePocket queues them automatically. Later arrivals stay in the review. **Cancel** stops the pending request and leaves accepted jobs in Queue.

Changing a requested selection, source or permission can cancel the request. A restored review can resume checks and reconcile receipts. It never restores permission to submit the remaining videos.

The helper allows two media reviews at once across tabs. A completed-history filter runs before individual playlist checks by default. Choose **Review all videos** to bypass the filter once. **Settings → Video quality & review → Advanced → Same-site lookup delay (seconds)** controls the interval between new page lookups on the same provider, including retries and resumed reviews. It defaults to 1 second and accepts 0.25 to 30 seconds. Each admitted page lookup adds a randomized delay of up to 10%, capped at 0.25 seconds. Different providers can overlap. Direct media links and reusable results skip the page delay. A provider refusal or required wait takes precedence.

Choose **Stop review** on a playlist, pasted links or collected tabs to work with the finished cards. The reviewed count includes cards you later download or dismiss. **Resume review** picks up unfinished entries in source order, including interrupted checks. You can switch panels or download all available results in the meantime. After a reload or restart, choose **Resume review** to recover the saved draft. TubePocket checks permission again before it resumes.

**Start over** asks before discarding the review and checking the original source again. For collected tabs, this collects the current tabs. Queued downloads and saved files are unaffected.

If both checks are in use, a video opened in another tab waits for a slot within its review time limit. TubePocket uses the public source page to identify the video when several players are present. If it cannot verify which player belongs to the page, tagging and upgrades stay disabled. **Redetect** checks the page again.

Some players declare MP4 files without a video extension. Start playback and use **Redetect** so TubePocket can match the playing address to its decoded resolution. Other choices can remain unlabeled. Select a 480p video individually if your minimum is 720p.

During a slow lookup, **Videos** shows the hostname, elapsed seconds and whether TubePocket is reading the page or checking quality. A transient lookup failure gets one automatic retry after a short wait. If it still fails, use **Retry** on the card. **Open source** takes you to the public page when Firefox interaction is needed. In a mixed collection, a refusal or rate limit skips the remaining requests to that site for this review. Other sites can finish. Skipped pages remain unchecked and available for manual review.

After a playlist review, TubePocket rechecks each **Best** choice below your minimum once if discovery or quality checks were incomplete. You can stop this pass and keep the results so far. **Best confirmed** shows the highest verified choice. A higher listed quality may be unavailable. If the check remains incomplete, open the matching video tab and use **Recheck quality** on that card to include fresh tab information. An explicit resolution stays fixed.

## Duplicate checks

Folder matches appear as cards arrive during a playlist or group review. TubePocket checks the full list again when the review ends. You can inspect a match while the review runs and queue an upgrade after it finishes.

| Setting or result | What to check |
| --- | --- |
| **Settings → Duplicates & upgrades → + Add folder** | Add up to eight existing folders. Filename checks start at the top level. Turn on **Include subfolders** for nested folders. Add other mounts separately |
| **Settings → Duplicates & upgrades → Advanced → Maximum scan depth** or **Maximum entries per folder scan** | Defaults are 24 levels and 20,000 entries per root. Raise them independently to 128 and 100,000. The root is depth 0. Skipped entries count. Settings identifies limits reached |
| **Check metadata** / **Check embedded tags** | Find renamed videos using adjacent TubePocket JSON or tags inside the media. Keep paired names together, such as `Echoes.mp4` and `Echoes.json`. A partial check can still find matches |
| **Folder candidates** | Inspect full paths and match reasons. **Copy path** copies a filename with its path. **Open containing folder** requires a recent check and unchanged file and folder |
| **Ignore matches** / **Use matches** | Exempt one row from folder matches in this review or restore those checks. Its quality and history still apply. **Uncheck matches** skips matching rows in bulk |
| **Downloaded before** | Private history tracks the highest verified save. A higher choice meeting your minimum can be selected automatically. The helper verifies the improvement before saving. **Dismiss notice** hides only the reminder for this review. Check the video to download again, or use **Folder candidates** to replace a selected copy |

**Settings → Duplicates & upgrades** shows progress for each approved folder, including eligible files, completed inspections, cache hits and failures. The helper checks files in the background and reuses unchanged inspections across restarts. A verified equal or better copy starts unchecked. A verified upgrade can stay selected. Treat a similar title or filename as a hint.

**Similar filename** also finds older names with the author before the title, differences in punctuation and long titles cut off mid-word. Partial matches require at least six complete title words, 40 characters and two thirds of the title. Check the file before relying on a hint.

The review compares the highest confirmed resolution that meets your minimum with the best confirmed copy on disk. Choosing 720p for an ordinary download still lets you review a confirmed 1080p upgrade. If a 1080p save appears in history but the confirmed file is 720p, check the difference on the card. If both 720p and 1080p copies are confirmed, a 1080p offer is **Up to date**. Without a disk match, verified history can establish the previous quality.

Choose **Dismiss** on an unavailable card or **Actions → Dismiss → Unavailable (N)** across filters. A missing page, missing media or a failed stream check qualifies once checks finish and no selectable alternative remains. Pending checks, deferred lookups, settings issues and queued videos stay visible. Dismissing a card also removes its entry and address from the attention list and **Copy URLs**. Unrelated links stay in place.

Under **Actions → Dismiss**, **Up-to-date** hides confirmed duplicates. **Already queued** hides matching waiting, paused and active jobs, including direct files and HLS streams. Dismissal applies to the current review and its resumed draft. **Undo** restores the last group in the current review, and a fresh review can show the items again. Transfers, saved choices, history and files stay in place.

### Upgrade an existing video

1. Expand **Folder candidates** and click **Check quality** beside each path. This reads dimensions, duration, container and tracks without editing the file or adding it to history
2. If a name is similar, check that the file belongs to the page. **Confirm for review** applies the measured quality to this review only. Choose **Undo confirmation** to withdraw it. A verified embedded match already has an identity
3. Choose a higher available resolution. For **720p on disk · 1080p available**, choose **Upgrade to 1080p**. Only the initiating path starts checked. Check another measured lower-quality copy to confirm it is the same video and include it in this upgrade. Verify the removal count, source page, filename and destination before choosing **Queue upgrade**
4. Wait for the confirmation to close and check **Queue**. **Queue upgrade** submits the selected copies directly, even when the ordinary **Download** button is disabled. If the helper declines, the confirmation shows the reason
5. Check the matching **Completed** entry under **Upgrade results** for each selected path. Results stay with the saved entry across helper restarts. A failed transfer or a cancelled download leaves originals alone. A retry or helper restart drops permission to remove files. Start a new upgrade to grant it again

**Settings → Duplicates & upgrades → Remove older copies after a verified upgrade** starts on. Uncheck it to keep both versions by default or change it for one upgrade. **Download** never removes an original. Removal is permanent. TubePocket creates no backup.

TubePocket recognizes an approved NFS export when Linux assigns a new device number. It checks the export, folder and file identities again before removal. A different export, a nested mount or an unverifiable older selection can block cleanup. Reconnect the original share and check the comparison folder before trying again.

The upgrade uses your normal format, filename pattern, reviewed tags, route and collision numbering. It requires FFmpeg. An explicit upgrade embeds detailed identity and measured quality even if ordinary embedding is off. It preserves compatible descriptions and merges existing keywords with reviewed tags in the video. **Include source page URLs** still controls URL export. Local keywords do not change the selected route or filename.

TubePocket checks the published file at the approved higher quality and rechecks each original before removal. It keeps copies with an uncertain identity, a duration difference above 250 ms, changed permissions or file stamps, unapproved locations, extra tracks, subtitles, attachments, chapters, adjacent JSON or metadata it cannot preserve. If a copy fails those checks, a successful new download stays saved.

**Completed → Upgrade results** appears on the corresponding download and shows the outcome even when folded. Expand it for each path. **Kept · Audio track metadata differs · language** means the original has a language tag that the replacement lacks or changes. The same check applies to video tracks. Numeric HLS variant bitrates, default track handler names and recognized MKVToolNix statistics describe the old encoding and do not prevent removal.

### Check and upgrade several duplicates

1. When collection finishes or you stop it, TubePocket checks missing duplicate qualities automatically. Choose **Videos → Actions → Review upgrades** to retry missing checks and review offers. To inspect files separately, use **Actions → Check duplicate qualities**. It includes unchecked videos and collapsed cards. Follow progress and **File check issues**. **Cancel checks** stops new checks. Completed measurements remain available while valid
2. Choose **Actions → Review filename matches** to review each measured source and path. Exclude any uncertain files and choose **Confirm selected matches**. When a path matches more than one video, decide individually on the correct card
3. Choose **Upgrades → Review upgrades**. Each eligible video starts selected independently of its ordinary **Download** checkbox. Check the existing and target qualities, source, destination and filename. Clear any videos or copies you want to exclude
4. Review **Remove older copies after a verified upgrade** and the permanent removal count. **Queue selected upgrades** submits each approved video separately. An upgrade based on history alone grants no removal permission
5. The dialog closes immediately. Follow the current title, position and queued count in the panel. Choose **Skip video** during an availability check to move on. **Stop queueing** stops further submissions. A request already sent can still finish, and accepted downloads stay queued
6. Expand **Upgrade issues** in Videos to see skipped videos and failed checks. A timed-out check leaves that video in review and the batch moves on. A lost connection, missing queue receipt or changed permission stops submission. Check Queue and Completed before retrying

**Settings → Duplicates & upgrades → Advanced → File review lifetime (minutes)** accepts 10 to 1440 whole minutes and defaults to 120. The timer starts separately when each check finishes. Stream choices have a separate ten-minute lifetime. A stale quality stays visible for review. Check the affected file again before relying on it. The helper can reuse a recent measurement after reopening the same unchanged file for the same source. A new permission scope, changed file or expired measurement requires a fresh check.

Bulk checks inspect at most two files at a time and use the existing folder access and scan limits. A cancelled, partial or failed check can leave some copies unmeasured. Check the reported issues before approving a replacement. TubePocket applies the same file verification and permanent-removal safeguards as for an individual upgrade. Completing an earlier upgrade can invalidate measurements of affected files. Unrelated valid measurements can still be used.

### Add source tags to an existing video

1. Turn on **Check embedded tags** for the comparison folder so future reviews can recognize the file even after a rename
2. Expand **Folder candidates** on the video and choose **Add source tags** beside the correct path. Check the file and page in the confirmation. Each confirmation applies to one file
3. TubePocket copies the encoded streams without re-encoding, checks their hashes, the stream layout, duration and tags, then replaces the original at the same path. Allow space for a temporary copy. No backup or sidecar is kept

This action adds detailed metadata from the review, including the effective tags and source identity, independently of the embedding mode for new downloads. Existing conventional tags take precedence. **Include source page URLs** controls whether the address itself goes into the file. The measured quality on disk counts for comparison. For example, linking a 720p file to a page with 1080p available leaves 1080p eligible as an upgrade. Linking does not add a download to history.

FFmpeg is required. Supported files are MKV, MP4, M4V and WebM with one video and optional audio. TubePocket declines files with chapters, extra tracks such as subtitles or attachments, hard links, adjacent JSON, conflicting TubePocket metadata or unverifiable media. If the check expires, refresh the folder and confirm the path again. Keep the helper running until the operation finishes.

The helper shares a running check across tabs. For five minutes after each folder check finishes, new reviews can reuse its results. The next review after that window checks for changes. Status updates alone never start another walk. Use **Settings → Duplicates & upgrades → Refresh** to check sooner, for example after adding files on another computer.

Restarting the helper or changing the scan scope starts a new walk. The private SQLite index keeps successful embedded inspections while the approved share, file identity, change stamps and probe version still match. The helper drops missing files after a complete scan and clears entries for removed folders or disabled embedded checks. A disconnected share does not erase its index.

**Download** uses the evidence available when you submit. You can leave the panel closed. A later exact match from an active embedded check can flag the ticket in Queue or Completed without stopping the transfer.

## Names and tags

Open **Tags & metadata** to check the video’s author, uploader, site and dates. The creator (`{author}`) and account that posted the video (`{uploader}`) can differ. Use `{date}` for the publication date, `{published}` for the full available publication timestamp and `{uploaddate}` for the separate upload date. Hover over a token for its meaning. Use a fallback expression if either value will do. Editing keywords leaves these fields unchanged.

An explicit playlist review adds the playlist’s own tags to each video's detected tags, up to 100 distinct tags per video. The video’s tags come first. Check **Tags & metadata** to remove a label on one video. **Paste links** and **Collect tabs** review individual videos without importing a playlist's tags.

In **Videos → Actions**, choose **Filename pattern** or **Edit review tags**. In **Settings → Folders & filenames**, expand **Filename pattern** to open the same editor. Nested sections start folded. Choose **Expand all settings** to open them together or **Fix setting** to jump to an invalid field. Switching editors keeps your unfinished input. The tag editor is available when at least one video is ready.

Under **Videos → Actions → Filename pattern**, start with `{title}` or click a field in **Tags & metadata** to insert it. Try `{author||uploader||site}-{title}{? ({date})} [{quality}]`. A fallback chain uses the first available nonblank value. With Pink Floyd as the author and Time as the title, a 1080p file could be named `Pink Floyd-Time (1973-03-01) [1080p].mp4`. When the date is missing, the complete optional group, including its space and parentheses, is omitted. If a required field is missing, its existing `Unknown` behavior remains. **Filename preview** follows the same rules as saved names, before destination length limits and collision numbering.

Optional groups start with `{?` and end with `}`. They are included only when every field inside resolves. Groups cannot nest. For example, `{? - {playlist}}` adds the separator and playlist together only when the playlist is available. `{date||uploaddate}` falls back to upload date only when publication date is absent. Select a complete fragment, including punctuation and spacing, then choose **Make optional** to wrap it. Invalid syntax is shown beside the editor and does not replace the last valid saved pattern. Existing filename patterns keep their meaning.

| Control | Effect |
| --- | --- |
| **Edit review tags** | Applies to all ready items in this review, including unchecked ones. Enter one tag per line, such as `Pink Floyd`, `album=Animals` or `drums=Nick Mason`. Spaces and commas stay inside a tag. Click **Apply tags** and check the results under **Tags & metadata** |
| **Tags & metadata** | The count and tags in this box show what the video will use. Click **×** to remove a tag immediately. Type new tags below the current ones, one per line, then click **Apply tags**. The folder and filename previews update with the tags |
| **Merge** / **Replace** | Merge keeps distinct plain tags. For matching case-sensitive keys, review values override detected or saved values, then item values win. Replace discards the inherited list at that level. An empty Replace clears it. Subsequent item merges add to the replacement. Use **Reset item tags** to inherit the review again |
| **Remove** | In **Edit review tags**, remove every exact match from all ready videos, including unchecked, filtered and individually edited cards. Removing `solo` and `type=live` leaves `Solo`, `soloist` and `type=studio` in place. Review the affected counts. You can add a removed tag back later |
| **Reset item tags** / **Reset review tags** | Reset the item to restore its inherited tags. Reset the review to remove review-wide edits and keep individual edits. **Show details** and **Hide details** expand and collapse the item editors without clearing drafts |
| **Download folder** | Choose an existing writable folder or leave blank to follow Firefox |
| **Route downloads by tag** | Match an exact tag, including case, to a subfolder or absolute path. Relative paths resolve beneath the effective download directory. Adding a route or approving its use creates missing folders. Previewing leaves the filesystem untouched. No match uses the normal folder. Use **Actions → Resolve destination conflicts** to pick a folder for each group with identical options. Exclude any exceptions and choose on their cards. Existing choices stay in place. A tag or routing change can require a new choice |
| **Save metadata in a separate JSON file** | By default, save matching video details alongside the media, such as `Example.json` for `Example.mp4` |
| **Embedded metadata** | Choose **Detailed metadata** (default for new installs), **Keywords only** or **Off**. The setting in effect when embedding starts applies |

For example, merge `Pink Floyd` and `album=The Dark Side of the Moon` across a mixed review. For **Echoes**, merge `album=Meddle` under **Tags & metadata**. The album changes only for that video. With MP4 embedding enabled, TubePocket writes edited tags to both the standard and QuickTime keyword fields.

To route **Comfortably Numb** to a different folder, merge `The Wall` on that video and click **×** beside `Pink Floyd` in the same box. If only `The Wall` matches a folder rule, TubePocket selects its folder. The other videos keep `Pink Floyd`.

The removal survives later review edits, including changes to the value of a removed key. Merge the tag back on that video to add it again, or choose **Reset item tags** to discard all of that video's edits. Once you queue a video, its destination stays fixed.

## Queue and recovery

### When a site stops responding

If a site refuses a download or asks for a wait, TubePocket holds new starts for that site. Other transfers can finish, and eligible downloads from other sites can use the free slots. Held items count as waiting. Moving one to the front, choosing **Now** or **Solo**, or submitting it from another tab cannot skip the wait.

Open **Status** at the bottom of any tab to see all affected sites and full messages. Scroll inside the popup for longer messages. Press Escape to return to the button. **Dismiss error** clears a message without cancelling a download. The **List** button next to Status offers actions for the current Queue or Completed list.

After a cooldown, one download tests the site. A successful recovery restores normal concurrency. A server can request a longer wait, even after you choose **Resume site**. A queue pause still applies. [Check the wait times and what each HTTP response means](troubleshooting.md#automatic-download-recovery).

### Failed downloads and saved choices

1. In a normal Firefox window, choose **Queue → Resolve issues (N)**. The count covers failed transfers, interrupted work and saved choices needing confirmation. The button disappears when none remain. Running, scheduled, held, deliberately paused, completed and cancelled jobs stay out of the dialog
2. **Queue items needing attention** checks receipts, sources, qualities, destinations and file matches. Eligible items start checked. Your Videos review stays in place
3. Check the selection and permanent removal count. Clear any items you want to leave for later. Where offered, choose a folder, confirm a changed quality or clear the removal option to keep originals. Choose **Start selected** to run the checked items. Other jobs can stay paused

Started items leave the dialog immediately. Unchecked and unresolved choices remain. Retrying checks only the outstanding work. A decision to keep an original stays in force. Use **Retry** to check that item again, or **Dismiss** to hide it until you reopen the dialog. **Forget saved choice** drops one saved item. Expand **Saved queue** for **Forget saved choices** to clear all saved choices. Forgetting leaves current jobs and files intact. **Stop** during submission leaves accepted work in Queue.

For example, if you approve 100 upgrades and submission stops after 37 reach Queue, the helper keeps the other 63 choices too. Completed, cancelled and deliberately skipped items drop out. A checked draft entry or a newly detected video on the current page does not join the batch. Older queues may lack destination or removal choices. Check the proposed folder. Originals stay in place unless you confirm removal after a fresh check. Removal after a verified upgrade is permanent.

A running helper can reuse eligible partial data. When the helper exits, it discards partial data and retry tickets. After restart the helper needs fresh approval and transfers start from the beginning. Before returning to an older build, finish any recoveries you need. An older helper can drop newer upgrade and destination details when it saves the queue.

The status row stays in place as messages change. Scroll the list independently. On a short panel you can also scroll expanded controls above the status row. Completed filters, upgrade actions and the folder button stay at the top.

After the last byte or stream segment arrives, the next waiting transfer can start during assembly, verification, tagging or saving. TubePocket allows up to two extra jobs for processing, or one with a single download slot. A replacement transfer gets priority when a slot opens. **Transfer details** shows transfer, processing and recovery times.

**Resume review** restores the last private draft, including unfinished lookups, exclusions, selected qualities, edits, destinations and upgrade choices. **Discard review** clears that draft and leaves queued work, history and files in place. Private windows do not save drafts. Only one draft is available per helper. If another tab changes it, reopen the current draft before continuing.

The helper keeps review data in its private folder. Drafts can include public page addresses, titles, tags and local paths. Treat them as private. Signed stream addresses, live file tokens and permission to replace files do not carry over. Review any changed source or destination before submitting again. On restart TubePocket checks recent submission receipts, so accepted items stay out of the remaining review. If a receipt is unavailable, check **Queue** and **Completed** before retrying.

While a group review stays open, TubePocket keeps confirmed public video stream choices current with the local helper. This does not contact the video sites. **Download** can queue eligible public group videos without repeating the original availability checks. The helper checks the approved stream when its turn arrives. If the helper restarted or a choice expired while the panel was inactive, TubePocket may need to check availability again before submission.

After a group submission, return to **Videos** to continue the same playlist, pasted links, or collected tabs. TubePocket removes videos as the helper confirms it queued them. The remaining cards keep their order, quality, tag edits, destination, open sections and valid duplicate decisions. For example, queuing 12 videos from 79 leaves 67. Queuing two more leaves 65. If a later batch fails, the cards already confirmed stay out of the review, including during background tab collection. When the helper's reply is missing, check **Queue** and **Completed** before retrying.

- Expand the line with the queue number, quality and state to see recovery messages and the full destination. Open **Diagnostics** when available for quality and transfer checks. Progress and controls stay visible when collapsed
- **Pause queue** holds transfers at the next read. Verification and saving can finish. Right-click a job for individual actions. **Resume** can reuse retained data
- **Restart** starts a failed stream from the beginning. When the stream review has expired, a link returned HTTP 404 or 410, or all segments arrived but the save failed, TubePocket checks the saved public page for fresh sources first. You can leave the original tab closed
- **Open source** on a Queue, recovery or Completed row returns to a matching tab, offers a choice when several match, or opens the verified page in a new tab. **Source page unavailable** means there is no safe page for this item. Right-click the link and choose **Copy URL** to copy that page without opening it. If Firefox blocks clipboard access, press **Ctrl+C** on the selected address
- Drag waiting rows to reorder them. **Download… → Now** can start one job even when the queue is paused
- **Queue → List → Cancel entire queue** stops active and paused work, clears waiting, cancelled and failed attempts, and forgets saved queue choices across tabs. Check the counts before confirming. Partial downloads are discarded. Completed files, originals and your Videos review stay in place
- To keep active transfers and saved choices, open **Queue → List**. The clear button names the waiting jobs or past attempts it will remove and shows what stays. When clearing would cancel the same jobs as **Cancel entire queue**, only one action appears. If every attempt is cancelled, choose **Clear cancelled attempts**. You can also restart an individual cancelled attempt before clearing it
- **Edit waiting tags** applies to the waiting jobs you select. Choose **Select all** or **Select none** to change the current selection. Jobs that join later stay unchecked. **Merge** adds tags and updates matching keys. **Replace** sets the entire list, including an empty list. **Remove** matches exact, case-sensitive tags and complete `key=value` pairs. If a selected ticket has started or left the queue, select the waiting jobs again
- **Reset waiting tags** restores each selected job’s tags at queue entry, including any review edits. Its approved folder stays fixed. A helper restart retains the effective tags and ends the previous ticket’s reset history
- **Simultaneous downloads** starts at two videos. **Queue & speed → Advanced → Stream segments per video** starts at two requests per stream. **Speed limit (KiB/s)** limits all transfers together. Zero means unlimited
- **Queue & speed → Advanced → Reserve disk space before each download** can catch low space early. Allow extra space for assembly and embedding
- **Settings → Queue & speed → When Firefox closes** lets the queue keep running by default, pause immediately or finish active downloads then pause. With Firefox closed, the helper can exit after 60 idle seconds

### Reading transfer progress

Direct files and HLS streams put bytes on the left, speed in the middle and ETA on the right. A stream also shows completed segments below the numbers. Its bar counts segments, which can vary in size. Bytes include partial reads. A projected total marked **≈** uses the mean length of known media segments for the remaining segments. TubePocket counts initialization bytes once and updates the estimate as each new segment length arrives. A separate **Video ETA** covers only the video track. Audio gets its own estimate when its transfer begins.

ETA uses remaining bytes and the recent transfer rate. It excludes assembly, verification and saving. The number can change when the rate or segment sizes change. It stays blank or shows a status until a rate and size are available, while paused or after five seconds without data. During processing, **avg** identifies the completed transfer average.

Expand the transfer and open **Diagnostics** to see the active track, reader count, shared speed limit and times for requests, reads, pacing, coordination and writes. Each reader contributes its own wait time. Two readers waiting for a second each report two seconds of waiting in one second of elapsed time. **Unavailable** means no sample was recorded. A measured zero is shown as zero. These measurements stay in memory.

For a stream, **Diagnostics** can identify a missing video or audio segment. A listed resolution means the page advertises it. If the server cannot deliver the segments, try **Restart** for a fresh source or review another available quality.

After submission, the helper can renew expired media links even with the original tab closed. For missing media (HTTP 404 or 410), it can check the approved public page up to four times within five minutes. It checks the video identity before using a fresh source. An automatic choice can move up or down within the current minimum and duplicate rules. For a fixed resolution, the helper can switch between a direct file and HLS at the same resolution. If it cannot confirm that resolution, it stops. Older explicit HLS audio approvals also remain fixed and must still be available. The destination, edited tags and ticket stay with the job. Check **Queue** for progress and **Completed** for the selected replacement. TubePocket checks the playlist and saved segments before reusing a stream. A direct file needs the same address, a matching file validator and an exact byte range. A change of media can require restarting a partial download.

If assembly or timing verification fails, the helper can use the remaining refresh attempts to check other sources for the same video. It prefers the same resolution and honors fixed choices. Automatic quality can change within your minimum and duplicate rules. The ticket, folder and tag edits stay with the job. Check **Queue** and **Completed** to see whether the helper corrected timestamps, verified a difference in the original tracks or used another source.

### Temporary storage and delivery

**Settings → Folders & filenames → Temporary processing folder** shows the effective path and available space. Existing installations use automatic selection. Set a writable absolute folder to override it, or clear the field to use the helper’s `$TMPDIR` when set and `/var/tmp` otherwise. Allow space for the download, assembly and a tagged copy. If the selected folder is unavailable, fix it or change the setting.

TubePocket uses a private working directory per download. It keeps reusable partial files for retries, cleans up completed and cancelled work, and checks for abandoned work when it next uses the folder. On the same mount it links the verified file into place. On a different mount it writes and synchronizes a temporary copy in the destination before publishing the filename. Moving the file does not repeat decoding. Before removing an approved original, TubePocket checks the delivered bytes.

Queue shows elapsed time for the current step and progress during copying. Expand **Transfer details** to see time spent waiting, assembling, checking media, writing and checking tags, delivering the file and finishing upgrades. A local processing timeout alone does not trigger a new download.

### Playable unverified files

**Settings → Video quality & review → Playable unverified files** controls what happens when verified alternatives are exhausted but a complete HLS assembly decodes successfully. A playable file may still skip, drift or end with missing audio.

| Choice | Where to find the result |
| --- | --- |
| **Do not keep** | The transfer remains in Queue with its failure reason. This is the default |
| **Save separately** | Queue shows the reason and path in the **TubePocket Unverified** subfolder of the selected destination. Separate saves stay outside Completed and download history |
| **Save normally with a warning** | Completed shows the filename and the reason for this individual save, including after a restart. A confirmed match can appear as a prior save while the highest verified quality stays unchanged |

**Queue** shows why a download is recovering, when it is waiting for capacity, which attempt is checking sources and when another transfer begins. Some defects appear only after the download. A different version may require another full transfer. With separate HLS audio and video, TubePocket can reuse the completed video for replacement audio after checking the manifest, request permissions and downloaded bytes again. Quality, audio choices and minimums still apply.

Both save options use the ordinary filename pattern, measured resolution, length limit and collision numbering. They use your metadata and source URL preferences. If embedding cannot preserve the playable media, the helper keeps the decoded original. Existing separately saved files keep their names.

For example, after a verified 720p save, an unverified 1080p save can appear in Completed with a warning while the highest verified quality stays 720p. The original survives, even if you approved removal for a verified upgrade. An unverified save never automatically closes its source tab. Open **Status** and expand the unverified notice for individual tickets. **Dismiss notice** hides the summary and leaves the results available.

### Accept a saved video after watching it

In **Completed**, open the file and check the picture, sound and ending. Choose **Actions → Mark as verified** for one save or **Review unverified** for several. Select the videos you watched. Check the permanent removal count and clear any copies you want to exclude before choosing **Verify selected**.

If you approved **Remove older copies**, verification automatically removes unchanged eligible originals, without another confirmation. **Keep originals** continues to keep them. **Verified by you** counts the measured resolution in later comparisons. The original warning stays in **Transfer details**. The helper saves your decision privately without rewriting the video or its JSON file. Use **Download history** to find saves that are outside the recent list, including after clearing Completed or restarting the helper.

Choose **Finish upgrades** for outstanding copies. **Complete upgrade…** opens the same review for one video.

Previously verified videos start selected. Unverified videos start unchecked. Watch each one before selecting it. The footer counts new verifications and permanent removals separately. Uncheck a video to exclude it and all its copies, or uncheck an individual copy to keep it.

Check each identity and the listed differences in duration, tracks and metadata. Exclude uncertain originals, then approve the remaining differences and permanent removals together. TubePocket requires explicit approval for each copy that lacks a prior removal decision. Review each outcome under **Upgrade results** before clearing the cards. Changed files, ambiguous sources, inaccessible locations and unsafe replacements stay protected.

## Completed and history

**Completed** shows the latest 100 results. **Open download folder** opens the current normal folder. For a remembered page, expand **Full source URL** or choose **Open source page** to return to its matching tab or open the page in a new tab. Right-click **Open source page** and choose **Copy URL** to copy the selected address.

The filter and available batch actions stay above the list as you scroll. Each filter counts matching saves across the full list. A save can appear in several filters.

| Filter | What it shows |
|---|---|
| **All** | Every Completed entry |
| **Unverified** | Saves still marked with a warning |
| **Unfinished upgrades** | Verified or unverified saves with older copies still available for review |
| **Upgrade results** | Saves with removal or retention outcomes, including copies you chose to keep |
| **Needs attention** | Unverified saves, late folder matches, problems saving metadata or history, and unresolved or failed cleanup |

**Review unverified**, **Finish upgrades** and **List → Clear visible** act only on the filtered results. Clearing the list keeps files and history. Expand **Download history** for **Review unverified** and **Finish upgrades** across remembered saves. These history actions cover items outside the 100 recent results and are independent of the Completed filter. Switch to **All** before clearing history for a period.

Expand **Upgrade results** on the matching **Completed** card to see which older copies were removed or kept. The helper saves these paths and results with the private Completed entry. Failed upgrades stay in **Queue**.

Choose **Actions → Open file** to open the saved video in your default application. TubePocket checks the file against its private save record and refuses missing, moved or replaced files. Use **Actions → Open folder** on a result to open the actual folder used for that save, including tag routes. New saves retain the resolved folder path and filesystem identity in private history across helper restarts. Older entries without this information omit the action. The helper refuses a missing, replaced or inaccessible folder.

**Remove from list** and **Clear completed** change the display. **Clear history** forgets private save details for the chosen period and keeps your files. **Delete from disk…** permanently removes an identified recent file, its matching JSON and that save’s history after confirmation.

## Automatic checks and privacy

The **Show video thumbnails** setting is saved by the local helper and defaults to off. When enabled, TubePocket requests only the verified artwork associated with reviewed videos, lazily for visible and nearby cards, with bounded concurrency. Disabling it stops thumbnail requests. Thumbnail loading does not determine whether a video can be downloaded.

- **Sticky panel across windows** opens TubePocket on new HTTPS pages. This can wake the helper. A sticky panel alone does not start a playlist review. Minimize keeps the launcher. **Close on this page** removes it for this visit. **Hide on this site** remembers the exact hostname. **Close everywhere** survives restarts until you choose **Open TubePocket** from Tampermonkey. Dock position and floating size and location are remembered
- **Close video tabs after a verified save** starts off. Turn it on before submitting and keep linked tabs loaded
- After permission acknowledgement, automatic checks can briefly play a visible player muted, read playlists and check direct file headers or read up to 1 MiB locally with FFprobe for an unknown resolution. Public video checks omit browser cookies. A paginated playlist can use a temporary anonymous session on its own origin. Direct downloads can follow redirects to other public HTTPS hosts
- **Collect tabs** reads the active profile’s Firefox session checkpoint locally and checks for updates during the review. It includes pinned and discarded tabs in normal windows. Private windows, closed tabs, history entries and unrelated addresses are excluded. Only recognized public single-video links and safe direct media addresses from the checkpoint enter the review. Eligible pages may be requested over the network
- If built-in discovery cannot establish an eligible source, the helper can use the optional system Python yt-dlp package to parse the fetched page offline. It does not run a second downloader
- Automatic quality checks and [site name retries](troubleshooting.md#stream-checks-and-transfers) start on. Use **Settings → Video quality & review → Check the best quality automatically** and **Settings → Privacy & diagnostics → Retry with the site name after HTTP 412 or 410**, respectively. Revoking permission also invalidates active reviewed jobs. Use Pause to hold existing work
- Comparison checks can wake network drives. Keep the rebuildable index `private/comparison-index.sqlite3` private. It contains file paths and match information. Private history can retain titles and source pages. Source URL export starts off. Inspect JSON and embedded metadata before sharing files
