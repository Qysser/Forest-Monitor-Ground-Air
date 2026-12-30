# Desktop distribution and update channel

The integration branch is the development source. The Windows launcher checks [update-channel.json](update-channel.json) at startup, comparing semantic versions. The current deployed baseline is 1.5.11 (immutable payload f7a81e2321e7b6fb8ae52a48f25a63c25553ae04). The 30 December research freeze is documentation-only; the manifest is unchanged. See [field evidence](../evidence/field-trial-2026-12-30/README.md) and [rollback archive](../docs/archive/INDEX.md).

To publish a subsequent version:
1. Test the intended desktop source files and version metadata.
2. Commit approved replacement files under desktop/distribution/ (including desktop-version.json).
3. Publish a manifest with version, the exact 40-character distribution commit SHA, and a files object keyed by approved relative paths. Each value contains size (bytes) and sha256 (hex).
4. The launcher offers the update after explicit user consent, downloads only the named files from that immutable commit, verifies hashes and size, creates a backup and applies only allowed paths.

The updater does not replace SQLite data, sensor coordinates, local settings, captures, virtual environments, the checkpoint or its own launcher. Model updates must retain independent research provenance.

GitHub Releases can later provide packaged installers; the manifest-based maintenance channel does not require the user to download a new archive for each source update.

**Historical launcher validation (1.0.1):** local synthetic manifest tests, checksum rejection, forbidden-path rejection and preservation of records passed. The baseline does not distribute a newer update yet. End-to-end Windows update delivery and external map loading remain to be tested.
