# Jarvis Connect C4: Privacy Mode research (2026-11-28)

The goal: while the owner controls the PC from the phone, the PC's own monitors must not show what's happening. The
brief's rules decide what counts:
- A black overlay, or turning the monitor's power off, is **not** privacy.
- Where privacy can't be guaranteed, the feature must say **unsupported**.
- Unsigned drivers must never be installed, and no driver is installed without the owner's approval.
- Windows sign-in, UAC and the secure desktop are never bypassed, and local emergency controls stay working.

## Why a driver is needed on this PC

This PC runs Windows 11 Home, which has no Remote Desktop host, so there is no RDP session with its own screen. The
only documented way to keep a working desktop while the physical monitors show nothing:
1. Give Windows another display: a virtual monitor from an Indirect Display Driver (IDD, built on Microsoft's IddCx).
2. Make it the **only active display** with `SetDisplayConfig`. The physical monitors are detached, get no signal and
   go dark.
3. Stream the virtual monitor to the phone.

SetDisplayConfig turns off every path left out of the supplied array. Applied without `SDC_SAVE_TO_DATABASE`, the
change is temporary. `SetDisplayConfig(0, NULL, 0, NULL, SDC_APPLY | SDC_USE_DATABASE_CURRENT)` brings back the saved
layout at any time, and a reboot does too. ([Microsoft Learn: SetDisplayConfig][sdc];
[WDDM CCD PersistentReset test][ccd])

Projects already work this way: `sunshine-vdisplay --exclusive` turns off all other displays while streaming to a
virtual display, then restores them from Windows' display database. ([sunshine-vdisplay][svd])

## Driver options

| Option | License | Signed? | Notes |
|---|---|---|---|
| **Virtual Display Driver** (VirtualDrivers, by MikeTheTech) | MIT | Yes: "certificate by SignPath Foundation"; test signing is mentioned only for ARM64 | IddCx 1.10, Windows 10/11. Installs with its control app or `winget install --id=VirtualDrivers.Virtual-Display-Driver -e` (needs administrator rights, so the owner does it). Modes live in `C:\VirtualDisplayDriver\vdd_settings.xml`. Uninstall from the app or Device Manager. Recovery from a black screen: Win+P, or Safe Mode. ([GitHub][vdd], [SignPath project][sp]) |
| Parsec VDD | Closed binary; no redistribution grant found | Yes (Parsec) | Fine for one person's own PC; can't ship in a product. At most 5 custom modes. ([cropcast analysis][crop], [parsec-vdd][pvdd]) |
| SudoVDA (Apollo) | MIT / CC0 | **Self-signed only** | Installing it means trusting a self-signed certificate. **Rejected** under the brief's "no unsigned drivers". ([cropcast analysis][crop]) |
| Our own IDD (Microsoft sample) | MIT sample | Needs an EV certificate (~US$300–500 a year) + Microsoft attestation signing | The right path for a distributed product later. Not possible today. ([Microsoft driver signing options][signing]) |
| No driver | — | — | Privacy Mode reported **unsupported** on this PC; everything else in Connect works. |

## Proposed design (with a signed IDD installed by the owner)

- **Turning it on:**
  - Check the virtual monitor exists.
  - Save the current display paths in a recovery journal (`%LOCALAPPDATA%\OpenJarvisLocal\connect\privacy.json`).
  - Apply an IDD-only topology, temporarily (never saved to Windows' database).
  - Check with `QueryDisplayConfig` that no physical path is still active. If any is, undo the change and report "couldn't hide the screen", never "private".
- **Turning it off:**
  - Restore with `SDC_USE_DATABASE_CURRENT` (falling back to the journal, then `DisplaySwitch /extend`).
  - Then **lock Windows**, as OPPO's mode does after disconnecting.
- **Watchdog, a separate small process:**
  - It restores and locks if the phone's session stops (no heartbeat for 15 s), if the Jarvis server dies, or if it is told to.
  - On server start, an open journal entry means a crash happened while private: restore and lock.
  - A reboot restores on its own, because nothing was saved.
- **Local emergency controls are kept:** Win+P and the PC's own sign-in still work.
- **Someone at the PC brings a monitor back** (Win+P, plugging in a monitor, or Windows reverting after sleep): Jarvis
  sees the topology change and **locks Windows at once**, then tells the phone. The person at the PC sees only the lock
  screen, and the owner still has full local control.
- **Capture** follows the virtual monitor:
  - DXGI duplication if its output is on the adapter `ddagrab` uses. That needs checking after install.
  - Otherwise GDI, which captures whatever is on the desktop.
- **Never:** a black overlay, monitor power-off presented as privacy, bypassing sign-in or UAC, or hiding that a
  session is active. The phone always shows that Privacy Mode is on, and every change is audited.
- **Permission:** the `privacy` grant from C1, plus confirmation on the phone.

## Still to verify after installation (hardware)

1. The virtual monitor and the physical one work together, and an IDD-only topology applies and restores.
2. The physical monitor really shows no picture: the owner checks it by eye.
3. Capture of the virtual monitor (DXGI or GDI).
4. Sleep/wake and monitor power-off while private (Windows may revert, which must trigger the lock).
5. The secure desktop (UAC, lock screen) shows on the virtual monitor, not the physical one.

[sdc]: https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setdisplayconfig
[ccd]: https://learn.microsoft.com/en-us/previous-versions/windows/hardware/hck/hh998426(v=vs.85)
[svd]: https://github.com/Zayrick/sunshine-vdisplay
[vdd]: https://github.com/VirtualDrivers/Virtual-Display-Driver
[sp]: https://signpath.org/projects/virtual-display-driver/
[crop]: https://github.com/lumi-fiona/cropcast/issues/2
[pvdd]: https://github.com/nomi-san/parsec-vdd
[signing]: https://learn.microsoft.com/en-us/windows-hardware/drivers/dashboard/driver-signing-offerings

## Installation and first hardware check (2026-11-28)

- **Download:** the official release `VDD.Control.25.7.23.zip`, SHA256 `a701f227…9609154`, which matches the winget manifest `VirtualDrivers.Virtual-Display-Driver` 25.7.23.
- **Signatures:** `MttVDD.dll`, `mttvdd.cat` and the control app are signed by **SignPath Foundation**; the bundled `devcon.exe` by Microsoft.
- **Installed:** at the owner's request, only the display driver (`devcon install MttVDD.inf Root\MttVDD`); the owner approved the UAC prompt. The bundled Virtual Audio Driver (a kernel driver) was **not** installed.
- **Signature as Windows records it:** the driver store shows `Signer Name: SignPath Foundation`. WMI shows `IsSigned: False`: the driver is not **Microsoft**-signed (no WHQL or attestation). It is a user-mode (UMDF) driver with an Authenticode signature from SignPath Foundation, which Windows accepted. A product release would need Microsoft attestation signing (C17).
- **Layout after install:** Windows set the virtual monitor ("VDD by MTT", EDID `MTT1337`) to **duplicate** the laptop's built-in panel, so there is no invisible extended desktop. This PC is a laptop (RTX 4070 Laptop GPU plus Intel UHD).
- **Hardware check** (`scripts/privacy_hardware_test.py`, 10 s, with the owner watching):
  - Windows reported the virtual monitor as the only active display, with no physical path.
  - DXGI duplication captured the virtual monitor at 1920×1080, and GDI showed a normal lit desktop.
  - The saved layout came back by itself (code 0).
  - **The owner confirmed by eye that the laptop panel was completely dark.**
