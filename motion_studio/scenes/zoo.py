"""Photorealistic Interactive Zoo & Wildlife Sanctuary Experiences!

1. Safari: African Savanna (zoo_savanna) — Serengeti golden hour with Giraffes, Elephants, Zebras & Lioness
2. Safari: Amazon Jungle (zoo_jungle) — Lush rainforest waterfall with flying Scarlet Macaws, Toucans & Morpho butterflies
3. Safari: Arctic Penguin Cove (zoo_arctic) — Antarctic ice cove with waddling, diving & swimming Emperor Penguins!
"""

import math
import random

from ..vision import SCREEN_H, SCREEN_W, sample_flow_at
from .base import BaseScene


# ==============================================================================
# 1. SAFARI: AFRICAN SAVANNA (Photorealistic Serengeti Wildlife Sanctuary)
# ==============================================================================

class ZooSavannaScene(BaseScene):
    id = "zoo_savanna"
    name = "Zoo: African Savanna"
    category = "zen"
    accent = (245, 158, 11)
    uses_score = False
    description = "Photorealistic Serengeti safari! Hold calm to feed Giraffes, Elephants & Zebras — wave to stampede!"

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("zoo_savanna")
        self.fed_count = 0
        self.treats = []
        self.dust = []
        self.animals = []
        self._populate_herd()

    def _populate_herd(self):
        # Perspective-scaled African wildlife roaming the grassy foreground plain (y = 430..615)
        specs = [
            ("Giraffe",  "zoo_giraffe",  235.0, 448.0, 210, 280, 46.0,  1),
            ("Elephant", "zoo_elephant", 960.0, 515.0, 265, 188, 38.0, -1),
            ("Zebra",    "zoo_zebra",    510.0, 545.0, 178, 145, 72.0,  1),
            ("Zebra",    "zoo_zebra",    640.0, 585.0, 194, 158, 68.0, -1),
            ("Lioness",  "zoo_lioness",  310.0, 610.0, 204, 115, 62.0,  1),
            ("Giraffe",  "zoo_giraffe", 1070.0, 455.0, 195, 260, 42.0, -1),
        ]
        self.animals = []
        for idx, (label, tex, x, y, w, h, spd, d) in enumerate(specs):
            self.animals.append({
                "label": label, "tex": tex, "x": x, "y": y, "w": w, "h": h,
                "base_spd": spd, "vx": spd * d, "dir": d, "state": "walk",
                "timer": random.uniform(2.0, 5.0), "step": random.uniform(0, math.tau),
                "cd": 0.0, "happy": 0.0, "id": idx,
            })

    def reset(self):
        super().reset()
        self.fed_count = 0
        self.treats.clear()
        self._populate_herd()

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return

        # Calm hands drop glowing acacia leaf treats for wildlife to walk over & eat!
        for b in blobs[:3]:
            if b.speed < 210.0 and random.random() < dt * 2.2 and len(self.treats) < 10:
                self.treats.append([b.x + random.uniform(-25, 25), max(380.0, min(635.0, b.y)), 6.0])

        next_tr = []
        for tr in self.treats:
            tr[2] -= dt
            if tr[2] > 0:
                next_tr.append(tr)
        self.treats = next_tr

        for an in self.animals:
            an["cd"] = max(0.0, an["cd"] - dt)
            an["happy"] = max(0.0, an["happy"] - dt)
            an["timer"] -= dt
            an["step"] += dt * (11.0 if an["state"] == "gallop" else (5.5 if an["state"] == "walk" else 1.5))

            # React to visitor hands (fast wave -> startled gallop + dust; calm hand -> curious approach!)
            for b in blobs[:5]:
                dx = an["x"] - b.x
                dy = (an["y"] - an["h"] * 0.35) - b.y
                d = math.hypot(dx, dy)
                if d < 185.0:
                    if b.speed > 340.0 and an["cd"] <= 0.0:
                        an["state"] = "gallop"
                        an["timer"] = 1.6
                        an["dir"] = 1 if dx >= 0 else -1
                        an["vx"] = an["dir"] * (an["base_spd"] * 3.1)
                        an["cd"] = 0.85
                        self.sound.play("drum_kick" if an["label"] == "Elephant" else "kick")
                        self.emit_burst(an["x"], an["y"] + 25, (235, 190, 115), 14, 240.0, 22.0, 80.0)
                        break
                    elif b.speed <= 220.0 and an["cd"] <= 0.0 and d < 125.0:
                        an["state"] = "graze"
                        an["timer"] = 1.8
                        an["happy"] = 1.6
                        an["cd"] = 1.4
                        self.fed_count += 1
                        self.sound.play_chime(an["id"] % 8)
                        self.add_popup(an["x"], an["y"] - an["h"] * 0.55, f"{an['label'].upper()} HAPPY!", (255, 228, 95), 1.1)
                        self.emit_burst(an["x"], an["y"] - an["h"] * 0.3, (255, 228, 85), 14, 220.0, 20.0, -50.0, "star")
                        break

            # Eat nearby dropped treats!
            for tr in list(self.treats):
                if abs(an["x"] - tr[0]) < 80 and abs(an["y"] - tr[1]) < 75:
                    self.treats.remove(tr)
                    an["happy"] = 1.5
                    self.fed_count += 1
                    self.sound.play_chime(an["id"] % 8)
                    self.emit_burst(tr[0], tr[1], (120, 245, 130), 10, 180.0, 18.0, -40.0, "star")
                    break

            if an["state"] == "graze":
                an["vx"] *= math.exp(-4.0 * dt)
                if an["timer"] <= 0:
                    an["state"] = "walk"
                    an["timer"] = random.uniform(3.0, 6.5)
                    an["dir"] = random.choice((-1, 1))
            elif an["state"] == "gallop":
                if an["timer"] <= 0:
                    an["state"] = "walk"
                    an["timer"] = random.uniform(2.5, 5.5)
            else:
                # Walk toward nearest treat or stroll peacefully across the savanna
                if self.treats:
                    tx = self.treats[0][0]
                    an["dir"] = 1 if tx > an["x"] else -1
                an["vx"] += (an["dir"] * an["base_spd"] - an["vx"]) * min(1.0, dt * 3.0)
                if an["timer"] <= 0:
                    if random.random() < 0.35:
                        an["state"] = "graze"
                        an["timer"] = random.uniform(1.6, 3.2)
                    else:
                        an["dir"] = -an["dir"]
                        an["timer"] = random.uniform(3.0, 6.5)

            an["x"] += an["vx"] * dt
            if an["x"] < 110.0:
                an["x"], an["dir"], an["vx"] = 110.0, 1, abs(an["vx"])
            elif an["x"] > SCREEN_W - 110.0:
                an["x"], an["dir"], an["vx"] = SCREEN_W - 110.0, -1, -abs(an["vx"])

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        glow = self.gfx.tex["glow_white"]
        for tx, ty, _ in self.treats:
            self.gfx.draw_tex(glow, tx, ty, 38, 38, alpha=165, color=(150, 255, 120))

        # Back-to-front depth sorting by ground Y!
        for an in sorted(self.animals, key=lambda a: a["y"]):
            bob = abs(math.sin(an["step"])) * (14.0 if an["state"] == "gallop" else (5.0 if an["state"] == "walk" else 1.0))
            tilt = math.sin(an["step"]) * (5.5 if an["state"] == "gallop" else 1.8)
            cy = an["y"] - an["h"] * 0.42 - bob
            self.gfx.draw_tex(self.gfx.tex["shadow_wide"], an["x"], an["y"] + 8, an["w"] * 0.85, 36, alpha=125)
            if an["tex"] in self.gfx.tex:
                self.gfx.draw_tex(self.gfx.tex[an["tex"]], an["x"], cy, an["w"], an["h"], angle=tilt, flip_x=(an["dir"] < 0))
            if an["happy"] > 0:
                self.gfx.draw_tex(glow, an["x"], cy - an["h"] * 0.35, 76, 76, alpha=int(min(1.0, an["happy"]) * 140), color=(255, 232, 90))

        self.gfx.draw_rect(22, SCREEN_H - 60, 495, 38, (10, 14, 22, 180))
        self.gfx.draw_rect(22, SCREEN_H - 60, 4, 38, (245, 158, 11, 255))
        self.gfx.draw_text(f"SERENGETI SAVANNA  •  WILDLIFE INTERACTIONS: {self.fed_count}", 36, SCREEN_H - 50, "sm", (255, 238, 195), shadow=False)
        self.draw_fx()


# ==============================================================================
# 2. SAFARI: AMAZON RAINFOREST JUNGLE (Macaws, Toucans & Morpho Butterflies!)
# ==============================================================================

class ZooJungleScene(BaseScene):
    id = "zoo_jungle"
    name = "Zoo: Amazon Jungle"
    category = "zen"
    accent = (34, 197, 94)
    uses_score = False
    description = "Photorealistic rainforest canopy! Wave to launch Scarlet Macaws, feed perched Toucans & swirl Morpho butterflies!"

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("zoo_jungle")
        self.calls = 0
        self.macaws = [
            {"x": 260.0, "y": 210.0, "vx": 155.0, "vy": 12.0, "ph": 0.0, "sc": 0.95, "cd": 0.0},
            {"x": 960.0, "y": 280.0, "vx": -140.0, "vy": -15.0, "ph": 2.4, "sc": 0.85, "cd": 0.0},
            {"x": 580.0, "y": 170.0, "vx": 125.0, "vy": 18.0, "ph": 4.2, "sc": 0.75, "cd": 0.0},
        ]
        # Perched Toucans hopping between natural mossy jungle branches!
        self.perches = [(190.0, 360.0), (1085.0, 340.0), (240.0, 520.0), (1040.0, 505.0), (470.0, 415.0)]
        self.toucans = [
            {"x": 190.0, "y": 360.0, "tx": 190.0, "ty": 360.0, "dir": 1, "hop": 0.0, "cd": 0.0, "timer": 3.5},
            {"x": 1085.0, "y": 340.0, "tx": 1085.0, "ty": 340.0, "dir": -1, "hop": 0.0, "cd": 0.0, "timer": 4.2},
        ]
        self.bflies = [
            {"x": random.uniform(200, SCREEN_W - 200), "y": random.uniform(160, SCREEN_H - 140),
             "vx": random.uniform(-60, 60), "vy": random.uniform(-40, 40),
             "flap": random.uniform(0, 10), "col": "blue" if i % 2 == 0 else "orange"}
            for i in range(8)
        ]

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return

        # Soaring Scarlet Macaws banking through canopy sunbeams!
        for mc in self.macaws:
            mc["cd"] = max(0.0, mc["cd"] - dt)
            mc["ph"] += dt * 7.5
            mc["vy"] += (math.sin(now * 1.4 + mc["ph"] * 0.2) * 55.0 - mc["vy"]) * min(1.0, dt * 2.2)
            for b in blobs[:5]:
                dx, dy = mc["x"] - b.x, mc["y"] - b.y
                d = math.hypot(dx, dy)
                if d < 175.0 and mc["cd"] <= 0.0:
                    mc["cd"] = 0.7
                    mc["vx"] = (280.0 if dx >= 0 else -280.0)
                    mc["vy"] = -140.0 + random.uniform(-60, 60)
                    self.calls += 1
                    self.sound.play("squeak")
                    self.emit_burst(mc["x"], mc["y"], (255, 75, 55), 14, 280.0, 20.0, 60.0, "star")
                    break
            mc["vx"] += ((145.0 if mc["vx"] >= 0 else -145.0) - mc["vx"]) * min(1.0, dt * 1.6)
            mc["x"] += mc["vx"] * dt
            mc["y"] = max(115.0, min(420.0, mc["y"] + mc["vy"] * dt))
            if mc["x"] < -120: mc["x"], mc["vx"] = -100, abs(mc["vx"])
            elif mc["x"] > SCREEN_W + 120: mc["x"], mc["vx"] = SCREEN_W + 100, -abs(mc["vx"])

        # Perched Toco Toucans leaping between jungle branches when waved at!
        for tc in self.toucans:
            tc["cd"] = max(0.0, tc["cd"] - dt)
            tc["timer"] -= dt
            for b in blobs[:5]:
                if tc["cd"] <= 0.0 and (tc["x"] - b.x) ** 2 + (tc["y"] - b.y) ** 2 < 140.0 ** 2:
                    tc["cd"] = 0.9
                    dest = random.choice([p for p in self.perches if abs(p[0] - tc["x"]) > 120])
                    tc["tx"], tc["ty"] = dest
                    tc["dir"] = 1 if dest[0] >= tc["x"] else -1
                    tc["hop"] = 1.0
                    self.calls += 1
                    self.sound.play_chime(random.randint(0, 7))
                    self.add_popup(tc["x"], tc["y"] - 65, "TOUCAN CALL!", (255, 205, 55), 0.9)
                    self.emit_burst(tc["x"], tc["y"], (255, 195, 45), 12, 240.0, 18.0, 0.0, "star")
                    break
            if tc["timer"] <= 0:
                tc["timer"] = random.uniform(4.5, 8.0)
                dest = random.choice(self.perches)
                tc["tx"], tc["ty"] = dest
                tc["dir"] = 1 if dest[0] >= tc["x"] else -1
                tc["hop"] = 1.0
            tc["x"] += (tc["tx"] - tc["x"]) * min(1.0, dt * 4.5)
            tc["y"] += (tc["ty"] - tc["y"]) * min(1.0, dt * 4.5)
            tc["hop"] = max(0.0, tc["hop"] - dt * 1.8)

        # Swirling Blue Morpho butterflies responding to optical flow!
        for bf in self.bflies:
            bf["flap"] += dt * 14.0
            fx, fy = sample_flow_at(flow, bf["x"], bf["y"], 80.0)
            bf["vx"] += (math.sin(now * 1.8 + bf["flap"] * 0.1) * 85.0 + fx * 0.35 - bf["vx"]) * dt * 2.0
            bf["vy"] += (math.cos(now * 1.5 + bf["flap"] * 0.1) * 65.0 + fy * 0.35 - bf["vy"]) * dt * 2.0
            bf["x"] = (bf["x"] + bf["vx"] * dt) % SCREEN_W
            bf["y"] = max(95.0, min(SCREEN_H - 95.0, bf["y"] + bf["vy"] * dt))

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)

        for bf in self.bflies:
            f = 0 if math.sin(bf["flap"]) >= 0 else 1
            deg = math.degrees(math.atan2(bf["vy"], bf["vx"])) + 90.0
            self.gfx.draw_tex(self.gfx.tex[f"bfly_{bf['col']}_{f}"], bf["x"], bf["y"], 72, 62, angle=deg)

        for tc in self.toucans:
            arc = math.sin(tc["hop"] * math.pi) * 65.0
            self.gfx.draw_tex(self.gfx.tex["shadow_wide"], tc["x"], tc["y"] + 54, 110, 28, alpha=95)
            if "zoo_toucan" in self.gfx.tex:
                self.gfx.draw_tex(self.gfx.tex["zoo_toucan"], tc["x"], tc["y"] - arc, 146, 128, flip_x=(tc["dir"] < 0))

        for mc in self.macaws:
            w = 186 * mc["sc"]
            h = 200 * mc["sc"] * (0.86 + 0.16 * math.sin(mc["ph"]))
            tilt = max(-18.0, min(18.0, mc["vy"] * 0.08))
            if "zoo_macaw" in self.gfx.tex:
                self.gfx.draw_tex(self.gfx.tex["zoo_macaw"], mc["x"], mc["y"], w, h, angle=tilt, flip_x=(mc["vx"] < 0))

        self.gfx.draw_rect(22, SCREEN_H - 60, 480, 38, (8, 18, 14, 185))
        self.gfx.draw_rect(22, SCREEN_H - 60, 4, 38, (34, 197, 94, 255))
        self.gfx.draw_text(f"AMAZON RAINFOREST  •  WILDLIFE CALLS: {self.calls}", 36, SCREEN_H - 50, "sm", (215, 255, 225), shadow=False)
        self.draw_fx()


# ==============================================================================
# 3. SAFARI: ARCTIC PENGUIN COVE (Waddling, Diving & Swimming Emperor Penguins!)
# ==============================================================================

class ZooArcticScene(BaseScene):
    id = "zoo_arctic"
    name = "Zoo: Arctic Penguins"
    category = "zen"
    accent = (56, 189, 248)
    uses_score = False
    description = "Photorealistic Antarctic penguin cove! Wave to send Emperor Penguins belly-sliding & splashing into the lagoon!"

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("zoo_arctic")
        self.splashes = 0
        self.ripples = []
        self.snow = [
            [random.uniform(0, SCREEN_W), random.uniform(0, SCREEN_H), random.uniform(22, 65), random.uniform(6, 16)]
            for _ in range(75)
        ]
        self.penguins = [
            {"x": 165.0, "y": 475.0, "home_x": 175.0, "home_y": 475.0, "vx": 38.0, "vy": 0.0, "dir": 1, "state": "waddle", "sc": 0.92, "ph": 0.0, "timer": 3.0, "cd": 0.0},
            {"x": 295.0, "y": 540.0, "home_x": 285.0, "home_y": 540.0, "vx": -35.0, "vy": 0.0, "dir": -1, "state": "waddle", "sc": 1.05, "ph": 1.6, "timer": 2.4, "cd": 0.0},
            {"x": 1030.0, "y": 585.0, "home_x": 1030.0, "home_y": 585.0, "vx": -36.0, "vy": 0.0, "dir": -1, "state": "waddle", "sc": 1.0, "ph": 3.1, "timer": 3.5, "cd": 0.0},
            {"x": 640.0, "y": 495.0, "home_x": 210.0, "home_y": 510.0, "vx": 150.0, "vy": 0.0, "dir": 1, "state": "swim", "sc": 0.85, "ph": 0.8, "timer": 4.0, "cd": 0.0},
            {"x": 115.0, "y": 595.0, "home_x": 135.0, "home_y": 595.0, "vx": 30.0, "vy": 0.0, "dir": 1, "state": "waddle", "sc": 1.12, "ph": 4.5, "timer": 2.8, "cd": 0.0},
        ]

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return

        for sn in self.snow:
            fx, _ = sample_flow_at(flow, sn[0], sn[1], 70.0)
            sn[0] = (sn[0] + (18.0 + fx * 0.25) * dt) % SCREEN_W
            sn[1] = (sn[1] + sn[2] * dt) % SCREEN_H

        for pg in self.penguins:
            pg["cd"] = max(0.0, pg["cd"] - dt)
            pg["timer"] -= dt
            pg["ph"] += dt * (9.0 if pg["state"] == "waddle" else 13.0)

            for b in blobs[:5]:
                if pg["cd"] <= 0.0 and (pg["x"] - b.x) ** 2 + (pg["y"] - b.y) ** 2 < 145.0 ** 2:
                    pg["cd"] = 1.1
                    if pg["state"] == "waddle":
                        # Belly-slide & SPLASH straight into the turquoise lagoon!
                        pg["state"] = "dive"
                        pg["dir"] = 1 if pg["x"] < 640 else -1
                        pg["vx"] = pg["dir"] * 290.0
                        pg["vy"] = -180.0
                        self.splashes += 1
                        self.sound.play("plop")
                        self.add_popup(pg["x"], pg["y"] - 80, "BELLY SLIDE!", (140, 240, 255), 0.9)
                    else:
                        pg["vx"] = (240.0 if pg["x"] >= b.x else -240.0)
                        pg["dir"] = 1 if pg["vx"] >= 0 else -1
                        self.sound.play("plop")
                        self.ripples.append([pg["x"], pg["y"], 14.0, 145.0])
                        self.emit_burst(pg["x"], pg["y"], (185, 245, 255), 14, 240.0, 18.0, 120.0)
                    break

            if pg["state"] == "waddle":
                pg["x"] += pg["vx"] * dt
                if pg["home_x"] < 500:
                    if pg["x"] < 75: pg["x"], pg["vx"], pg["dir"] = 75, abs(pg["vx"]), 1
                    elif pg["x"] > 385: pg["x"], pg["vx"], pg["dir"] = 385, -abs(pg["vx"]), -1
                else:
                    if pg["x"] < 920: pg["x"], pg["vx"], pg["dir"] = 920, abs(pg["vx"]), 1
                    elif pg["x"] > 1190: pg["x"], pg["vx"], pg["dir"] = 1190, -abs(pg["vx"]), -1
            elif pg["state"] == "dive":
                pg["vy"] += 560.0 * dt
                pg["x"] += pg["vx"] * dt
                pg["y"] += pg["vy"] * dt
                if pg["y"] >= 505.0 and 410.0 <= pg["x"] <= 920.0:
                    pg["state"] = "swim"
                    pg["timer"] = random.uniform(4.0, 7.5)
                    pg["vy"] = 0.0
                    pg["vx"] = pg["dir"] * 145.0
                    self.sound.play("plop")
                    self.ripples.append([pg["x"], pg["y"] + 15, 18.0, 190.0])
                    self.emit_burst(pg["x"], pg["y"], (220, 250, 255), 22, 320.0, 20.0, 240.0)
                elif pg["y"] > 610.0:
                    pg["y"] = 540.0
                    pg["state"] = "swim"
                    pg["timer"] = 4.5
            else:
                # Swimming gracefully in the icy turquoise cove!
                pg["x"] += pg["vx"] * dt
                pg["y"] = 485.0 + math.sin(now * 2.2 + pg["ph"] * 0.25) * 32.0
                if pg["x"] < 460.0: pg["x"], pg["vx"], pg["dir"] = 460.0, abs(pg["vx"]), 1
                elif pg["x"] > 880.0: pg["x"], pg["vx"], pg["dir"] = 880.0, -abs(pg["vx"]), -1
                if pg["timer"] <= 0:
                    # Hop cleanly back onto snow ledge
                    pg["state"] = "waddle"
                    pg["x"], pg["y"] = pg["home_x"], pg["home_y"]
                    pg["vx"] = 36.0 * (1 if pg["home_x"] < 500 else -1)
                    pg["dir"] = 1 if pg["vx"] >= 0 else -1
                    pg["timer"] = random.uniform(4.0, 7.0)

        self.ripples = [[x, y, r + 135 * dt, mr] for x, y, r, mr in self.ripples if r < mr][-18:]

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        ring = self.gfx.tex["ripple_ring"]
        for x, y, r, mr in self.ripples:
            self.gfx.draw_tex(ring, x, y, r * 2, r * 1.1, alpha=int((1.0 - r / mr) * 210), color=(210, 248, 255))

        for pg in sorted(self.penguins, key=lambda p: p["y"]):
            w, h = 112 * pg["sc"], 186 * pg["sc"]
            if pg["state"] == "waddle":
                ang = math.sin(pg["ph"]) * 7.5
                cy = pg["y"] - h * 0.44 - abs(math.sin(pg["ph"])) * 6.0
                self.gfx.draw_tex(self.gfx.tex["shadow_wide"], pg["x"], pg["y"] + 8, w * 0.85, 30, alpha=110)
            elif pg["state"] == "dive":
                ang = 68.0 if pg["dir"] > 0 else -68.0
                cy = pg["y"] - h * 0.25
            else:
                # Torpedo-swimming horizontally across the turquoise water!
                ang = 82.0 if pg["dir"] > 0 else -82.0
                cy = pg["y"]
            if "zoo_penguin" in self.gfx.tex:
                self.gfx.draw_tex(self.gfx.tex["zoo_penguin"], pg["x"], cy, w, h, angle=ang, flip_x=(pg["dir"] < 0))

        glow = self.gfx.tex["glow_white"]
        for x, y, _, sz in self.snow:
            self.gfx.draw_tex(glow, x, y, sz, sz, alpha=185, color=(235, 248, 255))

        self.gfx.draw_rect(22, SCREEN_H - 60, 480, 38, (8, 16, 28, 185))
        self.gfx.draw_rect(22, SCREEN_H - 60, 4, 38, (56, 189, 248, 255))
        self.gfx.draw_text(f"ANTARCTIC PENGUIN COVE  •  SPLASH DIVES: {self.splashes}", 36, SCREEN_H - 50, "sm", (215, 245, 255), shadow=False)
        self.draw_fx()
