# 02. Installing

This chapter takes you from a zip file to a Sim Coach window that is ready to record. It covers the
one thing you install first (Python), where to put the app's folder, the one setting inside
Automobilista 2, and every message the launcher can stop with. The first start takes a few minutes and
asks you nothing while it works.

## What you need

- A 64-bit Windows PC. Sim Coach is tested on Windows 11.
- **Python 3.12**, the 64-bit build, from python.org. It is the language the app is written in; you
  never use it yourself, but the app will not start without it.
- The **Sim Coach** app itself: a zip file. Unzipped, the app's folder holds `start.bat`,
  `simcoach.bat`, `core\`, `requirements.lock` and the rest of the app.
- An internet connection for the first start. That is when the app's supporting packages are
  downloaded. While the app runs it sends nothing to the internet.
- **Automobilista 2** (AMS2), if you want to record it directly.
- Optionally **SimHub**, for games other than AMS2, for a second copy of an AMS2 drive, and for the
  in-game overlay. Chapter 03 covers SimHub and its plugins, chapter 12 the overlay.

You do not need an account, and there is nothing to sign in to.

## Put the app's folder somewhere you can write to

Unzip the file into a **folder of its own** — for example `D:\sim-coach`. If the zip holds one folder,
that folder is the app's folder; move it where you want it.

Where that folder sits does not matter to the app. `start.bat` and `simcoach.bat` both begin by
changing into their own folder, so the app works from any drive and any folder name, and a name with a space in it is fine.

Two places to avoid:

- **`C:\Program Files` and the other folders Windows protects.** On the first start the app creates
  its own Python environment in a subfolder called `.venv`, and Windows does not let an ordinary
  account write there. `start.bat` then stops with `Could not create the .venv folder. Is the project
  folder writable?`. Your Documents folder or another drive is fine.
- **A folder you might tidy away later.** Everything the app records lives inside its own folder, so
  the folder is also where your drives are.

The app writes only inside its own folder: `.venv\` (the Python environment), `sessions\` (one
folder per drive), `.cache\` (the store — the app's own folder of stored
answers) and `exports\` when you export a drive. While an import is being checked it also uses a temporary folder under
`.scratch\`. Outside its own folder it uses only the system's temporary folder (`%TEMP%`), for
short-lived working files, and — only if you use the drive-conversion tool (chapter 14) — a folder of
dated backups, `%LOCALAPPDATA%\sim-coach-backups`. Nothing in the app asks for administrator rights.

## Install Python 3.12

1. Open <https://www.python.org/downloads/windows/>, the address `start.bat` itself prints.
2. Download the **64-bit** installer for **Python 3.12**.
3. Run it. On the first screen, tick **Add python.exe to PATH**, then continue with the default
   options.

Do not install Python from the Microsoft Store. What the Store offers under the name "python" is a
placeholder that opens the Store instead of running Python, and Sim Coach skips it on purpose: the
search for Python ignores every result whose path contains `WindowsApps`. If you
have already typed `python` in a console window and a Store page opened, that was the placeholder.

The exact version matters. The app wants Python **3.12**, not 3.13 or 3.11, and it wants the 64-bit
build. It tests both by running one short command, and it tries each
candidate in turn: the `py` launcher with `-3.12`, then `py -3`, then `python` and `python3` on your
PATH, then the three usual install folders `%LOCALAPPDATA%\Programs\Python\Python312`,
`%ProgramFiles%\Python312` and `C:\Python312`.

So a default python.org install is found even if you forgot to tick the PATH box — but ticking it is
what the install message asks for, and it saves you from depending on where the installer put things.

If you have a **32-bit** copy of Python, it cannot be used. The app needs the 64-bit build, and the
launcher's test rejects a 32-bit interpreter before it tries to install anything. If
the only Python on the PC is 32-bit, the launcher behaves as if no Python were installed at all and
stops with the message quoted in "When `start.bat` stops" below; the fix is to install the 64-bit
build from python.org. One of the packages the app installs has no 32-bit Windows version at all,
which `start.bat` states in its own words: `numpy has no 32-bit Windows wheel`.

Having more than one Python on the PC is fine. The launcher uses one that passes its test and
ignores the others.

## The one setting in Automobilista 2

The app records AMS2 by reading the block of numbers the game publishes in the PC's memory, called
**shared memory**. The app's native source reads that block and nothing else. The game only publishes
the block while one of its options is set.

In AMS2's options, set **Shared Memory** to **Project CARS 2**. The app names the same setting when it
cannot find the block: Sim Coach's own hint reads "set Options -> System -> Shared Memory to 'Project
CARS 2'". While the block cannot be found, the live line on the app's page says in plain words that
the game is not running, or that AMS2's shared memory is switched off, and names the same setting.


Set it before your first drive. Chapter 03 covers what to do if you use SimHub instead.

## The first start

Double-click **`start.bat`**. The other launcher, **`simcoach.bat`**, does the same thing — it calls
`start.bat` and passes on anything you give it — and it is the name to type when you start the app
from a command prompt (chapter 04). Either is fine for a double-click.

A console window opens. Its title is **Sim Coach**. This window *is* the running
app: one running copy of Sim Coach is called a **window**, and the console window is where its
messages appear. Leave it open while you drive; chapter 04 covers starting and stopping in full.

What the console does, in order:

1. It looks for Python 3.12, as described above.
2. If there is no `.venv` folder yet, it says
   `[Sim Coach] First run: creating the Python environment. This takes a few minutes.`
   and creates one.
3. It quietly installs the app's supporting packages from `requirements.lock`. There is nothing to
   accept or choose. A later section explains what that file is.
4. It starts the app, which prints:

   ```
   [Sim Coach] 0.4.10 · contract 1.9
   [Sim Coach] source: AMS2 shared memory
   [Sim Coach] open http://127.0.0.1:8765/  (Ctrl+C to stop)
   ```

   The words after `source:` depend on the source chosen; chapter 03 explains the other one. Between
   the `source:` line and the `open` line the console also prints the address of the second screen,
   the read-only page for a tablet (chapter 11), and after the `open` line a `store:` line about the
   app's stored answers (chapter 04).
5. It opens your browser on `http://127.0.0.1:8765/`. If your browser does
   not open, type that address into it yourself.

`127.0.0.1` means "this PC". The address only ever answers your own computer.
If port 8765 is already taken by another copy of Sim Coach, the app takes the next free port and the
console prints the address it actually uses — read it there.

## What a good first start looks like

AMS2 can be closed; the page still opens. With AMS2 closed you should see:

- The heading **Sim Coach v0.4.10**.
- A grey dot and the word **checking…**, which within a second or two turns into the sentence
  **the game is not running**. While AMS2's shared memory is not there at all, the line says so and
  names the setting to check (`the game is not running, or AMS2's shared memory is switched off:
  $pcars2$ is not published … Start AMS2 and set Options -> System -> Shared Memory to 'Project
  CARS 2'.`). Both are normal while the game is closed. Once AMS2 runs with the setting above and
  frames arrive, the dot turns green.
- Until you have recorded a drive in this run, the line **No drive yet in this run. Start AMS2 and
  drive — recording begins on its own. Older sessions are in History.**
- At the foot of the page, **contract 1.9 · lap files v1**.

That is a complete installation. There is nothing else to configure: start AMS2, drive, and the first
drive appears on this page and in `sessions\`.

![The console window after a normal start.](../images/01-console-first-start.png)

*The console window after a normal start.*

![The page right after a start, with AMS2 closed and no drive recorded yet.](../images/02-first-page-empty.png)

*The page right after a start, with AMS2 closed and no drive recorded yet.*

## What is in the folder afterwards

| What you see | What it is |
| --- | --- |
| `start.bat`, `simcoach.bat` | the two launchers; double-click either |
| `requirements.lock` | the list of packages and their checksums; needed on every start |
| `.venv\` | the Python environment the first start built. Do not edit it; it can be rebuilt |
| `sessions\` | one folder per drive. This is your data |
| `.cache\` | the store: stored answers, rebuilt when needed (except the second screen's pairing token and certificate). Chapter 15 |
| `exports\` | the zips written by Export. Chapter 15 |
| `core\`, `ingest\`, `laps\`, `analysis\`, `simhub\`, `docs\` | the app's own files |

Do not delete `.venv\`, `requirements.lock`, `core\` or the other program folders to save space: the
next start would either rebuild them (several minutes) or stop. `sessions\` and `.cache\` are the two
you may move or delete, and chapter 15 says which is which.

### What `requirements.lock` is

It is a plain text file with one entry per package: the exact version to install and the SHA-256
checksums of the files to install, as published by the Python package index. `start.bat` gives it to pip with `--require-hashes`,
which means pip downloads those exact files and refuses any file whose checksum does not match. In
this version the file pins thirty-five packages, among them `fastapi`, `uvicorn`, `pandas` and
`numpy`.

You never edit it. `requirements.txt` is the human-readable list it was generated from; it is not what
the app installs.

## When `start.bat` stops

Every stop prints a short block and waits for a key press, so the window does not vanish before you
have read it. Here are all of them, in the launcher's own words, with what to do.

### 1. Python could not be found

```
  Sim Coach needs a 64-bit Python 3.12 and could not find one.

  If a Microsoft Store window opened, that was the "python" placeholder,
  which is not Python. Install 3.12 from
    https://www.python.org/downloads/windows/
  choose the 64-bit installer, tick "Add python.exe to PATH", then run start.bat again.
```

What to do: install Python 3.12, 64-bit, from that address, tick the PATH box and
run `start.bat` again.

This is also the block you get when Python **is** installed but is the wrong version or 32-bit: the
launcher never says "Python 3.13 found, but I want 3.12", it simply treats every candidate that fails
its test as absent.

### 2. The `.venv` folder could not be created

```
[Sim Coach] Could not create the .venv folder. Is the project folder writable?
```

What to do: the folder is in a place Windows protects, or the disk is full. Move the
whole app folder to your Documents or another drive and run `start.bat` from there. Nothing is lost by
moving it: your drives move with the folder.

### 3. `requirements.lock` is missing

```
[Sim Coach] requirements.lock is missing from this folder, so nothing was installed.
             It lists the exact package versions and their checksums; get it with the app.
```

What to do: restore the file from the zip you downloaded, next to `start.bat`. Do
not create one by hand.

### 4. Installing the packages failed

```
[Sim Coach] Installing the requirements failed.
             Check the internet connection and run start.bat again.
             If pip said THESE PACKAGES DO NOT MATCH THE HASHES, a downloaded file was not the
             one the app was tested with, and pip refused it: nothing was installed.
             If you installed Python yourself, make sure it is the 64-bit build:
             numpy has no 32-bit Windows wheel.
```

What to do, in order:

- Check that the PC is online, then run `start.bat` again. This block is usually a download that did
  not finish.
- If the block names a hash mismatch, a downloaded file did not match the checksum in
  `requirements.lock` and pip threw it away. Run `start.bat` again; if it happens twice, delete the
  `.venv` folder and run `start.bat` again so that the environment is built from scratch.
- If you installed Python yourself, check that it is the 64-bit build. A 32-bit Python can never
  install `numpy`.

### 5. The app itself stopped with an error

```
[Sim Coach] The app stopped with an error. Copy the text above when reporting it.
```

The lines above it are the reason. Copy them, and see chapter 17, which lists the
errors the app can print and what each one means.

### The `.venv` folder is rebuilt without asking

If a `.venv` folder exists but cannot be used — the wrong Python version, a 32-bit build, or Python
has been moved — the launcher says so and rebuilds it:

```
[Sim Coach] The .venv folder cannot be used - wrong Python version, a 32-bit build,
             or Python has been moved. Rebuilding it.
```

This is normal after you install a new Python. It takes the same few minutes as a
first start. Your drives are not touched: they are in `sessions\`, not in `.venv\`.

## Checking which version you have

Three places say it:

- the version line in the console: `[Sim Coach] 0.4.10 · contract 1.9`;
- the heading of every page: **Sim Coach v0.4.10**;
- the foot of every page: **contract 1.9 · lap files v1**.

This manual describes version 0.4.10. If the heading shows another number, you have another version of
the app, and some sentences here may not match what you see.

## Removing Sim Coach

Close the app (chapter 04 says how), then delete the app's folder. That is the whole uninstall: its
Python environment, its store and every drive it recorded are inside that folder, so the folder's size
is what you free. If you have used the drive-conversion tool (chapter 14), also delete its backups in
`%LOCALAPPDATA%\sim-coach-backups`. Apart from that folder and short-lived files in the system's
temporary folder (`%TEMP%`), the app writes nothing outside its own folder.

**Deleting the folder deletes your drives.** If you want to keep them, use Export on the History page
first — chapter 13 — or copy `sessions\` somewhere else.

Python stays installed after this, and other programs may use it. Removing it is a separate job, done
from Windows' own list of installed programs.
