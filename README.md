# Pi 2 Motion Studio Pro

[![CI — Lint, Security & Test Suite](https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/ci.yml)
[![CodeQL Security Analysis](https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/codeql.yml/badge.svg)](https://github.com/RandyNorthrup/pi-motion-studio/actions/workflows/codeql.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-cyan.svg)](LICENSE)

A **GPU-accelerated (60 FPS @ 1280×720)** interactive projection, floor-play, and dual-webcam EyeToy studio built from the ground up for **Raspberry Pi 2 Model B** (and newer Pis).

Features **42 full, polished GPU-accelerated experiences** across **1P vs CPU & 2P Versus Sports** (including **Rock 'Em Sock 'Em Robots**, **Stadium Soccer** with animated foosball player characters, **Official 10-Frame Bowling**, and **3-Ball Neon Pinball**), **Full Arcade & Boss Battles**, **Music & Air Drawing**, **Photorealistic Real-World Travel**, **Photorealistic Interactive Zoo Habitats (Aquarium, African Savanna, Amazon Jungle & Arctic Penguins)**, **Cat & Dog Sensory Play**, and **Physics-Driven Zen Environments** — controlled from any phone or tablet over a standalone **Wi-Fi Captive Portal + Scannable QR Codes** with **Role-Based Admin & Player Portals**.

---

## Live Raspberry Pi 2 GPU Showcase

All screenshots below were captured directly from a Raspberry Pi 2 Model B Rev 1.1 VideoCore IV GPU running at **1280×720 / 60 FPS** with **30 FPS Logitech C920 optical-flow tracking**:

| Rock 'Em Sock 'Em Robots (Spring KO!) | Stadium Soccer (Animated Foosball Characters) |
| :---: | :---: |
| ![Rock 'Em Sock 'Em Robots](docs/screenshots/robots_ko.jpg) | ![Stadium Soccer](docs/screenshots/soccer_foosball_chars.jpg) |

| Zoo: African Savanna (Photorealistic!) | Zoo: Amazon Jungle (Photorealistic!) |
| :---: | :---: |
| ![African Savanna](docs/screenshots/zoo_savanna.jpg) | ![Amazon Jungle](docs/screenshots/zoo_jungle.jpg) |

| Aquarium: Ocean Reef + Sea Turtles | Official 10-Frame Pro Bowling |
| :---: | :---: |
| ![Ocean Aquarium](docs/screenshots/coral_reef.jpg) | ![10-Pin Bowling](docs/screenshots/bowling_10frame.jpg) |

| Realistic Wave-Equation Koi Pond | Neon Cyberpunk Arcade Pinball |
| :---: | :---: |
| ![Koi Pond](docs/screenshots/zen_koi.jpg) | ![Neon Pinball](docs/screenshots/neon_pinball.jpg) |

---

## Highlights & Capabilities

### 42 Full Experiences Across 6 Categories (1P vs CPU & 2P Versus!)
- **Sports (7 Full Games):** Stadium Soccer (first-to-5 match with animated foosball player characters, 1P & 2P), Neon Air Hockey (first-to-7, speedometer & rally counter, 1P & 2P), **Rock 'Em Sock 'Em Robots** (Best-of-3 championship, telescoping piston punches, guard & spring pop-off head KO, 1P & 2P), Glass Marbles (3-stage tournament with Heavy King Marble), 10-Pin Bowling (official 10-frame scoreboard, Strike/Spare bonus math & 2P alternating), Reflex Boxing (3-round championship & 2P split-ring), Neon Arcade Pinball (3-ball cabinet, Ball Save, 5x Multiplier, Extra Ball & Multiball)
- **Arcade & Rhythm (6 Full Games):** Synthwave Beat Slash (60s 4-section rhythm track, Accuracy % & 2P stereo duel), Laser Heist Vault (5-floor vault heist, 3 alarm strikes & Master Diamond escape), Fruit Slice Dojo (3-lives waves + 2P 60s split-dojo duel), Bug Splat! (5-wave picnic defense + Wave 5 Giant Queen Scarab Boss), Whack-a-Mole Carnival (60s 3-stage carnival + Final 15s Golden Fever & 2P whack-off), Camera & Optical-Flow Aim
- **Music, Air Drawing & Sandboxes (6):** Virtual 7-Pad Stage Drum Kit (with 4/4 Rock Beat Ring guide), Crystal Piano Jam (with Follow-the-Stars melody companion), Neon Air Drawing, Liquid Ink Fluid Marbling, Cosmic Gravity Galaxy & Black Hole, Alpine Blizzard & Frost-Wipe Aurora
- **Photorealistic World Stage Teleport — EyeToy Camera (8):** Real DSLR travel photography of Paris (Eiffel Twilight), Rome (Colosseum Sunset), Germany (Neuschwanstein Castle), Antarctica (Polar Aurora), Japan (Mount Fuji & Chureito Pagoda), Mexico (San Miguel Plaza), Brazil (Copacabana Rio) + Cartoon Pop-Art Hero (`POW!`/`ZAP!`/`BAM!`) — with 1-tap Empty-Room Virtual Green-Screen silhouette cutout!
- **Pets — Cats & Dogs (7):** Cat Mouse & Laser, Cat Autumn Leaf Rustle & Crickets, Cat Fish Splash, Cat Fluttering Butterflies, Dog Backyard Tennis & Squirrel *(tuned for canine yellow/blue dichromatic vision)*, Dog Giant Bubble Pop, Dog Interactive Digging Hole & Buried Bones (with auto-rebury)
- **Interactive Zoo Habitats & Soothing Zen (8):** **Aquarium: Ocean Reef** (photorealistic reef with gliding Green Sea Turtles, Clownfish & Blue Tangs), **Zoo: African Savanna** (photorealistic Serengeti with interactive Giraffes, Elephants, Zebras & Lioness), **Zoo: Amazon Jungle** (photorealistic rainforest waterfall with soaring Scarlet Macaws, Toucans & Morpho butterflies), **Zoo: Arctic Penguins** (Antarctic lagoon with waddling, belly-sliding & diving Emperor Penguins), Realistic 2D Wave-Equation Koi Pond, 3D Normal-Mapped Zen Sand Garden, Bioluminescent Abyssal Ocean, Sakura & Aurora Twilight

### Dual-Webcam Hardware Architecture
- Permanently binds **two USB webcams** via `/dev/v4l/by-path/` hardware port IDs (never swaps on reboot):
  - **Camera 1 (Projection-Facing):** Dedicated to **Wall / Screen** and **Floor Projection** modes with separate persisted 9-point RANSAC (`±px RMS`) or 4-corner manual homography calibrations.
  - **Camera 2 (Player-Facing):** Automatically activated in **EyeToy Mirror** and **World Stage** modes so players and pets never need to re-aim cameras.
- **Dense Farneback Optical Flow** (`64×36` @ ~4 ms on ARMv7) delivers real directional kick, punch, bowl, and blade-slash velocity vectors `(vx, vy)` at **26–30 FPS**.
- Eliminates SDL2 KMSDRM VSync GIL starvation (`vsync=False` + `Clock.tick(60)`) and unlocks VideoCore IV hardware bilinear texture filtering (`SDL_RENDER_SCALE_QUALITY=1`).

### Standalone Wi-Fi Hotspot, Captive Portal & Dual Portals
- Broadcasts a dedicated **`MotionStudio`** Wi-Fi Access Point (`192.168.4.1`) via `hostapd` + `dnsmasq` (RFC 8910 DHCP Option 114 + DNS hijack + port `80 → 8080` NAT redirect) while leaving `eth0` untouched.
- **On-Screen HDMI QR Overlay** displays both a scannable **Wi-Fi Auto-Connect QR** and **Direct Portal URL QR** right on the screen.
- **Two Role-Based Portals:**
  - **Player Arcade Portal:** 1-tap Guest access (or optional Admin-configured Player PIN) with visual artwork cards, pause/reset, sound & speed only — calibration and system controls remain locked (`403 Forbidden`).
  - **Admin Studio Portal:** Mode-aware UI (Wall, Floor, and EyeToy Mirror each show *only* relevant controls), **5-Step Guided First-Time Setup & Calibration Wizard** with side-by-side live dual-camera previews, optical-flow sensitivity tuning, and security settings.

---

## System Architecture

```mermaid
flowchart LR
  subgraph Pi["Raspberry Pi 2 Model B (KMSDRM + VideoCore IV GPU)"]
    Cam1["USB Cam 1\n(Wall / Floor)"] --> Vision["VisionEngine\n30 FPS + Farneback Optical Flow"]
    Cam2["USB Cam 2\n(Player / EyeToy)"] --> Vision
    Vision --> App["SDL2 Hardware Renderer\n1280x720 @ 60 FPS + Synth Audio"]
    App --> HDMI["HDMI Output\n(Projector / Monitor)"]
    Auth["AuthManager\nscrypt + HMAC + CSRF + Rate Limit"] --> Web["ThreadingHTTPServer :8080\nCaptive Portal + Dual-Portal API"]
    Web <--> App
    AP["hostapd + dnsmasq\nMotionStudio AP (192.168.4.1)"] --> NAT["iptables 80 -> 8080"]
    NAT --> Web
  end
  Phone["Phone / Tablet\n(Scan Wi-Fi QR)"] <--> AP
```

---

## Quick Start on Raspberry Pi OS Lite (32-bit / 64-bit)

### 1. Install System Packages
```bash
sudo apt-get update
sudo apt-get install -y --no-install-recommends \
  python3-opencv python3-pygame python3-numpy python3-pil python3-qrcode \
  v4l-utils hostapd dnsmasq iptables
```

### 2. Clone & Configure Standalone Wi-Fi AP + Auto-Start
```bash
git clone https://github.com/RandyNorthrup/pi-motion-studio.git ~/pi-motion-studio
cd ~/pi-motion-studio
sudo bash scripts/setup_pi_ap.sh
sudo cp scripts/motion-studio.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now motion-studio.service
```

### 3. Connect & Run the 5-Step Setup Wizard
1. Scan the **Wi-Fi QR code** displayed on your HDMI monitor/projector to join **`MotionStudio`**.
2. The Captive Portal opens automatically to the **Login Screen**.
3. Sign in to **Admin Studio** using the auto-generated first-boot password displayed on the HDMI screen, follow the **5-Step Guided Setup & Calibration Wizard**, and enjoy!

*(For desktop testing over an HDMI capture card on Windows, see [view_pi.ps1](view_pi.ps1).)*

---

## Security & Quality Assurance

See [SECURITY.md](SECURITY.md) and [CONTRIBUTING.md](CONTRIBUTING.md) for full details. Every commit is validated by GitHub Actions:
- **Ruff** linting (`E`, `F`, `W`, `S`, `B`, `UP`)
- **Bandit** static security analysis + **CodeQL** scanning + **Dependabot**
- **Pytest** automated headless test suite verifying `scrypt` auth, session tamper rejection, CSRF validation, brute-force rate limiting, captive portal redirects, RBAC isolation, QR encoding, and asset integrity.

## License

MIT License — see [LICENSE](LICENSE).
