# Security Policy

## Architecture & Built-In Protections

Motion Studio is designed for safe standalone deployment on a dedicated Wi-Fi access point or local network:

- **No Hardcoded Secrets:** The password of the controls, session signing keys, and the Wi-Fi passphrase are generated locally at first boot via Python's `secrets` module and persisted outside the repository, readable only by the user the studio runs as.
- **One Password for Everything:** Only signing in and the page itself are open. Every report, picture and change needs a session.
- **Cryptographic Authentication:** The password is hashed using salted `hashlib.scrypt` (`N=16384, r=8, p=1`) and verified in constant time via `hmac.compare_digest`.
- **Session, CSRF & Brute-Force Protection:** Signed `HttpOnly; SameSite=Lax` cookies, per-session CSRF tokens validated on every state-mutating `POST`, per-IP sliding-window login rate limiting (`429 Too Many Requests`), a fixed list of files that are served, and `CSP` / `X-Frame-Options: DENY` / `X-Content-Type-Options: nosniff` headers. A new password signs out everybody else.
- **Fair Use:** One address may hold 24 connections and is slowed down to one answer per second and connection after a burst of 200 requests, so that a single phone cannot lock out the others. The hotspot keeps phones from reaching each other (`ap_isolate`). No access point can prevent deliberate radio jamming.
- **Sound:** It only moves the picture. The last moments of it are held in memory; nothing is stored, and the controls have no way to listen.
- **Bluetooth:** The studio can be seen and lets phones connect for two minutes, and only after somebody has asked for it in the controls. During that time any phone nearby can connect, because the studio has no display for a number to compare. The controls list the phones and can remove them. No phone can do more than play music.
- **Computers in the Network:** Motion Studio Link finds the studio by itself, but its sound is ignored until somebody has chosen that computer in the controls. The sound is sent without encryption, and a computer is recognized by a random number that it sends. Whoever can read the traffic of your network could therefore hear the music and take the place of the computer, which could move the picture and nothing else. Use a cable or the hotspot of the studio where that matters.
- **Beat from the Network:** The studio listens for DJ gear and music programs (the ports are in [docs/SYNC.md](docs/SYNC.md)). None of them needs a password, because these protocols have none. What they send is checked for size and sense, and can change the tempo and the title that is shown and nothing else. A source can be pinned in the controls, so that others do not count.
- **OSC Is Off at First:** OSC has no passwords, and its packets could carry a false address. After somebody has switched it on in the controls, only devices that have been let in can move the show, recognized by their address in the network. **Everybody** gives that to the whole network. OSC reaches the same controls as the page, but no passwords, devices or files.
- **Visuals Are Data:** Presets are translated on a PC into a small instruction set that the engine checks before it runs: it can only calculate, never loops without a limit, and has no access to files or the network. Their shaders are translated as well, so nothing of a preset reaches the graphics driver as it is. The collection itself is trusted. The one that the controls fetch comes from the releases of this project, only when somebody asks for it, and it is used only if its SHA-256 checksum is the one in the code. Otherwise make it on a computer of your own.
- **Files and Photos:** Only somebody who has signed in can send pictures and films. Their names are cleaned, they stay in one folder, and size, number of points and free space are checked. Pictures are written again from their pixels, so nothing else in them is kept. Films are decoded by OpenCV and FFmpeg, so keep the system up to date. The photo or the camera picture for **Find shapes** is held in memory until the studio restarts and is never stored.
- **Least Privilege:** The application runs as an unprivileged user on port `8080`, using `iptables` NAT redirection (`80 → 8080`) strictly on `wlan0` so the web server never requires root privileges.

## Reporting a Vulnerability

If you discover a security vulnerability, please open a private GitHub Security Advisory via the **Security** tab of this repository rather than posting a public issue. We will respond promptly and coordinate a fix.
