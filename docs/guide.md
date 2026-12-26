# Using TubePocket

[Install or update](../README.md) · [Review a batch](#review-a-batch) · [Check for duplicates](#check-for-duplicates) · [Close the panel](#close-the-panel) · [Choose settings](#choose-settings) · [Find a download](#find-a-download)

## Review a batch

Open **Tampermonkey → Open TubePocket** on a page you have permission to save. Check the download folder in **Settings**. If you want the highest labeled direct file above your minimum, the default selection is usually enough. Check the host and title, then click **Download**.

Under **Videos → Filename pattern**, try `{author||site} - {title}`. This uses the author when available and the site when the author is missing or blank. If both fields are unavailable, the preview shows **Unknown** for that part.

For several pages, use **Collect tabs** after opening TubePocket in each tab. **Refresh** picks up changes and leaves newly found items unchecked. For a Firefox tab group, copy the group’s links and use **Paste links** on the same site. Check **Review manually** for pages that need another look. Copy those links before leaving the review.

![Two selected versions, one matching name and a partly known total](review.png)

**Est. 100.0 MiB + 1 unknown** means only one of these two files lists a size. Leave room for the other file and temporary storage. Changing the quality or unchecking a row updates the estimate. **Download 2** sends both files straight to the queue.

Selected videos appear first. Yellow text explains exclusions. **Needs attention** shows possible filename matches, earlier downloads, queued videos and files that need a decision. **Show all** brings the full list back. Download includes checked rows hidden by the filter.

### Pick up a saved queue

Open **Queue → Review saved queue** on the original site. The review starts with nothing checked. If you see **Select ready (12)**, one click checks those 12 direct files, including any outside the current filter. Check the folder and click **Download 12**. Unavailable items stay on the saved list.

![Panel pinned left with 12 of 13 saved videos selected and one needing attention](recovery.png)

If a link is unavailable, use **Open source page** when offered, or find the tab by its saved title. Open TubePocket there and repeat the review. When the original page address is missing and no activated tab matches the saved reference, TubePocket cannot open that page. Use **Forget item** to remove one unwanted saved choice. For a stream, check the playlist and audio on its original tab. Update and restart older helpers when idle if individual removal is disabled. Leave **Forget list** alone while you still need the remaining choices.

![Attention filter showing one unavailable saved choice with an unknown source page and Forget item available](unavailable.png)

## Check for duplicates

Under **Settings → Check for duplicates in**, enter an existing folder such as `~/Videos/Archive` and choose **+ Add folder**. You can add up to eight folders. Each starts with filename checks at the top level. A file named `Trail report [1080p] (2).mkv` can flag `Trail report [1080p].mp4`.

![Archive includes subfolders, JSON metadata and embedded tags. A second folder was skipped because its path could not be found](folders.png)

- **Include subfolders** checks nested libraries. Hidden entries and symbolic links are skipped. Add separately mounted filesystems as their own folders
- **Maximum scan depth** and **Maximum entries per folder scan** default to 24 and 20,000. Each comparison folder gets its own budget. The root is depth 0, and skipped directory entries count toward the entry limit. Raise the depth up to 128 or the entry limit up to 100,000. Saving a change clears previous checks. Settings names any bound that cut a scan short, and matches found within the bounds still appear. Enter 24 and 20,000 to restore the defaults
- **Check metadata** can flag a renamed video by its site and video ID, or by its original title and author. Keep the matching TubePocket JSON beside the video and rename both together. For example, use `Hike.mp4` and `Hike.json`. The recorded size must match the video. Multiple videos with the same base name, missing JSON or a JSON sidecar over 64 KiB leave filename checks available
- **Check embedded tags** reads local video headers with FFprobe’s seekable file-descriptor input, including files renamed without their JSON. This option starts off and appears with a compatible helper. Matching video and source identities plus measured dimensions can suggest a higher quality. A title and artist alone give a weaker hint. When the header lacks usable dimensions, quality stays unknown. An older FFprobe without this input reports a partial check. Your current selections stay in place
- **Refresh** checks again after a move or reconnect. An on-demand share gets up to two seconds to respond. A skipped folder won’t delay the other checks or prevent downloads. Look in Settings for the reason, such as a timeout or permission problem. If a folder changed, confirm the intended share is mounted before removing and adding it again

Expand **Folder candidates** on an item to see the full file paths and the evidence for each match. Use **Copy path** or **Open containing folder**. Opening requires a recent check and the same file and folder. If either changed or the check expired, choose **Refresh** in Settings. Basic and embedded checks can each contribute up to eight paths per item, with repeats shown once. The list reports when the display limit or a path that cannot be represented leaves additional matches off the list.

**Ignore folder matches for this item** exempts that row from folder-match actions in the current review while keeping its selected quality and saved-history decision. Choose **Use folder matches for this item** to restore them.

Folder matches are advisory hints and leave your current selection in place. Private history separately compares against the highest verified saved quality. A higher candidate that meets your minimum can be selected automatically, and the helper verifies the actual improvement before saving. Equal, lower, unknown or uncertain matches require individual selection. Two cuts can share a title and author. Leave the video checked to save another copy or use **Uncheck matches** to skip matching new files in bulk. **Undo** restores eligible choices. **Downloaded before** comes from saved history. Removing a folder leaves its files and your history alone.

Activated panels, including sticky panels, send proposed names and titles to the paired local helper. Enabling metadata adds the available site, video ID and author. Embedded checks also send the available source identifier to the local helper. Checks can wake network drives. Embedded checks open videos only in enabled folders. Basic results appear first. A partial embedded check can mean a deadline, an unreadable file or the 128-file batch limit. Refresh to retry. Large libraries can remain partial even after repeated refreshes. Select smaller folders for better coverage. The helper keeps up to 1,024 probe results in memory for up to a minute, and rebuilds the cache after restart. Before downgrading, turn off embedded checks and back up private settings while idle.

## Close the panel

![Panel menu showing an idle queue and the effect of quitting Firefox](visibility.png)

Open **Panel** to check what is running. If you need the transfers to pause, choose **Queue → Pause queue** first. Files already being verified or saved can finish.

- **Minimize to launcher** keeps this page available to TubePocket. The badge shows the current work. With sticky mode on, minimizing usually affects all open panels
- **Close on this page** removes the launcher, stops detection here and disconnects this page from automatic tab closure. Reopen it from Tampermonkey
- **Hide on example.org** appears in sticky mode. It covers this exact hostname across tabs and reloads. Opening it manually is a one-time visit. Choose **Allow auto-open on example.org** only to bring back automatic opening there

### When Firefox closes

Choose **Panel → Firefox exit settings** to set what happens when the last Firefox process for your Linux account exits. Closing one tab, hiding a window or keeping another profile open leaves Firefox running.

| Choice | What continues | When to choose it |
| --- | --- | --- |
| Keep running | Active and waiting jobs can finish, subject to your pauses | You want a batch to finish unattended. This is the default |
| Pause immediately | Transfers pause at the next read and waiting jobs stay put | You want network use to stop when you leave |
| Finish active downloads, then pause | Current transfers can finish. Waiting jobs stay put | You want to keep progress on open files without starting more |

If you reopen Firefox before the helper exits, the browser hold lifts. Manual pauses stay in place. After 60 seconds idle with Firefox closed, the helper can exit. Unfinished items return under **Review saved queue**. You will need fresh links and transfers start over. See [restart and upgrade steps](../README.md#restarting-a-session).

## Choose settings

**Settings** shows the helper connection, queue activity and save status. Changes save automatically. Watch for a warning before leaving. Reset the permission acknowledgement to prevent new reviews. Use Queue separately to stop existing work.

### Panel and tabs

- The header shows **Pinned left**, **Pinned right** or **Floating**. Click that label to change position. Pinning gives the page its own space alongside TubePocket. Floating overlays the page. Drag an edge to resize or double-click the grip to reset
- **Show details** opens the extra information and playback summary. **Hide details** closes them. Open any individual section as needed
- **Sticky panel across windows** opens Videos on new HTTPS pages. Those pages can be scanned and collected and may wake the helper. Leave it off to activate pages individually
- **Close video tabs after a verified save** starts off. Enable it before submitting if you want linked single-video tabs to close. Keep them loaded. Turning this off cancels existing links
- **Artwork** sets the icon and poster. Scroll to the end of Queue and Completed to see the full proportional poster, even after a long list. Click the header icon for a preview

### Quality and bandwidth

- **Min. height** defaults to 720p. Raise it to leave smaller files unchecked. Check below-minimum or unknown qualities individually
- **Choose quality per video** starts off. TubePocket uses the best available direct file, even if you previously chose a lower resolution. Turn this on to keep the saved resolution during review, pick a smaller file or choose another format. If your saved quality is unavailable, choose another before selecting the video
- **Concurrent** starts at two videos. Choose one for an unreliable connection or up to six if you have bandwidth and disk space to spare
- **Global KiB/s** limits the whole queue. Use 5120 for about 5 MiB/s or 0 for unlimited
- **HLS segments per video** starts at two. Try one for sequential requests. Higher values up to ten increase simultaneous requests per stream. The new value applies to transfers as they start
- **Check the best stream automatically** starts on. Turn it off if you want to pick the playlist before requesting it
- **Retry with the site name** starts on. Turn it off if you want to avoid sharing the page’s site with the stream host on a retry. See [when a retry applies](../README.md#site-name-retries-for-http-412-and-410)

### Folder and storage

- **Download folder** follows Firefox when blank. Custom folders must exist and be writable. If the destination is unavailable, reconnect it and choose **Check download folder again**. Jobs already queued keep their destination
- When using network storage, confirm the share is mounted before opening TubePocket. If the folder changes during a session, check the mount before reselecting the folder. A local folder at the same path can look valid when the helper first starts
- **Reserve disk space before each download** starts off. Enable it to catch low space sooner. A failed reservation pauses the queue. HLS assembly and embedded tags can need additional space
- **Clear partial downloads** frees data kept for failed or waiting items. Their rows remain and they start over next time. Active transfers and finished files stay intact
- **Save matching metadata JSON** starts on. Leave it on to keep a JSON sidecar with details about the video. **Embedded metadata** offers Detailed metadata, Keywords only and Off. Detailed is the default when the preference is unset. An earlier enabled preference becomes Keywords only and an earlier disabled preference becomes Off. The effective mode at embedding time applies. Tags travel with shared files. VLC 3 may show the filename as the title for MP4 and M4V, even with a readable title tag. See [embedded tags](../README.md#read-embedded-tags). Enable **Include source page URLs in saved JSON and detailed embedded metadata** only when you intend to share those addresses

![Settings showing matching JSON enabled, URL export disabled and Detailed metadata selected](settings.png)

### Troubleshooting

**Show private event log in Queue** keeps up to 100 recent events while the helper runs. Turning it off clears the list. **Save troubleshooting log for this page** writes a separate local file. Enable it only while [recording a problem](../README.md#record-a-problem-locally).

## Find a download

![Two active transfers showing progress, speed and time remaining](progress.png)

**Show new** jumps to the latest batch. Check **Settings → Download folder** for the destination. The name shown under Completed includes any number added to keep an existing file. **Open download folder** opens the currently validated effective destination.

![Two saved videos with a single elapsed time for each](saved.png)

**Saved in** includes pauses and final checks after the transfer starts. Time spent waiting in the queue is excluded. After a retry or resume, the time covers the successful attempt only. An older save can have no recorded time.

**Remove** clears one displayed result. **Clear completed** clears the list. **Clear history** also forgets past downloads for the chosen period. All three keep your files. **Delete…** permanently removes the saved file and matching metadata after confirmation. This option is available only for files the current helper saved and can still identify.

Private history retains individual saves beyond the latest 100 displayed results. **Open source page** can reopen a validated remembered address. Older save qualities stay unknown. Source addresses remain private by default. Clearing history removes the matching private details, while exported metadata stays with your files. See [upgrade and rollback](../README.md#upgrading-to-120) before changing versions.
