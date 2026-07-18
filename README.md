# GroupMe DOOM

Play real DOOM over GroupMe: it screenshots your actual running DOOM window,
uploads that screenshot as a real image, posts it to the group, and turns
direction commands into keypresses sent to the game — same account-polling
approach as the Snake bot, no bot/webhook needed.

**Windows only** (uses `pydirectinput`, which sends real Windows keyboard
input).

## 0. Get DOOM legally

You need:

1. **A WAD file.** Options, cheapest first:
   - [Freedoom](https://freedoom.github.io/) — completely free, open-source,
     no licensing concerns at all. Easiest choice.
   - `doom1.wad` — the original shareware episode, which id Software has
     always distributed for free.
   - Your own purchased copy of DOOM (e.g. via Steam/GOG) if you want the
     real thing.
2. **A source port** to actually run it — [Chocolate Doom](https://www.chocolate-doom.org/)
   is simple and lightweight, or [GZDoom](https://zdoom.org/downloads) if
   you want a more modern engine. Install one, point it at your WAD, and
   confirm you can launch and play the game normally first.

Get DOOM running and playable on its own before wiring up GroupMe — that
isolates any GroupMe-specific problems from game/emulator setup problems.

## 1. Install Python dependencies

```powershell
pip install -r requirements.txt
```

## 2. Reuse your GroupMe credentials

Same as the Snake bot — if you already have these set from that, you're
done with this step:

```powershell
$env:GROUPME_ACCESS_TOKEN = "your-access-token"
$env:GROUPME_GROUP_ID = "your-group-id"
```

(Get your token at https://dev.groupme.com, and find your group ID with
`python groupme_doom_controller.py --list-groups`.)

Optionally target a Topic instead of the main chat:
```powershell
$env:GROUPME_TOPIC_ID = "your-topic-id"
```

## 3. Find your DOOM window's exact title

Launch DOOM through your source port and leave it running. Then:

```powershell
python groupme_doom_controller.py --list-windows
```

This prints every visible window title on your desktop. Find the one for
your source port (e.g. `"Chocolate Doom"`, `"GZDoom"`) and set it:

```powershell
$env:DOOM_WINDOW_TITLE = "Chocolate Doom"
```

(Partial matches work — it just needs to be a substring of the real title.)

## 4. Calibrate the capture (no GroupMe needed)

With DOOM running and visible on screen:

```powershell
python groupme_doom_controller.py --test-capture
```

This saves one real screenshot to `doom_test_capture.png` next to the
script — no messages sent. Open that file and confirm it's actually a
clean shot of the DOOM window (not your desktop, another window, or a
black rectangle) before you start posting to the group. If it's wrong,
recheck `DOOM_WINDOW_TITLE` against `--list-windows`.

Adjust upload size/quality if needed (smaller = faster posting, less
detail):

```powershell
$env:DOOM_IMAGE_MAX_WIDTH = "640"
$env:DOOM_IMAGE_QUALITY = "85"
```

## 5. Run it

```powershell
python groupme_doom_controller.py
```

Make sure the DOOM window is visible on screen (not minimized) — the
script needs to screenshot it and send it keyboard focus.

## 6. Play

In the group chat:

- `doom` or `start` — posts the first frame
- `look` / `frame` / `peek` — posts a fresh frame without moving
- `forward` / `w` — move forward
- `back` / `s` — move backward
- `left` / `a` — strafe left
- `right` / `d` — strafe right
- `turnleft` / `tl` / `q` — turn left
- `turnright` / `tr` / `e` — turn right
- `shoot` / `fire` / `f` — fire your weapon
- `use` / `open` / `space` — use/open (doors, switches)

Every command sends the matching keypress to the DOOM window, waits a
moment for the frame to update, then uploads and posts a new screenshot.

## Notes / troubleshooting

- **Focus stealing:** Windows sometimes blocks background apps from
  stealing keyboard focus. If keypresses don't seem to register, try
  clicking the DOOM window once yourself right after starting the script,
  or run the controller as the same user/session as DOOM (not as admin
  while DOOM runs as non-admin, or vice versa — mismatched privilege
  levels also block synthetic input).
- **Image upload failures:** if you see `[warning] image upload failed`,
  double check `GROUPME_ACCESS_TOKEN` is set correctly — the image service
  uses the same token as the messages API, but as an `X-Access-Token`
  header rather than a query parameter, so an expired/invalid token fails
  there too.
- **`DOOM_DEBUG=1`** — set this env var for verbose per-poll logging, same
  as the Snake bot's `SNAKE_DEBUG`.
- **Real-time drift:** the game keeps running between your commands (DOOM
  doesn't pause for GroupMe), so expect the frame to have moved on a bit
  by the time you see it and react — that's inherent to polling a live
  game over chat messages, not a bug.
- **DPI scaling:** if Windows display scaling is not 100%, captured
  coordinates can be slightly off. Setting your source port to run in
  windowed mode (not fullscreen) tends to be more reliable for this setup.
- Game state is minimal — `doom_state.json` next to the script just tracks
  which GroupMe message was last processed, so restarting the script
  doesn't replay old commands.
