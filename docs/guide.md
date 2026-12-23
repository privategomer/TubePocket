# Using TubePocket

[Install or update](../README.md) · [Review a batch](#review-a-batch) · [Check filenames](#check-filenames) · [Close the panel](#close-the-panel) · [Choose settings](#choose-settings) · [Find a download](#find-a-download)

## Review a batch

Open **Tampermonkey → Open TubePocket** on a page you have permission to save. Check the download folder in **Settings**. If you want the highest labeled direct file above your minimum, the default selection is usually enough. Check the host and title, then click **Download**.

For several pages, use **Collect tabs** after opening TubePocket in each tab. **Refresh** picks up changes and leaves newly found items unchecked. For a Firefox tab group, copy the group’s links and use **Paste links** on the same site. Check **Review manually** for pages that need another look. Copy those links before leaving the review.

![Two selected versions, one matching name and a partly known total](review.png)

**Est. 100.0 MiB + 1 unknown** means only one of these two files lists a size. Leave room for the other file and temporary storage. Changing the quality or unchecking a row updates the estimate. **Download 2** sends both files straight to the queue.

**Needs attention** shows possible filename matches, earlier downloads, queued videos and files that need a decision. **Show all** brings the full list back. Download includes checked rows hidden by the filter.

### Pick up a saved queue

Open **Queue → Review saved queue** on the original site. The review starts with nothing checked. If you see **Select ready (12)**, one click checks those 12 direct files, including any outside the current filter. Check the folder and click **Download 12**. Unavailable items stay on the saved list.

![Panel pinned left with 12 of 13 saved videos selected and one needing attention](recovery.png)

If a link is unavailable, visit its original tab, open TubePocket there and repeat the review. For a stream, check the playlist and audio on that tab. Leave **Forget list** alone while you still need the remaining choices.

## Check filenames

Under **Settings → Check filenames in**, enter an existing folder such as `~/Videos/Archive` and choose **+ Add folder**. Add up to eight folders. Select **Refresh** after moving files or connecting a drive. If a folder changed, check which drive is mounted before removing and adding it again.

Once you add a folder, activated panels automatically check candidate names, including in sticky mode. Titles and proposed names go to the paired local helper. The comparison makes no external requests. Keep folder paths and filenames private.

A file named `Trail report [1080p] (2).mkv` can flag `Trail report [1080p].mp4`. TubePocket compares the page title and proposed name, ignoring case and common video extensions. It checks the top level only. A large folder can give a partial result. Check **Settings** for the last check time and any missing or incomplete folders.

A similar name is a hint. Both cuts of a film could have the same name. Leave the match checked to save another copy or choose **Uncheck matches** to skip matching new files in bulk. **Undo** restores eligible choices. Removing a folder stops future checks and leaves its files alone. **Downloaded before** is separate and uses your saved history.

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
- **Artwork** sets the icon and poster. The poster scales into the space after short Queue and Completed lists. Click the header icon for a preview

### Quality and bandwidth

- **Min. height** defaults to 720p. Raise it to leave smaller files unchecked. Check below-minimum or unknown qualities individually
- **Choose quality per video** starts off. TubePocket uses the best available direct file, even if you previously chose a lower resolution. Turn this on to keep the saved resolution during review, pick a smaller file or choose another format. If your saved quality is unavailable, choose another before selecting the video
- **Concurrent** starts at two videos. Choose one for an unreliable connection or up to six if you have bandwidth and disk space to spare
- **Global KiB/s** limits the whole queue. Use 5120 for about 5 MiB/s or 0 for unlimited
- **HLS segments per video** starts at two. Try one for sequential requests. Higher values up to ten increase simultaneous requests per stream. The new value applies to transfers as they start
- **Check the best stream automatically** starts on. Turn it off if you want to pick the playlist before requesting it
- **Retry with the site name** starts on. Turn it off if you want to avoid sharing the page’s site with the stream host on a retry. See [when a retry applies](../README.md#site-name-retries-for-http-412-and-410)

### Folder and storage

- **Download folder** follows Firefox when blank. Check the displayed fallback or enter an existing writable path. Jobs already queued keep their destination
- **Reserve disk space before each download** starts off. Enable it to catch low space sooner. A failed reservation pauses the queue. HLS assembly and embedded tags can need additional space
- **Clear partial downloads** frees data kept for failed or waiting items. Their rows remain and they start over next time. Active transfers and finished files stay intact
- **Save matching metadata JSON** starts on. Leave it on to keep a companion file with details about the video. **Embed detected tags in the video** makes tags travel with a shared file. Leave it off to keep those details separate

### Troubleshooting

**Show private event log in Queue** keeps up to 100 recent events while the helper runs. Turning it off clears the list. **Save troubleshooting log for this page** writes a separate local file. Enable it only while [recording a problem](../README.md#record-a-problem-locally).

## Find a download

![Two active transfers showing progress, speed and time remaining](progress.png)

**Show new** jumps to the latest batch. Check **Settings → Download folder** for the destination. The name shown under Completed includes any number added to keep an existing file.

![Two saved videos with a single elapsed time for each](saved.png)

**Saved in** includes pauses and final checks after the transfer starts. Time spent waiting in the queue is excluded. After a retry or resume, the time covers the successful attempt only. An older save can have no recorded time.

**Remove** clears one displayed result. **Clear completed** clears the list. **Clear history** also forgets past downloads for the chosen period. All three keep your files. **Delete…** permanently removes the saved file and matching metadata after confirmation. This option is available only for files the current helper saved and can still identify.
