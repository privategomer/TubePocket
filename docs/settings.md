# TubePocket settings reference

[Illustrated guide](guide.md) · [Troubleshooting](troubleshooting.md)

Open **Settings** and expand a group. Controls save as you edit. The status strip shows the helper connection and save state. If a value is invalid, choose **Fix setting** to jump to it. **Expand all settings** opens all groups, including their nested controls.

## Connection & permissions

Check the helper connection, startup or queue state and effective download folder. Acknowledge permission before TubePocket reviews or downloads videos. Revoking this setting invalidates active review choices. Use **Pause** to hold work. If a drive or network folder was unavailable, reconnect it and choose **Check download folder again**. Some actions require FFmpeg and compatible codecs. [Install and pair](guide.md#get-started)

## Video quality & review

| Setting | What it controls |
| --- | --- |
| **Check the best quality automatically** | On by default. Compares direct files and streams. A visible player may start muted to discover a source. You approve the download |
| **Minimum video quality (p)** | 720 by default, 1 to 8640. To accept a lower or unknown resolution, check its card individually |
| **Choose quality per video** | Off by default. Shows file versions on pages with separate links. Automatic reviews offer their available resolutions regardless |
| **Skip previously downloaded playlist videos** | On by default. Skips individual discovery for videos with unambiguous completed history. Use **Review all videos** in Videos for one full check |
| **Playable unverified files** | **Do not keep** by default. Choose **Save separately** to retain a playable file in TubePocket Unverified or **Save normally with a warning** to list it in Completed |
| **Advanced → Maximum videos per review** | 250 by default. Set a positive whole number at least as large as the reported playlist size |
| **Advanced → Same-site lookup delay (seconds)** | 1 by default, 0.25 to 30. Each admitted same-site page lookup adds up to 10%, capped at 0.25 seconds. Site-requested waits still apply |

## Folders & filenames

| Setting | What it controls |
| --- | --- |
| **Download folder** | Enter an existing writable absolute path or `~/folder`. Empty follows Firefox. Queued items keep their selected destination |
| **Temporary processing folder** | Enter an existing writable absolute path or `~/folder`. Empty uses the helper’s TMPDIR or `/var/tmp`. Existing partial downloads keep their folder |
| **Filename pattern** | Defaults to `{title}`. Use field names, fallbacks and optional groups. The preview shows the result before any filesystem truncation and collision numbering |
| **Filename length** | Choose the filesystem maximum or a smaller limit of 64, 128 or 220 bytes |
| **Route downloads by tag** | Matches case-sensitive tags. Use a relative path beneath the effective download folder or an absolute path. Adding a route or approving its use can create missing folders. Preview the path and choose between conflicts before downloading |

[See examples for naming, tags and routing](guide.md#names-and-tags)

## Duplicates & upgrades

| Setting | What it controls |
| --- | --- |
| **Comparison folder** | Add a library with **+ Add folder**. For each root, choose **Include subfolders**, **Check metadata** for matching JSON sidecars or **Check embedded tags** to read metadata in the files. Use **Refresh** after the files change |
| **Remove older copies after a verified upgrade** | On by default. Each upgrade still needs explicit approval of the exact originals. Review the permanent removal count |
| **Advanced → File review lifetime (minutes)** | 120 by default, 10 to 1440. Recheck expired measurements before approving an upgrade |
| **Advanced → Maximum scan depth** | 24 by default, 0 to 128. Each folder root is depth zero |
| **Advanced → Maximum entries per folder scan** | 20,000 by default, 1 to 100,000. Skipped entries count toward the limit |

## Tags & metadata

| Setting | What it controls |
| --- | --- |
| **Save metadata in a separate JSON file** | On by default. `Echoes.mp4` gets `Echoes.json`, independently of embedded metadata |
| **Embedded metadata** | **Detailed metadata** by default. Choose **Keywords only** or **Off** as needed. TubePocket writes supported metadata without re-encoding |
| **Include source page URLs in saved JSON and detailed embedded metadata** | Off by default. Enable when you want exported metadata to include the source address. Check what you are sharing before distributing saved media or JSON |

## Queue & speed

| Setting | What it controls |
| --- | --- |
| **Simultaneous downloads** | 2 by default, 1 to 6 |
| **Speed limit (KiB/s)** | 0 for unlimited, or a shared limit from 1 to 1,048,576 KiB/s |
| **When Firefox closes** | **Keep running** by default. Choose **Pause immediately** or **Finish active downloads, then pause** if you prefer |
| **Clear partial downloads…** | Frees retained partial data after confirmation. An affected retry starts over |
| **Advanced → Stream segments per video** | 2 by default, 1 to 10. Applies when a transfer starts. Readers share the configured bandwidth limit |
| **Advanced → Reserve disk space before each download** | Off by default. Plans space for a direct file or one HLS segment at a time. Assembly and embedding may require additional space |

[Automatic download recovery](troubleshooting.md#automatic-download-recovery) runs without additional settings. Accepted downloads keep their quality, folder, filename and metadata choices across restarts. The helper honors deliberate pauses and permission changes. A site wait frees a download slot. **Simultaneous downloads** still limits total transfer concurrency.

## Tabs & appearance

| Setting | What it controls |
| --- | --- |
| **Sticky panel across windows** | Off by default. Opens on new HTTPS pages except where hidden. Open panels share layout and minimization |
| **Close video tabs after a verified save** | Off by default. Turn on before submission and keep linked tabs loaded. Tampermonkey may leave a window’s last tab open |
| **Show video thumbnails** | Off by default. Requests images for visible and nearby cards when enabled |
| **Artwork** | **Professional** by default. Choose **Ooh la la**, **lololol** or a theme you installed locally. **View poster** jumps to the current artwork |

The panel’s **Floating** or **Pinned** menu controls docking. Resize the panel by its edges and drag the floating panel to move it. [See appearance and tab controls](guide.md#customize-tubepocket)

### Local themes

1. In the paired runtime folder, create `private/themes/eclipse/`. Each theme ID starts with a lowercase letter, can include lowercase letters, digits, underscores and hyphens, and is at most 40 characters. Pick an ID distinct from the bundled ones. TubePocket ignores a local theme with the same ID as a bundled theme
2. Add the same three files used in a bundled `art/<id>/` theme. Use regular files and directories

   | File | Format |
   | --- | --- |
   | `theme.ini` | UTF-8 text with one `[theme]` section |
   | `poster-560.png` | 560 × 512 pixels, 8-bit RGB or RGBA PNG |
   | `icons/icon-48.png` | 48 × 48 pixels, 8-bit RGB or RGBA PNG |

   For example, `private/themes/eclipse/theme.ini` could contain

   ```ini
   [theme]
   name = Eclipse
   tagline = Videos for later.
   accent = #aad8ff
   downloadAccent = #fee093
   ```

   Use up to 32 characters for the name and 90 for the tagline. The optional `decorativeText` field accepts up to 120 characters. Choose two six-digit hex colors with enough contrast to read on the panel

3. Open **Settings → Tabs & appearance** and choose **Eclipse**. TubePocket checks the folder when you open Settings and every five seconds while the artwork choices are visible. The existing paired script can display local themes. Keep the theme folder in the paired runtime's `private/` directory

If a theme is missing, check the ID, filenames, image dimensions and INI fields. TubePocket skips invalid themes and symbolic links.

## Updates

**Automatic stable updates** starts enabled for an installation registered with the native launcher. A daily check finds a published stable release. A verified update waits for safe activation. **Check now** requests a check and **Update history** lists recent results. **Install update** appears when an update is available for manual installation. A local development build stays pinned until you choose **Return to stable**. [Maintain TubePocket](guide.md#maintain-tubepocket)

## Download history

Use **Review unverified** or **Finish upgrades** to find older results, including entries cleared from **Completed**. Select **Last hour**, **Last 24 hours** or **All time** before choosing **Clear history**. Clearing records affects duplicate checks and keeps your files on disk.

## Privacy & diagnostics

| Setting | What it controls |
| --- | --- |
| **Retry with the site name after HTTP 412 or 410** | Starts on. Sends the HTTPS site name to the relevant stream host after a qualifying refusal. The retry omits the page path and browser cookies |
| **Show private helper events in Status** | Off by default. Open the status row on any tab and expand **Recent helper events**. Turning this off clears the helper’s in-memory event list. The troubleshooting log has separate controls |
| **Save troubleshooting log for this page** | Off by default. Records local events until you stop, navigate or reach the size limit. **Clear troubleshooting log** removes it after recording stops |

[Read about automatic checks and privacy](guide.md#automatic-checks-and-privacy)
