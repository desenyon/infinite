<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="Developer/Previews/Astra.png">
    <img src="Developer/Previews/Astra.webp" width="100" alt="Infinite's flowing blue infinity mark">
  </picture>
</p>

<h1 align="center">Infinite</h1>

<p align="center">
  <strong>A voice-first Mac assistant that lives in the notch.</strong><br>
  Start a task, tuck its windows away, and keep working.
</p>

<p align="center">
  <a href="#install-on-a-mac">Install</a> ·
  <a href="docs/guide.md">User guide</a> ·
  <a href="Developer/STATUS.md">Benchmarks</a> ·
  <a href="Developer/ARCHITECTURE.md">Architecture</a> ·
  <a href="Developer/CHANGELOG.md">Changelog</a>
</p>

<br>

<p align="center">
  <strong>“Hey Infinite, show me my sessions.”</strong>
</p>
<p align="center">
  <img src="Developer/Previews/Sessions.png" width="408" alt="The notch opens into three sessions, one working, one waiting for review and one finished.">
</p>

One menu bar app runs several independent sessions. Each **Infinite** remembers its own files, browser and conversation. Open the notch to switch tasks, review a change or pull a group of windows back onto your displays.

The wake phrase and dictation run on your Mac. Listening uses **zero model credits**. Infinite handles familiar requests directly and calls your chosen model when a task needs reasoning.

## Try it by voice

Say **“Hey Infinite”** before each request. Pause when you're done. Automatic mode waits longer when a sentence sounds unfinished.

| Say | What happens |
| --- | --- |
| “List files.” | Lists the first page in the working folder. |
| “Which of the listed files is largest?” | Compares that page locally without reading file contents. |
| “In a new Infinite, open Chrome.” | Starts a separate session and asks macOS to launch Chrome. |
| “Compress my windows.” | Opens a picker for apps or individual windows, grouped with this session. |
| “Pull out.” | Restores the selected session's tucked windows. |
| “Stop listening.” | Turns off the wake phrase. |

<p align="center">
  <a href="Developer/Previews/Astra.mp4"><img src="Developer/Previews/Listening.png" width="424" alt="Live on-device transcript with cancel, edit and send controls."></a><br>
  <sub><a href="Developer/Previews/Astra.mp4">Watch the 2.4-second animation</a> · <a href="docs/guide.md#display-and-window-controls">Working across displays</a></sub>
</p>

Tap <kbd>⌥</kbd> <kbd>Space</kbd> to type. Hold to talk and release to send. Click the window stack in the notch for sessions or right-click the menu bar **∞** for Settings. Infinite runs without a Dock icon.

## Install on a Mac

This is a **development build from source**. The tested setup uses Apple Silicon, a macOS 26 or newer SDK, Xcode command line tools and [uv](https://docs.astral.sh/uv/getting-started/installation/). Hands-free speech requires macOS 26 or later and installed English speech assets.

```sh
git clone https://github.com/desenyon/infinite.git
cd infinite
uv python install 3.13
uv sync --locked --managed-python --python 3.13 --extra macos --extra web
/usr/bin/python3 app/scripts/signing.py setup
bash app/build.sh --install
open "$HOME/Applications/Infinite.app"
```

The setup command creates or reuses a local signing identity in your login Keychain. The build bundles its Python runtime. For isolated browser tasks, also run `.venv/bin/python -m playwright install chromium`.

### First launch

1. Right-click **∞ → Settings → Voice**. Grant **Microphone** and enable **Hey Infinite**. Use **Mic check** to test a phrase locally without submitting a task.
2. Grant **Accessibility** for individual window control. **Screen Recording** is optional. macOS may ask separately for Automation access to a specific app.
3. Stay on **Native** for local commands or choose **Accounts → ChatGPT → Connect** to use your subscription. Select ChatGPT as the current provider for open-ended tasks.

<p align="center">
  <a href="Developer/Previews/Settings.png"><img src="Developer/Previews/Settings.png" width="730" alt="Voice settings showing local listening, automatic submission, keyboard controls, permissions and installed build."></a><br>
  <sub>Native previews with sample data · <a href="Developer/Previews/Settings-compact.png">Compact</a> · <a href="Developer/Previews/Accounts.png">Accounts</a> · <a href="Developer/Previews/Models.png">Models</a> · <a href="Developer/Previews/Agent.png">Agent</a></sub>
</p>

**Hands-off navigation** lets supported spoken launches, searches and direct navigation proceed without an in-app prompt. **Parallel voice requests** lets independent tasks start while another is working, up to three automatic concurrent tasks. Both are opt-in. Anyone within microphone range can trigger a request. Voice cannot approve a change, run arbitrary code or move the pointer.

### Updates and permissions

Quit Infinite from the menu bar. From the checkout, run the following commands.

```sh
git pull --ff-only
bash app/build.sh --install
open "$HOME/Applications/Infinite.app"
```

Keep the original signing key. The installer reuses the identity and updates one copy at `~/Applications/Infinite.app`. **Settings → Voice → App location** shows the running build. [Two different builds kept both grants on the test Mac](Developer/STATUS.md#permissions-across-updates). A new identity or revoked permission can require consent again. [Restore access](docs/guide.md#restoring-access).

## How a request runs

1. **Resolve it locally.** Swift handles session controls. A warm Python host resolves supported file, app and browser requests. The session graph gives each observed object a short reference, so a follow-up can use the same file and detect an intervening edit.
2. **Use the selected provider when needed.** Choose a ChatGPT subscription, an OpenRouter account, an API key or a local server such as Ollama. Plan usage stays separate from API billing. [Connections and cost controls](docs/guide.md#accounts-and-usage)
3. **Check the result.** A file copy earns a verified receipt after the contents match. A browser handoff only means macOS accepted the URL. [See a receipt](docs/audit/native-receipt.png)

The cursor is **off by default**. Typed tasks can opt in to a reviewed, single-click fallback after structured controls fail. Speech, MCP and replay cannot approve that click. [Control boundaries and privacy](docs/guide.md#control-boundaries)

## Measured on a Mac

| Test | Observed result |
| --- | --- |
| 150 local requests over 3,000 files | All passed with zero model calls. Median warm-host times ranged from 0.264 to 0.596 ms by operation. |
| Seven ChatGPT tasks and two native tasks | 9 of 9 expected results. 12 model calls, 5,072 input tokens, 152 output tokens. |
| Three physical displays | Three test windows minimized in 0.585 s and returned to the same positions in 2.57 s. |

These are small, repeatable checks. Warm-host times exclude speech and startup. The subscription supplied no per-task dollar price. [Full measurements, limitations and reproduction steps](Developer/STATUS.md)

## Work from the terminal

```sh
.venv/bin/infinite run -p native 'count lines in README.md'
.venv/bin/infinite run -p native --follow 'list files .'
```

In the second session, try `object @1 lines` with a file reference from the list. The same tools are available to the [Mac app](app/Sources/Infinite), [command line](src/infinite) and [MCP clients](docs/guide.md#external-agents).

[![macOS checks](https://github.com/desenyon/infinite/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/desenyon/infinite/actions/workflows/ci.yml)

[Run the tests](docs/guide.md#validation) · [Engineering plan](Developer/PLAN.md) · [Developer handoff](Developer/HANDOFF.md) · [Implementation index](Developer/100-UPGRADES.md) · [Report an issue](https://github.com/desenyon/infinite/issues)
