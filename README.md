# Rekkfy

A damage meter and effect tracker overlay for **Seven Deadly Sins: Origin** on Windows.

Rekkfy is passive: it reads the game's network traffic and never touches the game's
process, memory or files. It sends nothing anywhere: no uploads, no update checks.

## Start

1. Install [Python 3](https://www.python.org/downloads/) with the default options.
2. Install [Npcap](https://npcap.com/#download) with the default options. (If you tick
   "Restrict access to Administrators only", Rekkfy has to run as administrator.)
3. Unzip the `Rekkfy` folder anywhere you can write to and run **Rekkfy.bat**.
4. Play in **windowed** or **borderless** mode.

To update, unzip the new version over the old one: your settings and history stay.

## The overlay

- **Damage:** one plate per player, ranked, with their total and share. Click a player for
  the damage of each of their heroes.
- **Effects:** the buffs and debuffs on you, your party and the enemies you fight. Each tile
  has the time left, who put it on, and its **stacks** in the slanted block on the right.
  When an effect has lost stacks, `max` is the most it had. The three buttons show or hide
  each group; scroll with the mouse wheel.
  Drag the "Effects" bar to put it anywhere: it is then on its own, and its pin button
  attaches it under the players again. Its × (or the ⚡ in the header) hides it; ⚡ shows it.
  In the settings, "Effect names" hides the names (the icon, time and stacks stay), and
  "Effect icon size" makes the icons 50-400% of their size: drag it, or use the wheel for 1% steps.
- **Enemy HP:** a bar on top for each enemy you fight, with its name, HP left and %. Bosses
  come first; choose how many bars (or none) in the settings.
- **Choose effects:** the button beside "Effects" lists every effect in the game, with the
  ones seen since you started Rekkfy on top. Type to search, click to choose. With "Only
  chosen" on, just those are shown; with none chosen, all are. The history file always
  keeps all of them.
- **Akumu's ultimate and stun:** against the guild boss, a bar under the header counts down to
  the ultimate and flashes in the last 5 seconds. When every crystal is broken in time it
  counts down the boss's stun instead. If the ultimate is due but Gowther's Shutdown holds it
  back, it says so. Turn it off in the settings.
- **Header:** reset, effects on/off, history, settings, lock, close. Drag it to move Rekkfy.
- **Ctrl+Shift+M** locks and unlocks. Locked, clicks go through to the game.

## History

Every finished fight is saved as a JSON file in `history/` (the newest 300 are kept): when a
new fight starts, on a reset, after the idle time in the settings, and when you close Rekkfy.
Open them again with the clock button.

| Key | Contents |
|---|---|
| `name`, `started`, `duration`, `damage` | the fight; times in seconds |
| `boss`, `boss_killed` | if there was a boss, and if it died |
| `players` | name, damage, share (%) and `heroes` with theirs |
| `enemies` | name, damage taken from the party, defeated or not |
| `effects` | one per effect and target: `by`, `applied` (times), `max_stacks`, and `times`: each time it was on, `start` and `end` in seconds into the fight, with its `stacks` changes as `[second, stacks]` |

## If nothing shows up

- "Waiting for game traffic": pick the adapter you play on in the settings; VPNs can get in
  the way.
- Rekkfy closed with an error: the details are in `user/crash.log`.

## Source code

Rekkfy is open source under the [MIT License](LICENSE). It is plain Python with no packages to
install and nothing to build: edit the files in `app/` and start `Rekkfy.bat`. `py make_zip.py`
packs a release into `dist/`. The license covers the code; the icons and names in `app/icons`
and `app/data` come from the game and belong to its owners.

*Rekkfy is a fan-made tool, not affiliated with or endorsed by Netmarble. Seven Deadly Sins:
Origin and its assets belong to their respective owners. Use it at your own risk.*
