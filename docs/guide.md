# TubePocket reference

[Install and common tasks](../README.md) · [Duplicate checks](#duplicate-checks) · [Names and tags](#names-and-tags) · [Queue and recovery](#queue-and-recovery) · [Troubleshooting](troubleshooting.md)

## Review and media

TubePocket looks for direct MP4, WebM and M4V files and complete, unencrypted on-demand HLS streams on public HTTPS hosts. HLS saves as MP4 without re-encoding. Live streams, DASH, embedded frames and media requiring login are outside this workflow.

| Control or result | What it means |
| --- | --- |
| **Check the best quality automatically** | Compares eligible direct files and HLS streams, favoring higher resolution. TubePocket picks a supported audio track, preferring the playlist default. **Best confirmed so far** means a potentially better choice remains unchecked |
| **Choose quality per video** | Pick another direct version or keep a saved resolution. For HLS, use the stream’s quality and audio menu when available. If refreshing an expired choice changes it, review the replacement before clicking **Download** again |
| **Min. height (p)** | Defaults to 720p. Check a smaller or unlabeled choice individually when offered |
| **Collect tabs** / **Refresh** | Combine loaded tabs where TubePocket is open. Refresh updates the list and adds new items unchecked |
| **Paste links** / **Review playlist** | Review up to 250 videos on the current site. For playlists, load more entries on the page and choose **Review again** |
| **Needs attention** | Filter to earlier saves, possible matches and other decisions. Hidden checked rows still download. Use **Show all** to see the whole selection |
| **Review manually** | Copy links the batch could not check before leaving the review. They can contain private information |
| **Filename** / **Est.** | Expand a filename to see the preview. The batch estimate adds listed sizes and counts unknown sizes separately |

## Duplicate checks

| Setting or result | What to check |
| --- | --- |
| **Check for duplicates in** | Add up to eight existing folders in Settings. Filename checks start at the top level. Turn on **Include subfolders** for nested folders. Add other mounts separately |
| **Maximum scan depth** / **Maximum entries per folder scan** | Defaults are 24 levels and 20,000 entries per root. Raise them independently to 128 and 100,000. The root is depth 0. Skipped entries count. Settings identifies limits reached |
| **Check metadata** / **Check embedded tags** | Find renamed videos using adjacent TubePocket JSON or tags inside the media. Keep paired names together, such as `Hike.mp4` and `Hike.json`. A partial check can still find matches |
| **Folder candidates** | Inspect full paths and match reasons. **Copy path** copies a filename with its path. **Open containing folder** requires a recent check and unchanged file and folder |
| **Ignore folder matches for this item** | Exempt one row from folder matches in this review. Its quality and history still apply. **Uncheck matches** skips matching rows in bulk |
| **Downloaded before** | Private history tracks the highest verified save. A higher choice meeting your minimum can be selected automatically. The helper verifies the improvement before saving. Select a repeat individually |

## Names and tags

Under **Videos → Filename pattern**, start with `{title}` or click a field in **Metadata** to insert it. Try `{author||site} - {title} [{quality}]`. The first nonblank field wins. If both are missing, that part becomes **Unknown**. The final quality and a collision number can change the name.

| Control | Effect |
| --- | --- |
| **Edit review tags** | Applies to all ready items in this review, including unchecked ones. Enter one tag per line, such as `travel` or `trip=lake`. Click **Apply tags** and check **Effective tags** |
| **Merge** / **Replace** | Merge combines distinct plain tags and keeps the last value for each case-sensitive key. Entering `trip=lake` replaces a detected `trip=city`. Replace uses only your list. An empty Replace clears tags |
| **Edit item tags** | Override the batch for one video. **Reset tags** removes the edit at the current scope. **Edit all ready items** returns to the batch |
| **Download folder** | Choose an existing writable folder or leave blank to follow Firefox |
| **Route downloads by tag** | Match an exact tag, including case, to an existing subfolder or absolute path. No match uses the normal folder. If several different folders match, choose one for each video |
| **Save matching metadata JSON** | By default, save video details alongside the media |
| **Embedded metadata** | Choose **Detailed metadata** (default for new installs), **Keywords only** or **Off**. The setting in effect when embedding starts applies |

## Queue and recovery

- **Pause queue** holds transfers at the next read. Verification and saving can finish. Right-click a job for individual actions. **Resume** can reuse retained data. **Restart** begins again
- Drag waiting rows to reorder them. **Download… → Now** can start one job even when the queue is paused
- **Edit waiting tags** applies to selected waiting jobs. Changes to tags or rules leave each job’s approved folder fixed. Check the path in Queue
- **Concurrent** starts at two videos. **HLS segments per video** starts at two requests per stream. **Global KiB/s** limits all transfers together. Zero means unlimited
- **Reserve disk space before each download** can catch low space early. Allow extra space for assembly and embedding
- **Panel → Firefox exit settings** lets the queue keep running by default, pause immediately or finish active downloads then pause. With Firefox closed, the helper can exit after 60 idle seconds

After a helper restart, open **Queue → Review saved queue** on the original site. Use **Select ready** or choose individual items. Recheck streams on their original pages. Check tags and destinations again, click **Download**, then **Resume queue** if paused. Saved choices require fresh approval and transfers start over. **Forget item** removes just one saved choice.

## Completed and history

**Completed** shows the latest 100 results. **Open download folder** opens the current normal folder. For a remembered page, expand **Full source URL** or choose **Open source page**.

**Remove** and **Clear completed** change the display. **Clear history** forgets private save details for the chosen period and keeps your files. **Delete…** permanently removes an identified recent file, its matching JSON and that save’s history after confirmation.

## Automatic checks and privacy

- **Sticky panel across windows** opens TubePocket on new HTTPS pages. They can join tab collection and wake the helper. **Panel → Close on this page** stops scanning here. Minimizing keeps the page active
- **Close video tabs after a verified save** starts off. Turn it on before submitting and keep linked tabs loaded
- After permission acknowledgement, automatic checks can briefly play a visible player muted, read playlists and check direct file headers or one byte. Batch page requests omit cookies. Direct downloads can follow redirects to other public HTTPS hosts
- Automatic quality checks and [site name retries](troubleshooting.md#stream-checks-and-transfers) start on. Change them in **Settings → HLS streams**. Reset permission in Settings to block new reviews. Pause existing work separately
- Comparison checks can wake network drives. Private history can retain titles and source pages. Source URL export starts off. Inspect JSON and embedded metadata before sharing files
