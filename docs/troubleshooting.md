# TubePocket troubleshooting

[Install and common tasks](../README.md) · [Settings and controls](guide.md)

## Helper connection

- If Settings shows **Offline**, confirm the paired script came from this installation. Run `/usr/bin/python3 pocket.py status` in the project folder. This can start the helper when on-demand startup is enabled
- Check on-demand startup with `systemctl --user status tubepocket.socket tubepocket.service`. A listening socket and idle service are normal. For manual startup, run `/usr/bin/python3 pocket.py start`
- To switch to manual startup, finish queued work, close activated panels, run `systemctl --user disable --now tubepocket.socket`, then run `/usr/bin/python3 pocket.py stop`
- Before moving an on-demand installation, switch to manual startup. Move the generated `tubepocket.socket` and `tubepocket.service` out of `~/.config/systemd/user/` (or `$XDG_CONFIG_HOME/systemd/user/`), run `systemctl --user daemon-reload`, then run `/usr/bin/python3 pocket.py enable` from the new installation folder

## Updating and restoring a backup

- If `stop` refuses to exit, check Queue for active, paused or waiting jobs. Let them finish. Stopping discards partial data for failed jobs. Finish any retries you need before [updating](../README.md#update)
- For a rollback option, back up the stopped installation, including `private/`, in secure storage before replacing the program files
- If you need to roll back, stop while idle and back up the newer installation separately. Restore the earlier program files and their matching `private/` backup together. Replace the Tampermonkey entry with that backup’s paired script and reload the tabs. Older helpers can reject fallback filename patterns or drop route settings
- Check the pairing, destination, history and pending choices before resuming. Account for files saved since the backup. Keep the newer backup to restore its settings and edits later

## Review and missing choices

- Use **Redetect** if the page changed. If a batch misses a source that requires playback, open TubePocket on the original page. Check **Review manually** for inputs that need attention
- For a saved choice with an unavailable link, open its source page when offered and try **Review saved queue** again. Use **Forget item** to remove just that choice
- Review a fresh choice after a link expires. A host denial or rate limit ends that check. Respect the host’s access decision
- For a linked tab that stayed open after saving, check its panel, confirm the script has the Tampermonkey tab-close grant, and keep the tab loaded. Reloading the page drops the existing link to that transfer

## Stream checks and transfers

- Open **Queue** to see whether a failure occurred during a direct request, playlist check, segment transfer, assembly or verification
- **Resume** can reuse data when the source and retained content still match. **Restart** fetches from the beginning. Review a different source or rendition if the original address is gone or the file fails verification
- **Retry with the site name** retries once after a playlist returns HTTP 412 or the first video segment on the same host returns HTTP 410 before sending any media. Only that host gets the page origin and site-root referrer on the retry and later requests for that stream. Turn this setting off to prevent automatic sharing. The separate **Share** option sends the site name from the first request to selected HLS hosts
- If assembly fails after all segments arrive, check the error category in **Queue**. Allow disk space for the segments and output. TubePocket tries to correct some timestamp errors locally. If timing still fails or audio is missing, choose another stream
- Portrait HLS uses the confirmed quality label for `{quality}` and measured pixel height for `{height}`. A 1080p portrait file can be 1080 × 1920

## Folders and files

- Reconnect an unavailable download folder and choose **Check download folder again**. Confirm the correct network share is mounted before reselecting the path
- If a matching tag destination changes or disappears, restore the intended folder or edit the rule. Use **Check destination again** when offered. Review the path for each video before submitting
- If a duplicate candidate no longer opens, choose **Refresh** in Settings and inspect the new result
- For partial duplicate checks, read the affected folder’s status in Settings. A depth or entry notice gives the configured cutoff. You can raise the relevant bound, or add a smaller folder as its own root
- Free space for transfers, assembly and optional embedding. **Clear partial downloads** frees retained partial data. Retry affected items afterward
- **Session not saved** can indicate a full disk or unwritable private folder. Check permissions and free space, then back up `private/` before stopping the helper

## Record a problem locally

1. In the affected tab, enable **Settings → Save troubleshooting log for this page**
2. Repeat the issue on material you have permission to access. Start recording before the review, submission or retry you want to capture
3. Choose **Logging this page · Stop**. Read the JSON lines in `TubePocket-debug.log` next to `pocket.py`. Follow entries with the same `session` and, for transfers, the same `attempt`
4. Look for the review outcome or HTTP status, transfer stage, verification category, or `tab_close` result. The log is local and omits credentials, raw addresses and titles. Keep it private and describe the problem with a synthetic example when reporting it

Recording stops on navigation or when the log reaches 64 KiB. Use **Clear troubleshooting log** to delete the local file after stopping any recordings. See [ordinary help](../README.md#help-and-development) or [SECURITY.md](../SECURITY.md) for sensitive reports.
