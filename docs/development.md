# Testing TubePocket development builds

Use a separate source checkout for development and one existing paired installation for hands-on testing. Keep the same port, startup mode, pairing, settings, history, destination and Tampermonkey entry across builds.

## Local test handoff

The lead agent prepares a verified kit when a change is ready for hands-on testing. Tell the lead which local branch or worktree to use. The owner runs the installer and updates the existing Tampermonkey entry. Preparing the kit leaves the installation, queue and service alone.

If your private workspace provides the optional `deploy.sh` wrapper, run it there with a local branch name or the full path to a clean registered worktree. Run it without arguments in a terminal to choose interactively. The wrapper packages the selected commit and prints the kit path and installation commands. A branch name always selects committed content, even if that branch has local edits. A worktree path rejects pending changes. Use only a trusted revision.

## Prepare a build

1. Review the source changes, including new files. Run the [offline checks](../README.md#help-and-development) with synthetic inputs. Record which checks ran and what still needs hands-on testing
2. Use the wrapper if available. For a direct build, run the following from the source checkout with a fresh private path outside the checkout and installation

   ```bash
   python3 -B update.py kit /path/to/new-kit
   ```

3. Verify the output with `sha256sum -c SHA256SUMS` from the kit directory. Keep the archive, `deploy.py`, `engine.py`, `update.py` and checksums together. Keep pairing data, generated userscripts and backups in the installation
4. Give the owner the full kit path, source commit, release number from `VERSION`, the printed Dev ID, archive SHA-256, test results and the features to check. Include copyable commands for preflight and deployment, the expected userscript path and the return procedure. Use absolute paths in the private handoff

The Dev ID identifies the runtime contents. Direct builds include local edits to runtime files. Documentation and test changes alone leave it unchanged. Keep the source revision and any pending changes available for review.

## Test in the paired folder

Follow [Test a development build in place](../README.md#test-a-development-build-in-place). Finish reviews and any transfers or retries whose progress you need. If jobs remain, [pause the queue and stop the installed helper](troubleshooting.md#stopping-with-a-paused-queue) first. The installer refuses waiting, held and failed jobs even when paused. Stopping discards partial downloads and retry tickets. Clearing the queue removes choices.

Close panels and run the supplied `deploy.py --check` command from the paired folder. Resolve any [registration conflict](troubleshooting.md#helper-connection) or unsaved changes and repeat the check until it passes. Run the same command without `--check` to install. The updater restores the previous startup mode. An explicit stop suspends automatic startup until you run `/usr/bin/python3 pocket.py start`.

Replace the contents of the existing Tampermonkey entry with the script at the printed path. Reload the tabs and match the panel's Dev ID to `python3 pocket.py status`. Check connectivity, destination, history and pending choices before testing the changed features. Use disposable files for operations that can replace or remove media.

Apply subsequent kits to the same folder. To switch runtimes while keeping current private files, deploy a verified kit built from the earlier commit. Finish reviews first because older versions may discard newer fields when saving. The updater keeps the first verified backup for the whole test series. A rollback restores that original runtime and private data together. It cannot undo media changes or browser preferences. After rollback, replace the same Tampermonkey entry with the restored script. For an interrupted deployment, keep the kit and [recover in place](troubleshooting.md#development-builds).

## Keep source and test data separate

Review and publish from the source checkout. Include the real updater and engine sources, the deployment script, tests, documentation and ignore rules alongside the runtime changes. Keep generated kits outside Git. A kit directory named `deploy-<eight-digit hexadecimal Dev ID>` is also ignored if copied into a checkout.

If the paired folder itself is a checkout, [expect local changes after deployment](troubleshooting.md#git-status-after-testing). A successful owner test confirms the tested behavior for that build. Record the result separately from automated checks, code review and release approval.
