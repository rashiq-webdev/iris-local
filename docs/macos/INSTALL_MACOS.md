# Install Iris on a Mac

**This is a first version. Nobody has tried it on a real Mac yet.** What works and what does not: [MACOS_SUPPORT.md](MACOS_SUPPORT.md).

You need a Mac with an Apple chip (M1 or newer), macOS 14 or newer, and about 12 GB of free space. To check: Apple menu > About This Mac.

## Install

1. Download `iris-<version>-macos.tar.gz` and double-click it. You get a folder.
2. Open **Terminal** (press Command and Space, type Terminal, press Return).
3. Type `bash ` with a space after it. Drag the file `install.sh` from the folder's `scripts/macos` into the Terminal window. Press Return.
4. Read what it will do. Type `y` and press Return.

It takes some minutes. You do not need an administrator password. If a step fails, it says why; run it again after fixing it.

To only see the steps, add ` --dry-run` at the end of the line.

## Use it

Open <http://127.0.0.1:8765> in your browser. Iris asks for a PIN once. The installer shows the command that prints it.
Iris starts by itself when you sign in to the Mac. Only this Mac can reach it.

## Your phone

Install Tailscale on the Mac (<https://tailscale.com/download/mac>) and on the phone, and sign in to both with the same account.

## Update

Download the new version and do the install steps again. Your chats and settings stay.

## Remove

In Terminal: `bash "$HOME/Library/Application Support/iris-local/app/scripts/macos/uninstall.sh"`

Your chats and settings stay unless you say yes when it asks. Saved keys stay in your Keychain: open Keychain Access and search for `iris-local`.

## Problems

What Iris wrote while it ran is in `~/Library/Application Support/iris-local/logs/server.log`.

| You see | Do this |
| --- | --- |
| "This Mac has an Intel processor" | Iris does not run on Intel Macs |
| "Something else already answers ... at port 8765" | close the other program, or restart the Mac, then run it again |
| "macOS did not start Iris" | sign out, sign in, open the address above |
| "The download is not the expected file" | nothing was installed from it. Try again on another network |

| Option | Meaning |
| --- | --- |
| `--dry-run` | show every step, change nothing |
| `--yes` | do not ask, also not before the AI model (up to 7 GB) |
| `--no-ollama` | do not download Ollama |
| `--no-model` | do not download an AI model now |
| `--no-start` | do not start Iris now |
