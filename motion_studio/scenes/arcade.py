"""Full-Featured Production Arcade & Rhythm Games — Complete lives/timers/waves/bosses/scorecards & 1P/2P!

1. Fruit Slice Dojo (Classic 3-Lives Waves + 2P 60s Split-Dojo Battle, Splitting Halves & Blitz Combos)
2. Bug Splat! (Full 5-Wave Picnic Defense, 5 Picnic Hearts & Wave 5 Giant Queen Scarab Boss!)
3. Whack-a-Mole Carnival (Full 60-Second 3-Stage Championship, Final 15s Golden Fever & 2P Whack-Off!)
4. Crystal Piano Jam (8-Key Harmonic Crystal Bars + Interactive Follow-the-Stars Melody Companion!)
5. Synthwave Beat Slash (Full 60-Second 4-Section Rhythm Song Track, Accuracy %, Energy Bar & 2P Duel!)
6. Laser Heist Vault (Full 5-Floor Vault Heist Mission, 3 Alarm Strikes & Master Diamond Escape!)
"""

import math
import random
import pygame

from ..vision import SCREEN_W, SCREEN_H, sample_flow_at, split_player_blobs
from .base import BaseScene


# ==============================================================================
# 1. FRUIT SLICE DOJO (Classic 3-Lives Waves + 2P 60s Split-Dojo Versus!)
# ==============================================================================

class FruitSliceScene(BaseScene):
    id = "fruit_slice"
    name = "Fruit Slice Dojo"
    category = "arcade"
    accent = (244, 63, 94)
    description = "Full 3-lives arcade Fruit Dojo with escalating waves & bombs — or 2P 60-second Split-Dojo battle!"

    FRUITS = [
        ("watermelon", 46, (238, 52, 74), 15),
        ("orange", 40, (255, 168, 34), 15),
        ("kiwi", 38, (112, 204, 52), 20),
        ("strawberry", 38, (226, 32, 62), 20),
    ]

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("fruit_dojo", self._build_dojo_tex)
        self._start_game()

    def _build_dojo_tex(self):
        s = pygame.Surface((SCREEN_W, SCREEN_H))
        s.fill((36, 24, 16))
        return self.gfx.make_tex(s)

    def _start_game(self):
        self.items = []
        self.halves = []
        self.blade_l = []
        self.blade_r = []
        self.spawn_t = 0.55
        self.lives = 3
        self.wave = 1
        self.sliced_total = 0
        self.best_blitz = 0
        self.p1_score = 0
        self.p2_score = 0
        self.duel_t = 60.0
        self.hurt_flash = 0.0
        self.match_over = False
        self.rematch_t = 0.0
        self.banner = "WAVE 1 — SLICE THE FRUIT, DODGE BOMBS!"
        self.banner_until = 0.0

    def reset(self):
        super().reset()
        self._start_game()

    def _spawn_wave(self, is_2p: bool):
        cnt = min(6, 2 + self.wave // 2 + random.randint(0, 2))
        bomb_chance = min(0.26, 0.12 + self.wave * 0.025)
        for i in range(cnt):
            is_bomb = random.random() < bomb_chance
            if is_2p:
                # Fair alternating left / right launches in 2P Split Dojo
                x = random.uniform(130, 560) if i % 2 == 0 else random.uniform(720, SCREEN_W - 130)
                vx = random.uniform(-110, 110)
            else:
                x = random.uniform(160, SCREEN_W - 160)
                vx = random.uniform(-190, 190)
                if x < 340:
                    vx = abs(vx)
                elif x > SCREEN_W - 340:
                    vx = -abs(vx)
            vy = random.uniform(-830, -650)
            if is_bomb:
                self.items.append({
                    "x": x, "y": SCREEN_H + 50, "vx": vx, "vy": vy,
                    "r": 42, "bomb": True, "kind": "bomb", "color": (244, 63, 94),
                    "pts": -40, "ang": 0.0, "vang": random.uniform(-150, 150),
                })
            else:
                kind, rad, col, pts = random.choice(self.FRUITS)
                self.items.append({
                    "x": x, "y": SCREEN_H + 50, "vx": vx, "vy": vy,
                    "r": rad, "bomb": False, "kind": kind, "color": col,
                    "pts": pts, "ang": random.uniform(0, 360), "vang": random.uniform(-210, 210),
                })

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        self.hurt_flash = max(0.0, self.hurt_flash - dt)
        if self.match_over:
            self.rematch_t -= dt
            if self.rematch_t <= 0 or (self.rematch_t < 3.6 and any(b.speed > 420 for b in blobs[:3])):
                self.reset()
            return

        is_2p = getattr(state, "play_mode", "1p") == "2p"
        if is_2p:
            self.duel_t -= dt
            if self.duel_t <= 0:
                self.match_over = True
                self.rematch_t = 5.5
                self.sound.play("goal")
                return

        left_b, right_b = split_player_blobs(blobs, SCREEN_W * 0.5)
        if is_2p:
            if left_b:
                self.blade_l.append((left_b[0].x, left_b[0].y, now))
            if right_b:
                self.blade_r.append((right_b[0].x, right_b[0].y, now))
        elif blobs:
            self.blade_l.append((blobs[0].x, blobs[0].y, now))
        self.blade_l = [p for p in self.blade_l if now - p[2] < 0.18][-14:]
        self.blade_r = [p for p in self.blade_r if now - p[2] < 0.18][-14:]

        # Escalate waves every 12 sliced fruits!
        new_wave = 1 + self.sliced_total // 12
        if new_wave > self.wave:
            self.wave = new_wave
            self.banner = f"WAVE {self.wave} — FASTER FRUIT!"
            self.banner_until = now + 1.8

        self.spawn_t -= dt
        if self.spawn_t <= 0 and len(self.items) < 9:
            self._spawn_wave(is_2p)
            self.spawn_t = max(0.72, 1.55 - self.wave * 0.11)

        alive = []
        sliced_this_frame = 0
        for it in self.items:
            it["x"] += it["vx"] * dt
            it["y"] += it["vy"] * dt
            it["vy"] += 560.0 * dt
            it["ang"] = (it["ang"] + it["vang"] * dt) % 360.0

            # Dropped fruit off bottom costs 1 life in 1P Classic Dojo!
            if it["y"] > SCREEN_H + 95 and it["vy"] > 0:
                if (not it["bomb"]) and (not is_2p):
                    self.lives -= 1
                    self.hurt_flash = 0.5
                    self.add_popup(max(120, min(SCREEN_W - 120, it["x"])), SCREEN_H - 90, "MISSED! -1 LIFE", (244, 63, 94), 0.9)
                    if self.lives <= 0:
                        self.match_over = True
                        self.rematch_t = 5.5
                        self.sound.play("bomb")
                continue

            hit_blob = None
            for b in blobs[:6]:
                if (it["x"] - b.x) ** 2 + (it["y"] - b.y) ** 2 <= (it["r"] + b.r * 0.72) ** 2:
                    hit_blob = b
                    break

            if hit_blob is not None:
                if it["bomb"]:
                    self.sound.play("bomb")
                    self.hurt_flash = 0.65
                    self.add_score(-40, now, (it["x"], it["y"]), (255, 80, 95), "BOMB! -40")
                    self.emit_burst(it["x"], it["y"], (255, 120, 40), 32, 460.0, 32.0, 120.0)
                    if is_2p:
                        if hit_blob.x < SCREEN_W * 0.5:
                            self.p1_score = max(0, self.p1_score - 40)
                        else:
                            self.p2_score = max(0, self.p2_score - 40)
                    else:
                        self.lives -= 1
                        if self.lives <= 0:
                            self.match_over = True
                            self.rematch_t = 5.5
                else:
                    sliced_this_frame += 1
                    self.sliced_total += 1
                    self.sound.play("slice")
                    if is_2p:
                        if hit_blob.x < SCREEN_W * 0.5:
                            self.p1_score += it["pts"]
                        else:
                            self.p2_score += it["pts"]
                    self.add_score(it["pts"], now, (it["x"], it["y"]), it["color"])
                    self.add_decal(it["x"], it["y"], it["color"], 115.0, 8.0)
                    self.emit_burst(it["x"], it["y"], it["color"], 18, 360.0, 20.0, 320.0)
                    for side, suffix in ((-1, "L"), (1, "R")):
                        self.halves.append({
                            "x": it["x"] + side * 14, "y": it["y"],
                            "vx": it["vx"] + side * random.uniform(140, 240),
                            "vy": it["vy"] - random.uniform(40, 110),
                            "ang": it["ang"], "vang": side * random.uniform(220, 380),
                            "tex": f"fruit_{it['kind']}_{suffix}", "sz": it["r"] * 2 + 6,
                        })
            else:
                alive.append(it)
        self.items = alive

        if sliced_this_frame >= 2:
            self.best_blitz = max(self.best_blitz, sliced_this_frame)
            self.add_score(25 * sliced_this_frame, now, (SCREEN_W * 0.5, 140), (255, 225, 60), f"{sliced_this_frame}x FRUIT BLITZ!")

        next_h = []
        for h in self.halves:
            h["x"] += h["vx"] * dt
            h["y"] += h["vy"] * dt
            h["vy"] += 640.0 * dt
            h["ang"] = (h["ang"] + h["vang"] * dt) % 360.0
            if h["y"] < SCREEN_H + 120:
                next_h.append(h)
        self.halves = next_h[-24:]

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        self.draw_decals()
        if self.hurt_flash > 0:
            self.gfx.draw_rect(0, 54, SCREEN_W, SCREEN_H - 54, (244, 30, 60, int(self.hurt_flash * 120)))

        is_2p = getattr(state, "play_mode", "1p") == "2p"
        if is_2p:
            self.gfx.draw_line((SCREEN_W * 0.5, 60), (SCREEN_W * 0.5, SCREEN_H), (255, 255, 255, 70))
            self.gfx.draw_text(f"P1: {self.p1_score}", 180, 72, "lg", (34, 211, 238), "center")
            self.gfx.draw_text(f"P2: {self.p2_score}", SCREEN_W - 180, 72, "lg", (244, 114, 182), "center")
            self.draw_timer_bar(SCREEN_W * 0.5 - 160, 86, 320, self.duel_t / 60.0, (251, 191, 36), f"2P DOJO DUEL  •  {int(math.ceil(self.duel_t))}s")
        else:
            self.draw_hearts(44, 82, self.lives, 3, (244, 63, 94))
            self.gfx.draw_text(f"WAVE {self.wave}  •  SLICED: {self.sliced_total}", SCREEN_W * 0.5, 72, "md", (255, 238, 175), "center")

        for h in self.halves:
            self.gfx.draw_tex(self.gfx.tex[h["tex"]], h["x"], h["y"], h["sz"], h["sz"], angle=h["ang"])
        for it in self.items:
            tkey = "bomb" if it["bomb"] else f"fruit_{it['kind']}"
            sz = it["r"] * 2 + 8
            self.gfx.draw_tex(self.gfx.tex["shadow"], it["x"] + 10, it["y"] + 14, sz, sz, alpha=90)
            self.gfx.draw_tex(self.gfx.tex[tkey], it["x"], it["y"], sz, sz, angle=it["ang"])

        glow = self.gfx.tex["glow_white"]
        for pts, col in ((self.blade_l, (180, 248, 255)), (self.blade_r, (255, 160, 220))):
            for i, (bx, by, ts) in enumerate(pts):
                frac = max(0.0, 1.0 - (now - ts) / 0.18)
                self.gfx.draw_tex(glow, bx, by, 44 * frac, 44 * frac, alpha=int(frac * 210), color=col)
                if i > 0:
                    px, py, _ = pts[i - 1]
                    self.gfx.draw_line((px, py), (bx, by), (255, 255, 255, int(frac * 240)))

        if now < self.banner_until and not self.match_over:
            self.gfx.draw_text(self.banner, SCREEN_W * 0.5, 122, "md", (255, 228, 75), "center")

        if self.match_over:
            if is_2p:
                title = "P1 SAMURAI WINS!" if self.p1_score > self.p2_score else ("P2 SAMURAI WINS!" if self.p2_score > self.p1_score else "SAMURAI DRAW!")
                stats = [("P1 Blue Score", str(self.p1_score)), ("P2 Pink Score", str(self.p2_score)), ("Total Fruits Sliced", str(self.sliced_total))]
            else:
                title = "DOJO GAME OVER!"
                stats = [("Final Score", str(self.score)), ("Fruits Sliced", str(self.sliced_total)), ("Highest Wave", str(self.wave)), ("Best Multi-Blitz", f"{self.best_blitz}x")]
            rank = "S" if self.sliced_total >= 45 else ("A" if self.sliced_total >= 25 else "B")
            self.draw_match_card(title, "Fruit Slice Dojo Summary", stats, (244, 63, 94), self.rematch_t, rank)
        self.draw_fx()


# ==============================================================================
# 2. BUG SPLAT! (Full 5-Wave Picnic Defense + Wave 5 Giant Queen Scarab Boss!)
# ==============================================================================

class BugSplatScene(BaseScene):
    id = "bug_splat"
    name = "Bug Splat!"
    category = "arcade"
    accent = (132, 204, 22)
    description = "Full 5-wave picnic defense with 5 Picnic Hearts & Wave 5 Giant Armored Queen Scarab Boss!"

    TYPES = [
        ("ladybug", 76, 130.0, (220, 38, 52), 15),
        ("beetle", 88, 165.0, (34, 197, 94), 20),
        ("cricket", 94, 215.0, (74, 222, 128), 25),
        ("spider", 88, 210.0, (168, 85, 247), 30),
        ("wasp", 80, 245.0, (250, 204, 21), 35),
    ]
    MAX_WAVES = 5

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("bug_garden", self._build_table_tex)
        self._start_game()

    def _build_table_tex(self):
        s = pygame.Surface((SCREEN_W, SCREEN_H))
        s.fill((160, 125, 88))
        return self.gfx.make_tex(s)

    def _start_game(self):
        self.bugs = []
        self.boss = None
        self.wave = 1
        self.wave_quota = 8
        self.wave_splats = 0
        self.total_splats = 0
        self.hearts = 5
        self.p1_splats = 0
        self.p2_splats = 0
        self.spawn_t = 0.35
        self.match_over = False
        self.victory = False
        self.rematch_t = 0.0
        self.banner = "WAVE 1 / 5 — DEFEND THE PICNIC!"
        self.banner_until = 0.0
        self._seed_bugs()

    def _seed_bugs(self):
        for _ in range(3):
            self._spawn_bug()

    def reset(self):
        super().reset()
        self._start_game()

    def _spawn_bug(self):
        pool = self.TYPES[:min(len(self.TYPES), self.wave + 1)]
        kind, sz, spd, col, pts = random.choice(pool)
        spd_mult = 1.0 + (self.wave - 1) * 0.12
        edge = random.randint(0, 3)
        if edge == 0: x, y, ang = -35.0, random.uniform(110, SCREEN_H - 70), random.uniform(-0.4, 0.4)
        elif edge == 1: x, y, ang = SCREEN_W + 35.0, random.uniform(110, SCREEN_H - 70), math.pi + random.uniform(-0.4, 0.4)
        elif edge == 2: x, y, ang = random.uniform(110, SCREEN_W - 110), 65.0, math.pi * 0.5 + random.uniform(-0.5, 0.5)
        else: x, y, ang = random.uniform(110, SCREEN_W - 110), SCREEN_H + 35.0, -math.pi * 0.5 + random.uniform(-0.5, 0.5)
        self.bugs.append({
            "x": x, "y": y, "ang": ang, "spd": spd * spd_mult * random.uniform(0.88, 1.15),
            "kind": kind, "sz": sz, "col": col, "pts": pts,
            "turn_t": random.uniform(0.35, 1.1), "wiggle": random.uniform(0, math.tau), "age": 0.0,
        })

    def _spawn_boss(self, now):
        self.boss = {
            "x": SCREEN_W * 0.5, "y": 170.0, "ang": math.pi * 0.5, "spd": 210.0,
            "hp": 8, "max_hp": 8, "hit_cd": 0.0, "wiggle": 0.0, "turn_t": 0.8,
        }
        self.banner = "BOSS WAVE 5 — GIANT QUEEN SCARAB!!"
        self.banner_until = now + 2.6
        self.sound.play("bomb")

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        if self.match_over:
            self.rematch_t -= dt
            if self.rematch_t <= 0 or (self.rematch_t < 3.6 and any(b.speed > 420 for b in blobs[:3])):
                self.reset()
            return

        self.spawn_t -= dt
        cap = 5 if self.boss else min(11, 6 + self.wave)
        if self.spawn_t <= 0 and len(self.bugs) < cap:
            self._spawn_bug()
            self.spawn_t = max(0.38, 0.85 - self.wave * 0.08)

        # Update Boss Queen Scarab in Wave 5!
        if self.boss is not None:
            bs = self.boss
            bs["hit_cd"] = max(0.0, bs["hit_cd"] - dt)
            bs["turn_t"] -= dt
            if bs["turn_t"] <= 0:
                bs["turn_t"] = random.uniform(0.45, 1.0)
                bs["ang"] = math.atan2(SCREEN_H * 0.5 - bs["y"], SCREEN_W * 0.5 - bs["x"]) + random.uniform(-1.1, 1.1)
            bs["wiggle"] += dt * 14.0
            bs["x"] = max(120.0, min(SCREEN_W - 120.0, bs["x"] + math.cos(bs["ang"]) * bs["spd"] * dt))
            bs["y"] = max(130.0, min(SCREEN_H - 110.0, bs["y"] + math.sin(bs["ang"]) * bs["spd"] * dt))
            if bs["hit_cd"] <= 0:
                for b in blobs[:6]:
                    if (bs["x"] - b.x) ** 2 + (bs["y"] - b.y) ** 2 <= (86.0 + b.r * 0.65) ** 2:
                        bs["hp"] -= 1
                        bs["hit_cd"] = 0.45
                        bs["spd"] = min(380.0, bs["spd"] + 25.0)
                        bs["ang"] += math.pi + random.uniform(-0.7, 0.7)
                        self.sound.play("bonk")
                        self.add_score(50, now, (bs["x"], bs["y"] - 40), (255, 224, 65), f"BOSS HIT! {bs['hp']} HP")
                        self.emit_burst(bs["x"], bs["y"], (52, 211, 153), 24, 380.0, 26.0, 80.0, "star")
                        if bs["hp"] <= 0:
                            self.boss = None
                            self.victory = True
                            self.match_over = True
                            self.rematch_t = 5.5
                            self.add_score(300, now, (SCREEN_W * 0.5, 260), (255, 225, 60), "QUEEN DEFEATED +300!")
                            self.sound.play("goal")
                        break

        alive = []
        for bug in self.bugs:
            bug["age"] += dt
            bug["turn_t"] -= dt
            if bug["turn_t"] <= 0:
                bug["turn_t"] = random.uniform(0.35, 1.1)
                bug["ang"] += random.uniform(-1.0, 1.0)
            bug["wiggle"] += dt * 16.0
            a = bug["ang"] + math.sin(bug["wiggle"]) * 0.12
            bug["x"] += math.cos(a) * bug["spd"] * dt
            bug["y"] += math.sin(a) * bug["spd"] * dt

            if bug["x"] < -85 or bug["x"] > SCREEN_W + 85 or bug["y"] < 25 or bug["y"] > SCREEN_H + 85:
                # Escaped bug after spending time on table steals 1 picnic heart!
                if bug["age"] > 2.2:
                    self.hearts -= 1
                    self.add_popup(SCREEN_W * 0.5, 130, "BUG ESCAPED! -1 HEART", (244, 63, 94), 0.9)
                    if self.hearts <= 0:
                        self.match_over = True
                        self.victory = False
                        self.rematch_t = 5.5
                        self.sound.play("bomb")
                continue

            hit_b = None
            for b in blobs[:6]:
                if (bug["x"] - b.x) ** 2 + (bug["y"] - b.y) ** 2 <= (bug["sz"] * 0.45 + b.r * 0.65) ** 2:
                    hit_b = b
                    break
            if hit_b is not None:
                self.sound.play("splat")
                self.total_splats += 1
                self.wave_splats += 1
                if hit_b.x < SCREEN_W * 0.5:
                    self.p1_splats += 1
                else:
                    self.p2_splats += 1
                self.add_score(bug["pts"], now, (bug["x"], bug["y"]), bug["col"], f"SPLAT +{bug['pts']}")
                self.add_decal(bug["x"], bug["y"], bug["col"], 96.0, 10.0)
                self.emit_burst(bug["x"], bug["y"], bug["col"], 14, 260.0, 18.0)
            else:
                alive.append(bug)
        self.bugs = alive

        # Advance waves!
        if self.wave < self.MAX_WAVES and self.wave_splats >= self.wave_quota:
            self.wave += 1
            self.wave_splats = 0
            self.wave_quota = 8 + self.wave * 2
            self.sound.play("goal")
            if self.wave == self.MAX_WAVES:
                self._spawn_boss(now)
            else:
                self.banner = f"WAVE {self.wave} / {self.MAX_WAVES} — FASTER SWARM!"
                self.banner_until = now + 2.0

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        self.draw_decals()
        if state.show_aura:
            self.gfx.draw_motion_aura(blobs, (52, 211, 153))

        self.draw_hearts(44, 82, self.hearts, 5, (132, 204, 22))
        is_2p = getattr(state, "play_mode", "1p") == "2p"
        prog = f"BOSS HP: {self.boss['hp']}/8" if self.boss else f"WAVE {self.wave}/{self.MAX_WAVES}  •  {self.wave_splats}/{self.wave_quota} SPLATS"
        if is_2p:
            prog += f"  •  P1: {self.p1_splats} | P2: {self.p2_splats}"
        self.gfx.draw_text(prog, SCREEN_W * 0.5, 72, "md", (245, 255, 210), "center")

        for bug in self.bugs:
            deg = math.degrees(bug["ang"]) + 90.0 + math.sin(bug["wiggle"]) * 7.0
            self.gfx.draw_tex(self.gfx.tex["shadow"], bug["x"] + 6, bug["y"] + 8, bug["sz"] * 0.8, bug["sz"] * 0.8, alpha=95)
            self.gfx.draw_tex(self.gfx.tex[f"bug_{bug['kind']}"], bug["x"], bug["y"], bug["sz"], bug["sz"], angle=deg)

        if self.boss is not None:
            bs = self.boss
            deg = math.degrees(bs["ang"]) + 90.0 + math.sin(bs["wiggle"]) * 5.0
            self.gfx.draw_tex(self.gfx.tex["glow_white"], bs["x"], bs["y"], 240, 240, alpha=140, color=(255, 215, 45))
            self.gfx.draw_tex(self.gfx.tex["shadow"], bs["x"] + 12, bs["y"] + 16, 175, 175, alpha=130)
            self.gfx.draw_tex(self.gfx.tex["bug_beetle"], bs["x"], bs["y"], 188, 188, angle=deg, color=(255, 225, 120))
            self.draw_timer_bar(bs["x"] - 80, bs["y"] - 108, 160, bs["hp"] / bs["max_hp"], (255, 215, 45), "QUEEN SCARAB")

        if now < self.banner_until and not self.match_over:
            self.gfx.draw_text(self.banner, SCREEN_W * 0.5, 118, "lg", (255, 232, 70), "center")

        if self.match_over:
            title = "PICNIC SAVED! VICTORY!" if self.victory else "PICNIC OVERRUN!"
            stats = [("Final Score", str(self.score)), ("Total Bugs Splatted", str(self.total_splats)), ("Wave Reached", f"{self.wave} / {self.MAX_WAVES}")]
            if is_2p:
                stats.append(("2P Split", f"P1: {self.p1_splats}  vs  P2: {self.p2_splats}"))
            rank = "S" if self.victory and self.hearts >= 4 else ("A" if self.victory else "B")
            self.draw_match_card(title, "Bug Splat 5-Wave Campaign", stats, (132, 204, 22) if self.victory else (244, 63, 94), self.rematch_t, rank)
        self.draw_fx()


# ==============================================================================
# 3. WHACK-A-MOLE CARNIVAL (Full 60-Second 3-Stage Championship + Golden Fever!)
# ==============================================================================

class WhackAMoleScene(BaseScene):
    id = "whack_a_mole"
    name = "Whack-a-Mole"
    category = "arcade"
    accent = (245, 158, 11)
    description = "Full 60-second Carnival Whack-a-Mole with 3 escalating speeds, Golden Fever & 2P Whack-Off!"

    ROUND_LEN = 60.0

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("whack_meadow", self._build_meadow_tex)
        self._start_game()

    def _build_meadow_tex(self):
        s = pygame.Surface((SCREEN_W, SCREEN_H))
        s.fill((62, 148, 66))
        return self.gfx.make_tex(s)

    def _start_game(self):
        self.holes = []
        for y in (285, 445, 600):
            for x in (300, 640, 980):
                self.holes.append({
                    "x": x, "y": y, "state": "idle", "kind": "normal",
                    "pop": 0.0, "hold_t": 0.0, "cd": random.uniform(0.5, 2.0),
                })
        self.time_left = self.ROUND_LEN
        self.whacks = 0
        self.gold_whacks = 0
        self.p1_pts = 0
        self.p2_pts = 0
        self.match_over = False
        self.rematch_t = 0.0

    def reset(self):
        super().reset()
        self._start_game()

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        if self.match_over:
            self.rematch_t -= dt
            if self.rematch_t <= 0 or (self.rematch_t < 3.6 and any(b.speed > 420 for b in blobs[:3])):
                self.reset()
            return

        self.time_left -= dt
        if self.time_left <= 0:
            self.match_over = True
            self.rematch_t = 5.5
            self.sound.play("goal")
            return

        fever = self.time_left <= 15.0
        lvl = 3 if fever else (2 if self.time_left <= 38.0 else 1)
        max_active = 5 if fever else (4 if lvl == 2 else 3)
        spd_mult = 1.45 if fever else (1.2 if lvl == 2 else 1.0)
        active_cnt = sum(1 for h in self.holes if h["state"] != "idle")

        for h in self.holes:
            if h["state"] == "idle":
                h["cd"] -= dt * spd_mult
                if h["cd"] <= 0 and active_cnt < max_active:
                    active_cnt += 1
                    r = random.random()
                    gold_p = 0.42 if fever else 0.20
                    h["kind"] = "gold" if r < gold_p else ("spiky" if r < gold_p + 0.16 else "normal")
                    h["state"] = "rising"
                    h["pop"] = 0.0
                    h["hold_t"] = (random.uniform(0.7, 1.25) if h["kind"] != "gold" else 0.72) / spd_mult
            elif h["state"] == "rising":
                h["pop"] = min(1.0, h["pop"] + dt * 4.8 * spd_mult)
                if h["pop"] >= 1.0:
                    h["state"] = "up"
            elif h["state"] == "up":
                h["hold_t"] -= dt
                if h["hold_t"] <= 0:
                    h["state"] = "falling"
            elif h["state"] == "falling":
                h["pop"] = max(0.0, h["pop"] - dt * 4.5)
                if h["pop"] <= 0.0:
                    h["state"] = "idle"
                    h["cd"] = random.uniform(0.7, 2.2) / spd_mult

            if h["state"] in ("rising", "up") and h["pop"] >= 0.45:
                mx, my = h["x"], h["y"] - 36 * h["pop"]
                for b in blobs[:6]:
                    if (mx - b.x) ** 2 + (my - b.y) ** 2 <= (54 + b.r * 0.65) ** 2:
                        h["state"] = "falling"
                        h["pop"] = 0.4
                        if h["kind"] == "spiky":
                            self.sound.play("bomb")
                            self.add_score(-30, now, (mx, my - 30), (244, 63, 94), "OUCH! -30")
                            self.emit_burst(mx, my, (244, 63, 94), 16, 300.0, 22.0)
                            if b.x < SCREEN_W * 0.5: self.p1_pts = max(0, self.p1_pts - 30)
                            else: self.p2_pts = max(0, self.p2_pts - 30)
                        elif h["kind"] == "gold":
                            self.whacks += 1
                            self.gold_whacks += 1
                            self.sound.play("goal")
                            self.add_score(50, now, (mx, my - 30), (255, 220, 45), "GOLDEN +50!")
                            self.emit_burst(mx, my - 10, (255, 225, 60), 18, 340.0, 28.0, 120.0, "star")
                            if b.x < SCREEN_W * 0.5: self.p1_pts += 50
                            else: self.p2_pts += 50
                        else:
                            self.whacks += 1
                            self.sound.play("bonk")
                            self.add_score(15, now, (mx, my - 30), (255, 240, 120), "BONK! +15")
                            self.emit_burst(mx, my - 10, (255, 220, 65), 10, 260.0, 24.0, 120.0, "star")
                            if b.x < SCREEN_W * 0.5: self.p1_pts += 15
                            else: self.p2_pts += 15
                        break

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        if state.show_aura:
            self.gfx.draw_motion_aura(blobs, (251, 191, 36))

        is_2p = getattr(state, "play_mode", "1p") == "2p"
        fever = self.time_left <= 15.0
        lbl = f"GOLDEN FEVER!  {int(math.ceil(self.time_left))}s" if fever else f"CARNIVAL TIME  •  {int(math.ceil(self.time_left))}s"
        self.draw_timer_bar(SCREEN_W * 0.5 - 210, 88, 420, self.time_left / self.ROUND_LEN, (255, 224, 55) if fever else (245, 158, 11), lbl)
        if is_2p:
            self.gfx.draw_text(f"P1: {self.p1_pts}", 165, 72, "lg", (34, 211, 238), "center")
            self.gfx.draw_text(f"P2: {self.p2_pts}", SCREEN_W - 165, 72, "lg", (244, 114, 182), "center")

        for h in self.holes:
            hx, hy = h["x"], h["y"]
            self.gfx.draw_tex(self.gfx.tex["burrow_back"], hx, hy, 162, 74)
            if h["pop"] > 0.02:
                tex = self.gfx.tex[f"mole_{h['kind']}"]
                vis_h = max(4, int(tex.height * h["pop"]))
                dst_y = int(hy + 6 - vis_h)
                tex.alpha = 255
                tex.color = (255, 255, 255)
                tex.draw(srcrect=(0, 0, tex.width, vis_h), dstrect=(int(hx - tex.width // 2), dst_y, tex.width, vis_h))
            self.gfx.draw_tex(self.gfx.tex["burrow_lip"], hx, hy + 18, 172, 42)

        if self.match_over:
            title = ("P1 WINS WHACK-OFF!" if self.p1_pts > self.p2_pts else ("P2 WINS WHACK-OFF!" if self.p2_pts > self.p1_pts else "TIE WHACK-OFF!")) if is_2p else "TIME'S UP! CARNIVAL RESULTS"
            stats = [("Final Score", str(self.score)), ("Moles Whacked", str(self.whacks)), ("Golden Crown Moles", str(self.gold_whacks))]
            if is_2p:
                stats = [("P1 Left Score", str(self.p1_pts)), ("P2 Right Score", str(self.p2_pts)), ("Total Moles Whacked", str(self.whacks))]
            rank = "S" if self.whacks >= 32 else ("A" if self.whacks >= 20 else "B")
            self.draw_match_card(title, "60-Second Whack-a-Mole Championship", stats, (245, 158, 11), self.rematch_t, rank)
        self.draw_fx()


# ==============================================================================
# 4. CRYSTAL PIANO JAM (Interactive Follow-the-Stars Melody Companion + Free Jam!)
# ==============================================================================

class PianoJamScene(BaseScene):
    id = "piano_jam"
    name = "Crystal Piano Jam"
    category = "music_art"
    accent = (168, 85, 247)
    uses_score = False
    description = "Play 8 glowing crystal chime bars freely OR follow the twinkling star melody guide!"

    NOTES = ["C5", "D5", "E5", "G5", "A5", "C6", "D6", "E6"]
    COLORS = [
        (244, 63, 94), (251, 146, 60), (251, 191, 36), (52, 211, 153),
        (34, 211, 238), (59, 130, 246), (139, 92, 246), (236, 72, 153),
    ]
    MELODY = [0, 2, 3, 5, 4, 3, 2, 1, 0, 2, 4, 5, 7, 5, 4, 3]

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self._build_bg()
        self.energy = [0.0] * 8
        self.cd = [0.0] * 8
        self.melody_idx = 0
        self.melody_streak = 0

    def _build_bg(self):
        s = pygame.Surface((SCREEN_W, SCREEN_H))
        for y in range(0, SCREEN_H, 4):
            t = y / SCREEN_H
            pygame.draw.rect(s, (int(8 + 10 * t), int(10 + 8 * t), int(24 + 14 * (1 - t))), (0, y, SCREEN_W, 4))
        return self.gfx.make_tex(s)

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        bar_w = SCREEN_W / 8.0
        for i in range(8):
            self.energy[i] = max(0.0, self.energy[i] - dt * 1.65)
            self.cd[i] = max(0.0, self.cd[i] - dt)
        want_note = self.MELODY[self.melody_idx % len(self.MELODY)]
        for b in blobs[:6]:
            idx = max(0, min(7, int(b.x / bar_w)))
            if self.cd[idx] <= 0.0:
                self.energy[idx] = 1.0
                self.cd[idx] = 0.24
                self.sound.play_chime(idx)
                cx = (idx + 0.5) * bar_w
                self.emit_burst(cx, b.y, self.COLORS[idx], 10, 240.0, 24.0, -90.0)
                if idx == want_note:
                    self.melody_idx += 1
                    self.melody_streak += 1
                    self.emit_burst(cx, 175.0, (255, 232, 85), 14, 300.0, 26.0, -60.0, "star")

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        bar_w = SCREEN_W / 8.0
        glow = self.gfx.tex["glow_white"]
        want_note = self.MELODY[self.melody_idx % len(self.MELODY)]
        for i in range(8):
            x = int(i * bar_w) + 10
            w = int(bar_w) - 20
            e = self.energy[i]
            r, g, b = self.COLORS[i]
            is_next = i == want_note
            self.gfx.draw_rect(x, 76, w, SCREEN_H - 104, (r, g, b, int(38 + e * 145 + (28 if is_next else 0))))
            self.gfx.draw_rect_outline(x, 76, w, SCREEN_H - 104, (255, 255, 255, 240) if is_next else (r, g, b, int(130 + e * 125)))
            if e > 0.05:
                self.gfx.draw_tex(glow, x + w * 0.5, SCREEN_H * 0.5, w * 1.8, 340 * e + 80, alpha=int(e * 175), color=(r, g, b))
            if is_next:
                star_y = 175 + math.sin(now * 6.0) * 14
                self.gfx.draw_tex(glow, x + w * 0.5, star_y, 92, 92, alpha=170, color=(255, 232, 90))
                self.gfx.draw_tex(self.gfx.tex["star"], x + w * 0.5, star_y, 52, 52, angle=(now * 90) % 360)
            self.gfx.draw_text(self.NOTES[i], x + w * 0.5, SCREEN_H - 68, "lg", (255, 255, 255), "center")
        self.gfx.draw_text(f"FREE JAM OR FOLLOW THE STAR MELODY  •  MELODY STREAK: {self.melody_streak}",
                           SCREEN_W * 0.5, 92, "sm", (235, 225, 255), "center")
        self.draw_fx()


# ==============================================================================
# 5. SYNTHWAVE BEAT SLASH (Full 60-Second 4-Section Rhythm Song Track + 2P Duel!)
# ==============================================================================

class SynthBeatSlashScene(BaseScene):
    id = "beat_slash"
    name = "Synthwave Beat Slash"
    category = "arcade"
    accent = (236, 72, 153)
    description = "Full 60-second 4-section rhythm track with choreographed patterns, Accuracy % & 2P Stereo Duel!"

    LANES = [
        (330.0, 285.0, (34, 211, 238)),
        (330.0, 505.0, (34, 211, 238)),
        (950.0, 285.0, (244, 63, 140)),
        (950.0, 505.0, (244, 63, 140)),
    ]
    DIRS = [("UP", (0.0, -1.0)), ("DOWN", (0.0, 1.0)), ("LEFT", (-1.0, 0.0)), ("RIGHT", (1.0, 0.0))]
    # Choreographed stereo rhythm sequence: (lane_idx, dir_idx, chime_note)
    CHART = [
        (0, 0, 0), (2, 0, 2), (1, 1, 3), (3, 1, 5),
        (0, 3, 4), (2, 2, 3), (1, 0, 2), (3, 0, 0),
        (0, 1, 2), (3, 1, 4), (2, 3, 5), (1, 2, 7),
        (0, 0, 5), (2, 0, 4), (1, 3, 3), (3, 2, 2),
    ]
    SONG_LEN = 60.0

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("synth_tunnel")
        self._start_song()

    def _start_song(self):
        self.cubes = []
        self.song_t = 0.0
        self.beat_t = 0.5
        self.beat_idx = 0
        self.pulse = 0.0
        self.energy = 100.0
        self.perfects = 0
        self.goods = 0
        self.misses = 0
        self.max_combo = 0
        self.p1_pts = 0
        self.p2_pts = 0
        self.match_over = False
        self.rematch_t = 0.0

    def reset(self):
        super().reset()
        self._start_song()

    def _section_info(self):
        if self.song_t < 14.0:
            return "INTRO", 0.80, 0.56
        if self.song_t < 32.0:
            return "SYNTH GROOVE", 0.66, 0.65
        if self.song_t < 48.0:
            return "HYPER DROP!", 0.52, 0.76
        return "FINALE!", 0.58, 0.72

    def _spawn_cube(self, is_2p: bool):
        lane_i, dir_i, note = self.CHART[self.beat_idx % len(self.CHART)]
        tx, ty, col = self.LANES[lane_i]
        dname, dvec = self.DIRS[dir_i]
        self.cubes.append({
            "tx": tx, "ty": ty, "col": col, "dir": dname, "vec": dvec,
            "z": 0.08, "note": note, "side": 1 if lane_i < 2 else 2,
        })
        if is_2p and self.beat_idx % 2 == 0:
            # Mirror beat cleanly onto opposite side in 2P Stereo Duel!
            opp = (lane_i + 2) % 4
            ox, oy, ocol = self.LANES[opp]
            self.cubes.append({
                "tx": ox, "ty": oy, "col": ocol, "dir": dname, "vec": dvec,
                "z": 0.08, "note": (note + 2) % 8, "side": 1 if opp < 2 else 2,
            })
        self.beat_idx += 1

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        if self.match_over:
            self.rematch_t -= dt
            if self.rematch_t <= 0 or (self.rematch_t < 3.6 and any(b.speed > 420 for b in blobs[:3])):
                self.reset()
            return

        is_2p = getattr(state, "play_mode", "1p") == "2p"
        self.song_t += dt
        if self.song_t >= self.SONG_LEN:
            self.match_over = True
            self.rematch_t = 5.5
            self.sound.play("goal")
            return

        _, beat_gap, z_spd = self._section_info()
        self.pulse = max(0.0, self.pulse - dt * 2.8)
        self.beat_t -= dt
        if self.beat_t <= 0 and self.song_t < self.SONG_LEN - 2.0:
            self._spawn_cube(is_2p)
            self.beat_t = beat_gap
            self.pulse = 1.0

        vx_c, vy_c = SCREEN_W * 0.5, 345.0
        alive = []
        for c in self.cubes:
            c["z"] += dt * z_spd
            persp = c["z"] ** 1.45
            cx = vx_c + (c["tx"] - vx_c) * persp
            cy = vy_c + (c["ty"] - vy_c) * persp
            sz = 24.0 + persp * 110.0

            if c["z"] > 1.26:
                self.misses += 1
                self.combo = 0
                self.energy = max(0.0, self.energy - 8.0)
                continue

            hit = False
            if 0.62 <= c["z"] <= 1.22:
                for b in blobs[:6]:
                    if (cx - b.x) ** 2 + (cy - b.y) ** 2 <= (sz * 0.62 + b.r * 0.65) ** 2:
                        fx, fy = sample_flow_at(flow, cx, cy, 70.0)
                        mvx, mvy = b.vx * 0.65 + fx * 0.35, b.vy * 0.65 + fy * 0.35
                        mag = math.hypot(mvx, mvy)
                        align = (mvx * c["vec"][0] + mvy * c["vec"][1]) / max(1.0, mag)
                        self.sound.play_chime(c["note"])
                        self.energy = min(100.0, self.energy + 4.5)
                        if align > 0.30 or mag < 80:
                            self.perfects += 1
                            pts = 50
                            self.add_score(pts, now, (cx, cy - 20), (255, 228, 70), "PERFECT +50!")
                            self.emit_burst(cx, cy, c["col"], 22, 420.0, 26.0, 40.0, "star")
                        else:
                            self.goods += 1
                            pts = 25
                            self.add_score(pts, now, (cx, cy - 20), c["col"], "SLASH +25")
                            self.emit_burst(cx, cy, c["col"], 12, 300.0, 20.0)
                        self.max_combo = max(self.max_combo, self.combo)
                        if c["side"] == 1: self.p1_pts += pts
                        else: self.p2_pts += pts
                        hit = True
                        break
            if not hit:
                alive.append(c)
        self.cubes = alive

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        glow = self.gfx.tex["glow_white"]
        ring = self.gfx.tex["aura_ring"]
        is_2p = getattr(state, "play_mode", "1p") == "2p"

        sec_name, _, _ = self._section_info()
        self.draw_timer_bar(SCREEN_W * 0.5 - 210, 86, 420, self.song_t / self.SONG_LEN, (236, 72, 153), f"{sec_name}  •  {int(max(0, self.SONG_LEN - self.song_t))}s LEFT")
        if is_2p:
            self.gfx.draw_text(f"P1 CYAN: {self.p1_pts}", 180, 74, "md", (34, 211, 238), "center")
            self.gfx.draw_text(f"P2 PINK: {self.p2_pts}", SCREEN_W - 180, 74, "md", (244, 63, 140), "center")
        else:
            self.draw_timer_bar(44, 86, 200, self.energy / 100.0, (52, 211, 153), f"SHIELD {int(self.energy)}%")

        for tx, ty, col in self.LANES:
            a = int(90 + self.pulse * 65)
            self.gfx.draw_rect_outline(tx - 66, ty - 66, 132, 132, (*col, a))
            self.gfx.draw_tex(glow, tx, ty, 120, 120, alpha=int(24 + self.pulse * 32), color=col)

        if state.show_aura:
            self.gfx.draw_motion_aura(blobs, (236, 72, 153))

        vx_c, vy_c = SCREEN_W * 0.5, 345.0
        for c in sorted(self.cubes, key=lambda it: it["z"]):
            persp = c["z"] ** 1.45
            cx = vx_c + (c["tx"] - vx_c) * persp
            cy = vy_c + (c["ty"] - vy_c) * persp
            sz = 24.0 + persp * 110.0
            in_zone = 0.65 <= c["z"] <= 1.18
            alpha = int(min(255, 85 + persp * 170))
            col = c["col"]
            self.gfx.draw_tex(glow, cx, cy, sz * 2.1, sz * 2.1, alpha=int(alpha * (0.78 if in_zone else 0.45)), color=col)
            self.gfx.draw_rect(cx - sz * 0.5, cy - sz * 0.5, sz, sz, (*col, min(255, alpha)))
            self.gfx.draw_rect(cx - sz * 0.41, cy - sz * 0.41, sz * 0.82, sz * 0.82, (16, 20, 42, min(245, alpha)))
            self.gfx.draw_rect_outline(cx - sz * 0.5, cy - sz * 0.5, sz, sz, (255, 255, 255, alpha))
            if sz > 44:
                self.gfx.draw_text(c["dir"], cx, cy - 14, "md" if sz > 78 else "sm", (255, 255, 255), "center")
            if in_zone:
                self.gfx.draw_tex(ring, cx, cy, sz * 1.48, sz * 1.48, alpha=190, color=(255, 255, 255))

        if self.match_over:
            tot = max(1, self.perfects + self.goods + self.misses)
            acc = int(100.0 * (self.perfects + self.goods) / tot)
            title = ("P1 CYAN WINS!" if self.p1_pts > self.p2_pts else ("P2 PINK WINS!" if self.p2_pts > self.p1_pts else "RHYTHM TIE!")) if is_2p else "TRACK COMPLETE!"
            stats = [("Score / Accuracy", f"{self.score} ({acc}%)"), ("Perfect / Good / Miss", f"{self.perfects} / {self.goods} / {self.misses}"), ("Max Combo", f"{self.max_combo}x")]
            if is_2p:
                stats = [("P1 Cyan Score", str(self.p1_pts)), ("P2 Pink Score", str(self.p2_pts)), ("Track Accuracy", f"{acc}%")]
            rank = "S" if acc >= 88 else ("A" if acc >= 70 else "B")
            self.draw_match_card(title, "Synthwave Beat Slash Results", stats, (236, 72, 153), self.rematch_t, rank)
        self.draw_fx()


# ==============================================================================
# 6. LASER HEIST VAULT (Full 5-Floor Mission Heist + Master Diamond Escape!)
# ==============================================================================

class LaserHeistScene(BaseScene):
    id = "laser_heist"
    name = "Laser Heist Vault"
    category = "arcade"
    accent = (244, 63, 94)
    description = "Full 5-floor museum heist! Dodge escalating security lasers (3 strikes = Busted!) to steal the Master Diamond!"

    MAX_FLOORS = 5

    def __init__(self, gfx, sound):
        super().__init__(gfx, sound)
        self.bg_tex = self.gfx.load_bg("museum_vault")
        self._start_heist()

    def _start_heist(self):
        self.floor = 1
        self.nodes_done = 0
        self.nodes_need = 3
        self.total_cracked = 0
        self.strikes_left = 3
        self.alarm_t = 0.0
        self.alarm_cd = 0.0
        self.match_over = False
        self.escaped = False
        self.rematch_t = 0.0
        self.banner = "FLOOR 1: MUSEUM LOBBY — CRACK 3 LOCKS!"
        self.banner_until = 0.0
        self._setup_floor()

    def _setup_floor(self):
        spd_m = 1.0 + (self.floor - 1) * 0.22
        self.lasers = [
            {"x1": 140.0, "y1": 120.0, "ang": 0.4, "spd": 0.48 * spd_m, "span": 0.9, "base": 0.55},
            {"x1": SCREEN_W - 140.0, "y1": 120.0, "ang": 2.4, "spd": -0.58 * spd_m, "span": 0.85, "base": 2.55},
            {"x1": SCREEN_W * 0.5, "y1": 74.0, "ang": 1.57, "spd": 0.72 * spd_m, "span": 0.65, "base": 1.57},
        ]
        if self.floor >= 3:
            self.lasers.append({"x1": 420.0, "y1": 74.0, "ang": 1.4, "spd": -0.64 * spd_m, "span": 0.55, "base": 1.4})
        if self.floor >= 5:
            self.lasers.append({"x1": SCREEN_W - 420.0, "y1": 74.0, "ang": 1.7, "spd": 0.68 * spd_m, "span": 0.55, "base": 1.7})
        self.nodes_done = 0
        self.nodes_need = 2 + self.floor
        self._spawn_node()

    def _spawn_node(self):
        self.node = {"x": random.uniform(190, SCREEN_W - 190), "y": random.uniform(220, SCREEN_H - 130), "prog": 0.0}

    def reset(self):
        super().reset()
        self._start_heist()

    @staticmethod
    def _pt_seg_dist(px, py, x1, y1, x2, y2):
        dx, dy = x2 - x1, y2 - y1
        l2 = dx * dx + dy * dy
        if l2 < 1.0:
            return math.hypot(px - x1, py - y1)
        t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
        return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))

    def update(self, dt, now, blobs, flow, state):
        self.update_fx(dt, now)
        if dt <= 0:
            return
        self.alarm_t = max(0.0, self.alarm_t - dt)
        self.alarm_cd = max(0.0, self.alarm_cd - dt)
        if self.match_over:
            self.rematch_t -= dt
            if self.rematch_t <= 0 or (self.rematch_t < 3.6 and any(b.speed > 420 for b in blobs[:3])):
                self.reset()
            return

        active_beams = []
        for idx, ls in enumerate(self.lasers):
            ang = ls["base"] + math.sin(now * ls["spd"] + idx * 1.7) * ls["span"]
            ls["ang"] = ang
            active_beams.append((ls["x1"], ls["y1"], ls["x1"] + math.cos(ang) * 1450.0, ls["y1"] + math.sin(ang) * 1450.0))

        tripped = False
        if self.alarm_cd <= 0.0:
            for b in blobs[:5]:
                for x1, y1, x2, y2 in active_beams:
                    if self._pt_seg_dist(b.x, b.y, x1, y1, x2, y2) < 28.0:
                        tripped = True
                        break
                if tripped:
                    break
        if tripped:
            self.alarm_t = 0.65
            self.alarm_cd = 1.2
            self.strikes_left -= 1
            self.sound.play("bomb")
            self.add_score(-25, now, (SCREEN_W * 0.5, 160), (244, 63, 94), f"ALARM TRIPPED! ({self.strikes_left} LEFT)")
            if self.strikes_left <= 0:
                self.match_over = True
                self.escaped = False
                self.rematch_t = 5.5
                return

        nd = self.node
        touching = any((nd["x"] - b.x) ** 2 + (nd["y"] - b.y) ** 2 <= (56 + b.r * 0.65) ** 2 for b in blobs[:6])
        if touching and self.alarm_t <= 0.05:
            nd["prog"] = min(1.0, nd["prog"] + dt * 2.6)
            if nd["prog"] >= 1.0:
                self.nodes_done += 1
                self.total_cracked += 1
                pts = 100 * self.floor
                self.sound.play("goal")
                self.add_score(pts, now, (nd["x"], nd["y"] - 25), (34, 211, 238), f"LOCK CRACKED +{pts}!")
                self.emit_burst(nd["x"], nd["y"], (34, 211, 238), 26, 380.0, 26.0, 0.0, "star")
                if self.nodes_done >= self.nodes_need:
                    if self.floor >= self.MAX_FLOORS:
                        self.match_over = True
                        self.escaped = True
                        self.rematch_t = 5.8
                        self.add_score(500, now, (SCREEN_W * 0.5, 250), (255, 224, 65), "MASTER DIAMOND STOLEN +500!")
                    else:
                        self.floor += 1
                        self._setup_floor()
                        self.banner = f"FLOOR {self.floor} / {self.MAX_FLOORS} — MORE LASERS ACTIVATED!"
                        self.banner_until = now + 2.2
                else:
                    self._spawn_node()
        else:
            nd["prog"] = max(0.0, nd["prog"] - dt * 0.9)

    def draw(self, now, blobs, mirror_rgb, state):
        self.draw_bg_with_mirror(self.bg_tex, mirror_rgb, state.view_mode, state.mirror_alpha)
        glow = self.gfx.tex["glow_white"]
        ring = self.gfx.tex["aura_ring"]

        if self.alarm_t > 0:
            self.gfx.draw_rect(0, 54, SCREEN_W, SCREEN_H - 54, (244, 20, 48, int(self.alarm_t * 130)))

        self.draw_hearts(44, 82, self.strikes_left, 3, (244, 63, 94))
        self.gfx.draw_text(
            f"FLOOR {self.floor} / {self.MAX_FLOORS}  •  LOCKS CRACKED: {self.nodes_done} / {self.nodes_need}",
            SCREEN_W * 0.5, 72, "md", (180, 245, 255), "center",
        )

        nd = self.node
        pulse = 1.0 + 0.12 * math.sin(now * 6.0)
        col = (255, 224, 65) if (self.floor == self.MAX_FLOORS and self.nodes_done == self.nodes_need - 1) else (34, 211, 238)
        self.gfx.draw_tex(glow, nd["x"], nd["y"], 145 * pulse, 145 * pulse, alpha=145, color=col)
        self.gfx.draw_tex(ring, nd["x"], nd["y"], 96 * pulse, 96 * pulse, alpha=235, color=col)
        if nd["prog"] > 0.02:
            self.gfx.draw_tex(ring, nd["x"], nd["y"], 96 * (1.0 - nd["prog"] * 0.65), 96 * (1.0 - nd["prog"] * 0.65), alpha=255, color=(52, 211, 153))
        self.gfx.draw_text("DIAMOND" if col == (255, 224, 65) else "CRACK", nd["x"], nd["y"] - 10, "sm", (255, 255, 255), "center")

        for ls in self.lasers:
            x1, y1 = ls["x1"], ls["y1"]
            x2 = x1 + math.cos(ls["ang"]) * 1450.0
            y2 = y1 + math.sin(ls["ang"]) * 1450.0
            self.gfx.draw_tex(glow, x1, y1, 44, 44, alpha=220, color=(255, 35, 65))
            for off in (-3, -2, -1, 0, 1, 2, 3):
                a = 255 if off == 0 else (180 if abs(off) == 1 else 80)
                c = (255, 235, 240, a) if off == 0 else (255, 28, 62, a)
                self.gfx.draw_line((x1 + off, y1), (x2 + off, y2), c)

        if state.show_aura:
            self.gfx.draw_motion_aura(blobs, (52, 211, 153))
        if now < self.banner_until and not self.match_over:
            self.gfx.draw_text(self.banner, SCREEN_W * 0.5, 118, "md", (255, 228, 75), "center")
        if self.match_over:
            title = "MASTER HEIST ESCAPE!!" if self.escaped else "SECURITY BUSTED!"
            stats = [("Total Loot Score", str(self.score)), ("Floors Cleared", f"{self.floor if self.escaped else self.floor - 1} / {self.MAX_FLOORS}"), ("Vault Locks Cracked", str(self.total_cracked))]
            rank = "S" if self.escaped and self.strikes_left == 3 else ("A" if self.escaped else "C")
            self.draw_match_card(title, "5-Floor Museum Vault Mission", stats, (52, 211, 153) if self.escaped else (244, 63, 94), self.rematch_t, rank)
        self.draw_fx()
