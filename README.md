# Pineapple Link

Your own mini cloud gaming: games run on one Mac, you play from another.
The page does the streaming, pairing, controls and game library. Video and controls
go straight between the two computers, encrypted.

| Part | Runs on | Job |
|---|---|---|
| `index.html` | Both, in Chrome | Video, sound, controls, library |
| `pineapple_helper.py` | Host Mac | Presses keys, moves the mouse, opens games |
| `pineapple_wake.py` | Host Mac, optional | Wakes it on a timer to look for a wake request |

## Set up the host Mac

1. Download this repo (Code > Download ZIP) and unzip it.
2. In Terminal, go to the folder and run `python3 pineapple_helper.py`. It opens the page in Chrome.
3. Allow these in System Preferences > Security & Privacy > Privacy. They may need an admin.
   - **Accessibility**: Terminal. Restart the helper afterwards.
   - **Screen Recording**: Google Chrome. Restart Chrome afterwards.
4. Press **Share screen and go online** and pick the **entire screen**.
5. Tick **Let the paired computer control this one**.
6. Press **Copy pairing link** and send it to yourself.

## Play

Open the pairing link once in Chrome on the other computer. After that, open the page and press
**Connect**, or pick a game. Turn on **Mouse look** for first-person games.

**Stop control from the host:** untick the box, or hold the real mouse in the top-left corner for 2 seconds.

## Add games

Minecraft, Roblox and installed Steam games are found automatically. Add others to `games.json`,
then restart the helper:

```json
[{"name": "My game", "open": "/Applications/My Game.app"},
 {"name": "My web game", "open": "https://example.com/game"}]
```

## Sound

macOS 12 does not let Chrome capture system sound. Install the free BlackHole audio driver (admin),
set the Mac's sound output to it, then press **Find sound devices** on the host page.

## Wake from sleep (optional)

An admin runs this on the host, using the wake key from the host page:

    sudo /usr/bin/python3 pineapple_wake.py install WAKE_KEY --every 30 --start 15 --end 21

The Mac then wakes every 30 minutes from 3 PM to 9 PM to check, and sleeps again if nobody asked.
Remove it with `sudo /usr/bin/python3 pineapple_wake.py uninstall`.

## Outside services

- PeerJS's public server introduces the computers. It only sees encrypted messages.
- Google and Cloudflare STUN servers tell each computer its public address.
- ntfy.sh carries the signed wake request.

No video passes through any of them. If your network blocks direct connections, add a TURN relay
under Connection settings.
