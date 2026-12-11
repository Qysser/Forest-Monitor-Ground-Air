# Desktop release channel

The integration branch is the development source. Stable desktop packages are distributed through versioned GitHub Releases in the ground–air repository until a dedicated repository is available.

- Tag: `desktop-vMAJOR.MINOR.PATCH` (non-draft, non-prerelease).
- Asset: `ForestGuard_Desktop_Update.zip`.
- Require the GitHub asset SHA-256 digest and an exact version match in `desktop-version.json`.
- Package only approved desktop source/asset files; exclude local SQLite files, captures, settings, sensor coordinates, tokens, virtual environments, and the checkpoint. Model updates are independently versioned and evaluated.
- Update is offered at startup and applied only after consent, with backup and path/size/hash validation.
- Windows bootstrap is installed once; subsequent normal launches use the branded shortcut.

**Status:** protocol and local update archive validation implemented in the maintenance candidate. No production desktop release asset has been published yet. Do not advertise a released updater before end-to-end validation.
