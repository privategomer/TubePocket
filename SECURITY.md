# Security

Keep vulnerabilities and private data out of public issues, discussions and pull requests. Use [Report a vulnerability](https://github.com/privategomer/TubePocket/security/advisories/new) on the repository if available. If it is unavailable, ask the maintainer for a private reporting channel without describing the flaw publicly.

Include the affected version, impact and steps using synthetic data. Never attach real URLs, media, cookies, credentials, logs, personal paths or the generated userscript.

The helper uses a local pairing key. Keep the installed script and `private/` off shared storage and sync services. If a key is exposed, disable the script, stop the helper, move the key and generated script out of `private/` to a secure location, then start the helper to generate a new pair. Replace the installed script and reload affected tabs. Preserve and protect `limits.json`, `history.json`, `pending.json` and `session.json` during pairing recovery. These files can reveal folder names, titles, filenames and past activity.
