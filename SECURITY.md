# Security

## Reporting a problem

If you find a security problem in Sim Coach, please report it privately rather than in a public
issue:

- on GitHub: the repository's **Security** tab → **Report a vulnerability**, or
- by email: rogersswai@icloud.com

Please describe what you found and how to reproduce it. Fixes go into the latest version on `main`;
older versions are not maintained.

## What Sim Coach does and does not do

- **Your drives stay on your PC.** Drives, analysis and stored results are files in the app's own
  folder, and the app sends nothing to the internet while it runs. The one thing the app writes
  outside its folder by itself: the first automatic clean-up of old drives that removes anything
  keeps a copy of what it removes in `sim-coach-backups`, beside the app folder, on the same PC.
  A backup you make on the **Back up and restore** page is written into `backups` in the app folder and
  goes nowhere by itself.
  Only these go further, and each is something you start yourself:
  - **installing:** `start.bat` downloads the packages listed in `requirements.lock` from PyPI when
    they are not installed yet;
  - **the drive-conversion tool** (`python -m ingest.convert`) keeps dated backups outside the app
    folder, in `%LOCALAPPDATA%\sim-coach-backups`;
  - **the corner-name tool** (`python -m analysis.gazetteer add`) asks OpenStreetMap for a new
    track's corner names, once per track;
  - **a picture under the line** (Lines tab or the picture page) is fetched when you press its download button, once
    per track and kind, from one of four services: `https://tiles.maps.eox.at` (satellite, the whole world),
    `https://geo4.service24.rlp.de` (aerial, the Nürburgring: one picture and up to some 270 sharp pieces, about 33 MB),
    `https://servizigis.regione.emilia-romagna.it` (aerial, Imola) and
    `https://imagery.nationalmap.gov` (aerial, Laguna Seca and Sebring). The request names the area round the
    track and no drive, lap or driver; a redirect to another host is refused. The picture is kept in the app's folder
    and used offline afterwards; no page asks for it by itself.
- **The app answers only your own computer.** Its web server listens on `127.0.0.1` only, answers
  only requests addressed to `127.0.0.1` or `localhost`, and accepts an action (delete, import, end a
  session) only from its own page — another website open in your browser cannot trigger one.
- **The second screen is read-only and paired.** It listens on your home network so a tablet can
  reach it, refuses any address outside private networks, needs the pairing token shown as a QR code
  on the app's page. It shows the live numbers and, for finished drives, the report and the tips; none of
  its addresses can change a drive. It uses https once a certificate has been made for it; until then it is plain
  http on your home network.
- **Imported zips are checked before anything is written:** no paths outside the drive's folder, no
  links, and no more than 4 GB unpacked or 20,000 files. A driver's name in a zip is treated as text, on every page.
- **A duel file is treated as a stranger's.** It is read with limits on its size, its entries and its text before anything is
  kept, nothing in it is unpacked by its name, and it never joins your drives. Its numbers are the sender's word: a
  checksum shows that the file arrived whole, not who made it.
- **The spoken cues** are off until you switch them on. One hidden helper program of Windows (`powershell.exe` with
  `System.Speech`) reads the sentences aloud; it makes no request of any kind and ends with the app.
- **A restore checks the whole backup first:** every file's size and checksum, and that no path leaves the
  app's folders. It refuses to write over drives that are already there. The phone's pairing token and the
  certificate are never in a backup.
- **Installs use exact versions with checksums.** `start.bat` installs `requirements.lock` with
  pip's `--require-hashes`, so a package file that is not the one the app was tested with is refused.
- **The problem report** is a text file you read first. It is written only when you press **Save report**, goes
  nowhere by itself, and leaves out folder paths, your Windows user name, the pairing token and the certificate.
- **The SimHub plugin** only sends telemetry to `127.0.0.1` on your own PC.
