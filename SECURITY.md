# Is Slay Tracker safe?

Short answer: **it only looks at the part of your screen where the leaderboard is, and it never connects to the internet.** All of the code is in this folder as plain text. Nothing is hidden or compiled, so anyone can read it.

## What it does

| | |
|---|---|
| **Reads your screen** | Only the box you drag around the leaderboard, about once a second. The screenshots stay in memory and are never saved or sent anywhere. |
| **Reads text** | With [Tesseract OCR](https://github.com/tesseract-ocr/tesseract), a free, open-source text reader that runs on your PC. |
| **Hotkeys** | Registers exactly 7 shortcuts (Ctrl+Shift + H, L, T, P, R, Up, Down) through Windows' `RegisterHotKey`. Windows only tells the program when one of those 7 combos is pressed. It does **not** see anything else you type. |
| **Saves files** | Only two, both in its own folder: `slay_tracker_config.json` (your settings) and `slay_tracker_error.log` (only if something crashes). |
| **Starts programs** | Only itself (once, to hide the black console window) and Tesseract (to read text). |

## What it does NOT do

- ❌ No internet: the tracker has no networking code at all.
- ❌ No keylogging: it doesn't use keyboard hooks (`SetWindowsHookEx`, `GetAsyncKeyState`, etc.).
- ❌ It doesn't touch Roblox: it doesn't inject anything, read game memory, click, or type for you. It reads your screen, the same way your eyes do.
- ❌ No accounts, passwords, cookies, or browser data.
- ❌ No hidden code: no `eval`/`exec`, no encoded or compressed code, no downloaded scripts.
- ❌ Nothing runs at startup, and there's no background service. When you close it, it's gone.

## What the installer does

`Install Slay Tracker.bat` just runs `install.ps1` (about 150 lines, readable in Notepad). It:

1. Installs **Python** and **Tesseract** with `winget`, Windows' built-in app installer, which checks every download against a known hash. If you already have them, it skips them.
   If winget doesn't work, it **opens the official download page** for you. The installer never downloads files itself.
2. Installs 3 well-known Python add-ons with `pip`: `mss` (screenshots), `pillow` (images), and `pytesseract` (connects Python to Tesseract).
3. Makes a Desktop shortcut and opens the tracker.

Tesseract's installer asks for admin permission (Windows shows a "Yes/No" prompt). Nothing else needs admin.

## Check it yourself

- **Read the code.** `slay_tracker.py` opens in Notepad. The quickest checks are searching it for `socket`, `requests`, `urllib`, or `http` (you'll find none that connect anywhere) and `SetWindowsHookEx` (none).
- **Scan it** at [virustotal.com](https://www.virustotal.com) by uploading the zip.
  Note: a few antivirus engines may give a generic warning for *any* `.bat` file that runs PowerShell, because that's a common pattern in general. The code is readable, so you can check exactly what it runs (see above).
- **Make sure your copy wasn't changed.** Compare checksums: open PowerShell in the folder and run
  ```
  Get-FileHash slay_tracker.py, install.ps1, "Install Slay Tracker.bat"
  ```
  The hashes should match `SHA256SUMS.txt` and the ones published on the project page. If they don't, the files were changed and you shouldn't run them.

## Found a problem?

Open an issue at https://github.com/hereyesore/baddies-counter/issues or message eyesore.
