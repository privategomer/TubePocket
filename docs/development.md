# Testing TubePocket development builds

Use a separate source checkout for development and one existing paired installation for hands-on testing. Keep the same port, startup mode, pairing, settings, history, destination and Tampermonkey entry across builds.

## Prepare a build

1. Review the source changes, including new files. Run the [offline checks](../README.md#help-and-development) with synthetic inputs. Record which checks ran and which still need integration testing.
2. From the source checkout, create a kit in a new private directory outside both the checkout and the paired installation. Use a fresh path for each build.

   ```bash
   python3 -B update.py kit /path/to/new-kit
   ```

3. Verify the output with `sha256sum -c SHA256SUMS` from the kit directory. Keep the archive, `deploy.py`, `engine.py`, `update.py` and checksums together. Keep pairing data, generated userscripts and backups in the installation.
4. In the private handoff, include the release number from `VERSION`, the printed Dev ID, archive SHA-256, test results and the features to check. Give the full deployment command with an absolute path to the kit's `deploy.py`. Include the expected absolute userscript path when the installation folder is known.

The Dev ID identifies the runtime contents, including local edits. Documentation and test changes alone leave it unchanged. Keep the source revision and any pending changes available for review.

## Test in the paired folder

Follow [Test a development build in place](../README.md#test-a-development-build-in-place). Check the target with `--check` if the installation path is uncertain. Resolve any [registration conflict](troubleshooting.md#helper-connection) before proceeding. Finish jobs and retries and close panels before deployment.

Replace the contents of the existing Tampermonkey entry with the script at the printed path. Reload the tabs and match the panel's Dev ID to `python3 pocket.py status`. Check connectivity, destination, history and pending choices before testing the changed features. Use disposable files for operations that can replace or remove media.

Apply subsequent kits to the same folder. The updater keeps the first verified backup for the whole test series. A rollback restores that original runtime and private data together. It cannot undo media changes or browser preferences. After rollback, replace the same Tampermonkey entry with the restored script. For an interrupted deployment, keep the kit and [recover in place](troubleshooting.md#development-builds).

## Keep source and test data separate

Review and publish from the source checkout. Include the real updater and engine sources, the deployment script, tests, documentation and ignore rules alongside the runtime changes. Keep generated kits outside Git. A kit directory named `deploy-<eight-digit hexadecimal Dev ID>` is also ignored if copied into a checkout.

If the paired folder itself is a checkout, [expect local changes after deployment](troubleshooting.md#git-status-after-testing). A successful owner test confirms the tested behavior for that build. Record the result separately from automated checks, code review and release approval.
