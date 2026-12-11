# V1.0.1 maintenance candidate

Extract these four bootstrap files into the already installed V1 directory and close the old application. Run Install_ForestGuard.cmd once. It patches the existing geographic view, creates a branded Windows desktop shortcut and uses the local .venv (or offers to create it with installed Python 3.12). The shortcut verifies required imports, asks before installing missing dependencies, checks the GitHub update channel and launches the local desktop app.

The map uses Leaflet 1.9.4 and OpenStreetMap tiles with attribution. It displays registered sensors and stored zone centers, not fabricated live aircraft locations. Leaflet library and map tiles require Internet availability. See https://operations.osmfoundation.org/policies/tiles/ for the tile service terms.

Local data, model and prior application source are preserved. Source of the full V1 application is not yet included in this branch; these scripts are a maintenance patch for the existing installation. Windows and live network validation are pending.
