# Test a TubePocket development build

Build from a reviewed revision in a source checkout. Test in a separate, paired TubePocket installation under your regular user account. Use disposable media and browser profiles for testing any operation that changes or deletes files.

## Check and build

1. Run the checks offline with a disposable Firefox profile. Install the test dependencies available for your distribution, including Node.js, Python, geckodriver, Firefox and FFmpeg. From the source checkout, run the release suite

   ```bash
   node --check pocket.template.js
   node tests/filename_contract.cjs
   node tests/review_contract.cjs
   node tests/scheduler_contract.cjs
   node tests/state_contract.cjs
   node tests/tab_contract.cjs
   /usr/bin/python3 -B -m unittest discover -s tests
   /usr/bin/python3 -B tests/browser_check.py
   ```

   If your checkout includes the workflow test runner, use `/usr/bin/python3 -B tests/checks.py --release --run` to run its release suite. For checks selected from your branch diff, use `/usr/bin/python3 -B tests/checks.py --diff BASE HEAD --run` and replace `BASE` with the base commit

2. From the clean source checkout, build into a new private directory outside the checkout and the paired installation. Replace the example path with your kit location

   ```bash
   /usr/bin/python3 -B update.py kit /path/to/new-kit
   cd /path/to/new-kit
   sha256sum -c SHA256SUMS
   ```

3. Keep the verified archive, `deploy.py`, `engine.py`, `update.py` and checksums together. If someone else is testing, supply the absolute kit path, reviewed commit, version, printed Dev ID, archive SHA-256, test results and the cases to check

The Dev ID identifies packaged runtime contents. Direct builds use files in the checkout, so start from a clean tree to match the reviewed commit. Edit `pocket.template.js` for userscript changes. `VERSION` supplies the release number. Build native packages separately through the [release process](RELEASE.md).

## Deploy to your paired installation

1. Finish reviews, submissions, processing and transfers whose progress you need. If waiting selections remain, choose **Pause queue**. Resolve any unsaved state and close TubePocket panels
2. From the root of your paired installation, run the read-only preview, then repeat without `--check` when it passes

   ```bash
   /usr/bin/python3 -I /path/to/new-kit/deploy.py --check
   /usr/bin/python3 -I /path/to/new-kit/deploy.py
   ```

3. If the preview reports a paused queue with partial data or retry tickets, resume and finish that work first. If you decide to give up that progress, use the explicit discard flag with the preview and installation. Affected transfers may need to start again

   ```bash
   /usr/bin/python3 -I /path/to/new-kit/deploy.py --check --discard-partials
   /usr/bin/python3 -I /path/to/new-kit/deploy.py --discard-partials
   ```

4. Copy the script at the path printed by the installer into the **existing** Tampermonkey entry. Save, reload Firefox tabs, and compare the version and Dev ID in TubePocket with `/usr/bin/python3 pocket.py status`
5. Check the connection, download destination, history and queue. To recover an interrupted deployment, repeat the same command with `--recover` in place of the other flags

Installing a kit preserves pairing and restores the previous startup mode. If the helper had been explicitly stopped, start it when ready with `/usr/bin/python3 pocket.py start` from the paired installation.

## Return to stable

1. Finish or safely pause outstanding work and choose **Settings → Updates → Return to stable** when available
2. Let TubePocket verify and install the stable runtime. Your current private data stays with the installation
3. If **Browser update required** appears, open **TubePocket** from Applications, copy the paired script, replace the existing Tampermonkey entry and reload your tabs

Automatic stable replacement stays suspended while you run a development build. A paired installation registered with the native launcher can use **Return to stable**. See [updates and repair](troubleshooting.md#updates-and-repair) for blocked or interrupted operations.

### Restore the original snapshot

If you need the exact runtime and private data saved before the first kit in a test series, finish or safely pause work and run `/usr/bin/python3 -B update.py rollback` from the paired installation. The updater puts newer private data into the recovery directory it prints. Replace the existing Tampermonkey entry with the restored paired script. Downloaded media and browser preferences are outside the snapshot.

Keep `private/`, `.tubepocket/`, generated scripts and kits outside Git. If your paired installation is in a checkout, see [Git status after testing](troubleshooting.md#git-status-after-testing).
