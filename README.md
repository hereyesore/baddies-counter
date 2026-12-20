# Slay Tracker

**by eyesore**


A live slay counter for Roblox 5v5s (or 2v2, 3v3…). It reads the in-game leaderboard, adds up each team's slays for the current match, and shows who's winning in a small scoreboard over the game.

![Slay Tracker scoreboard](https://raw.githubusercontent.com/hereyesore/baddies-counter/main/screenshot.png)

> Not affiliated with Roblox. Slay Tracker only reads your screen and never interacts with the game. See [SECURITY.md](SECURITY.md).

## Features

- **Live team score**: team totals, each player's slays this match, and who's up by how many.
- **Click players into teams** straight from the leaderboard, or type names (caps don't matter, short names work).
- **Works with the leaderboard closed**: open it for a second and the scoreboard catches up.
- **Scrolled lists**: players further down are remembered, and they catch up when you scroll to them.
- **Hard-to-read names** like `lIlIlI`: pick their row once and it follows them by their slay number.
- **Fullscreen friendly**: stays on top (or not, your choice), click-through lock, and hotkeys.
- **Light on performance**: low priority, one CPU core, only reads when the leaderboard changes.

## Install (Windows)

1. Download the latest zip from **Releases** and choose **Extract All**.
2. Double-click **Install Slay Tracker**. It installs what's needed (or skips what you already have) and adds a Desktop shortcut.
   - If you see "Windows protected your PC": click **More info**, then **Run anyway**.

## Use

1. **Select leaderboard area**: drag a box around the names and slays.
2. **Pick players**: open the leaderboard in Roblox and click each person into Team 1 or Team 2.
3. **START**: the scoreboard appears. Close the leaderboard whenever you want.
4. New match: **↺** then **Yes** (or press Ctrl+Shift+R twice).

| Hotkey | Does |
|---|---|
| Ctrl+Shift+H | hide / show |
| Ctrl+Shift+T | stay on top on/off |
| Ctrl+Shift+L | lock (clicks go through to the game) |
| Ctrl+Shift+↑ / ↓ | bigger / smaller |
| Ctrl+Shift+P | player list on/off |
| Ctrl+Shift+R (×2) | reset for a new match |

## How it works

The leaderboard shows *lifetime* slays. When you press START, Slay Tracker writes down everyone's number, then counts how much each one goes up. It reads the leaderboard with [Tesseract OCR](https://github.com/tesseract-ocr/tesseract), all on your PC.

## Safety

[![VirusTotal: 0/62](https://img.shields.io/badge/VirusTotal-0%2F62%20clean-brightgreen)](https://www.virustotal.com/gui/file/ac76418829a6eca89eb53a242f65c09e0fa2e2ddf70c27f245f005b6fee58665)

The v1.0 release zip was scanned on VirusTotal: **0 of 62 antivirus engines flagged it** ([see the report](https://www.virustotal.com/gui/file/ac76418829a6eca89eb53a242f65c09e0fa2e2ddf70c27f245f005b6fee58665)).

Everything is open source and readable. No internet, no keylogging, and nothing touches Roblox. Full details, and how to check it yourself, are in **[SECURITY.md](SECURITY.md)**.

## License

MIT. See [LICENSE](LICENSE).

Slay Tracker is **by eyesore**. If you share or remix it, please keep the credit.
