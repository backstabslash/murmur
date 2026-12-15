<h1 align="center">murmur</h1>
<p align="center"><b>Select a passage. Press Meta+Y. Read along or look away.</b></p>

murmur reads text aloud on Linux, macOS and Windows. A small window stays above your work and highlights each phrase as you hear it. The narrator runs on your CPU, so your text stays on your machine.

https://github.com/user-attachments/assets/d5e87612-01b1-4195-b901-9e3f61f4894e

Try larger text or OpenDyslexic, add space between words, and dim the lines above and below the one you're reading. With an [optional hook](#listen-to-an-agent-reply), you can listen to your agent's reply while you review the changes.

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

Setup adds murmur to the Start menu and starts a small shortcut listener each time you sign in. Press <kbd>Win</kbd>+<kbd>Y</kbd> to read the selection. murmur copies it, then puts back what you had copied. In a terminal, where that copy would interrupt the running program, it reads what you last copied instead. Run `murmur quit` before you upgrade, since Windows can't replace files the reader has open.

</details>

If your shell can't find `murmur`, run `uv tool update-shell` and open a new terminal. To update, run `uv tool upgrade murmur`.

Select a paragraph in your browser and press <kbd>Meta</kbd>+<kbd>Y</kbd>, or the key you chose on a Mac. Wherever this README says <kbd>Meta</kbd>, Windows uses <kbd>Win</kbd>. The first read downloads the [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) voice model, about 310 MB. After that, the same voice works offline.

## Follow along

Press the shortcut again to stop, or select something else and press it to switch. <kbd>Meta</kbd>+<kbd>Alt</kbd>+<kbd>Y</kbd> pauses and resumes. If you lose your place, double-click a word to start there, click the waveform to seek, or use the controls to repeat a sentence. To step through sentences from the keyboard, give **Previous sentence** and **Next sentence** keys in settings, or bind `murmur back` and `murmur next` yourself.

To pick up where you stopped, press <kbd>Meta</kbd>+<kbd>Y</kbd> again with nothing new selected, or open **murmur** from the app launcher. It remembers your place until you start another reading or the app quits. By default it stays ready for 10 minutes after reading and uses about 700 MB of memory while loaded.

- **Reader** previews the typeface, size and highlighting without playing audio. Follow a word, a phrase or a whole line. At faster speeds, phrases cover more words.
- **Display** adjusts the page color, spacing, focus, window size and motion. Shift the highlight up to 150 ms earlier or later, or choose Audio only to hide the text.
- **Voices** lets you hear each narrator before choosing one. Adjust the pace, pauses and volume as you listen.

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

```sh
murmur say "The first ferry leaves at seven."
murmur say < README.md
murmur pause
murmur back
murmur next
murmur stop
```

## Credits

The bars around the eye trace the sound of the default narrator saying "murmur". [Literata, Bricolage Grotesque and OpenDyslexic](src/murmur/fonts) ship under the SIL Open Font License.
