<p align="center"><b>Select a passage, paste a link or open a PDF. Read along or look away.</b></p>

murmur reads aloud and highlights each phrase in a small window that stays above your work. Skim long articles, save them for later and pick up where you stopped, even on another computer. The voice runs on your CPU, so what you listen to stays on your machine, and once the voice is downloaded it works offline.

https://github.com/user-attachments/assets/3c21f215-0d6a-42ae-af59-f6235df87a56

[Install murmur](#install) on Linux, macOS or Windows, then pick something to read.

- **Selected text.** Highlight a passage and press <kbd>Meta</kbd>+<kbd>Y</kbd>. Press it again to stop, or select something else to switch. On Windows, use <kbd>Win</kbd> for <kbd>Meta</kbd>. On Mac, use the shortcut you assigned in Services.
- **An article, PDF or file.** Launch murmur and click **Open**, or press <kbd>Ctrl</kbd>+<kbd>O</kbd>. Paste a link or choose a file. Web pages, PDFs, Markdown and plain text all work. murmur reads the article itself and skips menus, cookie banners and code blocks. If a page needs a login or JavaScript, select the text in your browser instead.
- **An agent reply.** [Connect Claude Code, Codex or another tool](#listen-to-an-agent-reply) to listen while you review the changes.

## Follow along

Lost your place? Double-click a word to start there, click the waveform to jump in time, or use the arrows to go back or forward a sentence. Press <kbd>Meta</kbd>+<kbd>Alt</kbd>+<kbd>Y</kbd> to pause or resume. After 30 seconds away, you'll hear the current sentence again.

Short on time? **Skim** reads the first sentence of each paragraph and every fourth sentence after that. Skipped text stays visible, dimmed. Double-click anywhere in it to continue in full.

To pick up where you stopped, click **Resume**. The clock arrow takes you back to an interrupted reading.

## Save for later

Choose **Open → Save for later** to add a link or file without starting playback. Give it a title, jot down a note, then click **Save**. Already listening? Right-click the reader and choose **Library → Save current reading**.

- **Saved** keeps a local copy of the text, source, notes and your place. Click a title to continue offline. Choose **Edit** to rename it, change notes or remove it. To keep them the same on every computer, turn on **Cloud sync** (see below).
- **Saved → Finished** groups readings by completion date. A gold check marks a full finish. Skims have an outlined seal until you finish in full. Replays add listening time and keep the original finish date. The weekly count starts on Monday.
- **Recent** shows your last ten readings. They disappear when murmur quits unless you turn on **Keep history after quitting**. Clearing history asks you to confirm and leaves saved readings intact.

<details>
<summary>Sync saved readings between computers</summary>

murmur can keep saved readings, notes and your place the same on every computer through an S3 bucket you own. Amazon S3, Cloudflare R2, Backblaze B2 and MinIO all work. Recent history stays on each computer.

1. Install murmur with the sync extra: `uv tool install --force 'murmur[sync] @ git+https://github.com/backstabslash/murmur'`.
2. Create a bucket. Turn on versioning to recover a removed reading, and give murmur a key that can list the bucket and get, put and delete objects in it.
3. Add the key as an AWS profile in `~/.aws/credentials`, with its region in `~/.aws/config`.
4. In **Settings → Library**, click **Cloud sync**, enter the bucket and profile, then click **Save and sync**. R2, B2 and MinIO also need their endpoint URL.

murmur syncs when it starts, when you open settings, after you save, finish or remove a reading, and when you pause or stop. Playing a saved reading checks for a newer place first. The Library shows when it last synced, and **Cloud sync** shows what went wrong if it couldn't. Changes from different computers are combined, so a title changed on one and a place moved on the other both stay. If both changed the same thing, the later change wins. Texts are stored gzipped, so a few hundred articles take a few megabytes. Requests usually cost well under a cent a month.

</details>

## Make it yours

Right-click the reader to open settings.

- **Reader** previews fonts, including OpenDyslexic, and lets you highlight a word, phrase or line.
- **Display** adjusts spacing, colors, focus and window size. Long articles and PDFs widen the reader automatically. Choose **Long articles → Use window settings** to keep your usual size, or **Visible lines → Audio only** to hide the text.
- **Voices** lets you hear each narrator and adjust the pace, pauses and volume as you listen.

<details>
<summary>Shortcuts and reading options</summary>

On Mac, open a document with <kbd>Command</kbd>+<kbd>O</kbd>. Web pages load without your browser cookies. Web pages and text files can be up to 2 MiB.

PDFs, from a link or this device, can be up to 64 MiB with about two million characters of text. murmur drops running headers and page numbers and joins sentences split across pages. Scanned pages need OCR first. Unusual layouts, such as text boxes between columns, may read out of order.

The library is stored unencrypted in `~/.local/share/murmur/library.sqlite3` by default. Saved links include the full address, including any query parameters. By default, murmur quits after 10 idle minutes.

You can assign keys for **Previous sentence**, **Next sentence**, **Previous reading** and **Toggle skim**. On KDE, run `murmur setup` again after upgrading. It registers the new actions and keeps the reader in its corner when a long article widens it.

If the highlight feels out of sync, shift it up to 150 ms earlier or later in **Display**.

</details>

## Install

You'll need [uv](https://docs.astral.sh/uv/). murmur runs on Linux, on macOS 14 or later with Apple Silicon, and on Windows 10 or 11.

<details open>
<summary>Linux</summary>

Install PortAudio for sound, `wl-clipboard` and `xclip` for reading the selection, and `xcb-util-cursor`, which Qt needs on X11 and GNOME.

```sh
sudo dnf install portaudio wl-clipboard xclip xcb-util-cursor             # Fedora
sudo apt install libportaudio2 wl-clipboard xclip libxcb-cursor0          # Debian, Ubuntu
sudo pacman -S portaudio wl-clipboard xclip xcb-util-cursor               # Arch

uv tool install git+https://github.com/backstabslash/murmur
murmur setup
```

Setup adds murmur to your app launcher. On KDE Plasma 6 and GNOME it also binds the shortcuts and keeps the reader above your work without taking focus. On other desktops it prints the commands to bind yourself. For sway, add these lines to your config.

```
bindsym $mod+y exec murmur selection
bindsym $mod+Shift+y exec murmur last
bindsym $mod+Alt+y exec murmur pause
for_window [title="^murmur$"] floating enable, sticky enable
no_focus [title="^murmur$"]
```

On Hyprland, bind the same three commands and add a window rule that floats and pins the window titled `murmur`.

</details>

<details>
<summary>macOS</summary>

```sh
brew install uv
uv tool install git+https://github.com/backstabslash/murmur
murmur setup
```

Setup adds murmur to Applications, and **Read with murmur** and **Read the last agent reply** to the Services menu. Give those two keys under **System Settings → Keyboard → Keyboard Shortcuts → Services**. Apps that don't support macOS Services, including many Electron apps, won't pass their selection.

</details>

<details>
<summary>Windows</summary>

Run these in PowerShell.

```powershell
winget install astral-sh.uv
winget install Git.Git
uv tool install git+https://github.com/backstabslash/murmur
murmur setup
```

Setup adds murmur to the Start menu and starts a small shortcut listener each time you sign in. To read a selection, murmur copies it, then restores your clipboard. In a terminal, where that copy would interrupt the running program, it reads what you last copied instead. Run `murmur quit` before you upgrade, since Windows can't replace files the reader has open.

</details>

If your shell can't find `murmur`, run `uv tool update-shell` and open a new terminal. To update, run `uv tool upgrade murmur`.

The first reading downloads the [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) voice model, about 310 MB. While loaded, murmur uses about 700 MB of memory.

## Listen to an agent reply

Press <kbd>Meta</kbd>+<kbd>Shift</kbd>+<kbd>Y</kbd> to hear the latest reply. murmur skips fenced code blocks and tables. Press either shortcut to stop.

Claude Code and Codex have built-in hooks. Other tools can connect if they can run a command and pass it the final reply.

The optional hooks below save the latest reply as plain text in `~/.cache/murmur/last-reply.md` by default. They never start playback. Each new reply replaces the previous one, even across projects.

<details>
<summary>Claude Code</summary>

Merge this Stop hook into your Claude Code settings.

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          { "type": "command", "command": "~/.local/bin/murmur hook-claude" }
        ]
      }
    ]
  }
}
```

</details>

<details>
<summary>Codex</summary>

Set the top-level `notify` entry in `~/.codex/config.toml`. If you already use a notifier, call both from a wrapper script.

```toml
notify = ["sh", "-c", "~/.local/bin/murmur hook-codex \"$1\"", "sh"]
```

On Windows, use `notify = ["murmur", "hook-codex"]`.

</details>

<details>
<summary>Other tools</summary>

If your tool sends the final reply as plain text or Markdown on standard input, use this hook command. It uses `jq` to wrap the text in the format murmur accepts from Codex.

```sh
~/.local/bin/murmur hook-codex "$(jq -Rs '{"last-assistant-message": .}')"
```

If the tool sends JSON, extract the reply text first. To start playback immediately instead of saving the reply for the shortcut, pipe the text to `murmur say`.

</details>

## Read from the terminal

Opening a saved or recent document continues where you stopped.

```sh
murmur open "meeting notes.txt"
murmur open "https://example.org/article"
murmur say "The first ferry leaves at seven."
murmur say < README.md
murmur pause
murmur back
murmur next
murmur skim
murmur previous
murmur stop
```

## Credits

The bars around the eye trace the sound of the default narrator saying "murmur". [Literata, Bricolage Grotesque and OpenDyslexic](src/murmur/fonts) ship under the SIL Open Font License.
