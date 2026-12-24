"""The Earth as a globe, as a map to walk on, as a quiz and as postcards."""

import json
import math

import cv2
import numpy as np

from ..engine.render import GLOBE_EYE, Texture
from ..gfx import ASSETS_DIR
from ..stage import GOLD, TAU, Game, H, Scene, W, bounce, clamp, ease

WORLD = ASSETS_DIR / "world"
# Postcard, landmark, place, one fact, and where its pin stands. Pins in
# Europe keep some distance, so that each of them can be touched.
CARDS = (
    ("paris", "Eiffel Tower", "Paris, France", "It grows a few inches taller on hot summer days.", -1.0, 46.5),
    ("rome", "Colosseum", "Rome, Italy", "About 50,000 people could watch a show here.", 14.0, 40.5),
    ("germany", "Neuschwanstein", "Bavaria, Germany", "A real castle that looks like a fairy tale.", 14.0, 53.0),
    ("antarctica", "Icebergs", "Antarctica", "The coldest place on Earth. Penguins love it.", -62.0, -73.0),
    ("japan", "Mount Fuji", "Honshu, Japan", "Japan's highest mountain is a volcano.", 138.7, 35.4),
    ("mexico", "Chichen Itza", "Yucatan, Mexico", "The pyramid has 365 steps, one for each day.", -92.0, 19.5),
    ("brazil", "Sugarloaf Mountain", "Rio de Janeiro, Brazil", "A cable car takes you to the top of the rock.", -43.2, -22.9),
    ("iceland", "Kirkjufell", "Iceland", "In winter, green lights dance in the night sky.", -21.0, 65.0),
    ("egypt", "Pyramids of Giza", "Giza, Egypt", "The Great Pyramid is about 4,500 years old.", 31.1, 29.0),
    ("australia", "Sydney Opera House", "Sydney, Australia", "Its roof has more than one million tiles.", 149.5, -33.0),
    ("kenya", "Kilimanjaro", "Amboseli, Kenya", "Elephants roam below Africa's highest mountain.", 37.4, -2.6),
    ("usa", "Statue of Liberty", "New York, United States", "The statue was a gift from France.", -76.0, 41.0),
)


def load_countries():
    return json.loads((WORLD / "countries.json").read_text(encoding="utf-8"))


def short(country):
    """Name that fits on a label."""
    return {"Russian Federation": "Russia", "Democratic Republic of the Congo": "DR Congo", "Central African Republic": "Central Africa",
            "Republic of Korea": "South Korea", "Dem. Rep. Korea": "North Korea", "Lao PDR": "Laos"}.get(country["name"], country["name"])


_EARTH = """
precision mediump float; varying vec2 uv; varying vec3 normal;
uniform sampler2D t0; uniform sampler2D t1; uniform sampler2D t2;
uniform float u_pick; uniform float u_glow; uniform float u_drift;
void main() {
  vec3 n = normalize(normal); vec3 sun = vec3(-0.52, 0.42, 0.744);
  vec4 ground = texture2D(t0, uv);  // alpha holds the lights at night
  vec3 c = ground.rgb;
  float id = texture2D(t1, uv).r * 255.0;
  float chosen = (1.0 - step(0.5, abs(id - u_pick))) * step(0.5, id);
  c = mix(c, vec3(1.0, 0.80, 0.22) * (0.6 + 0.5 * dot(c, vec3(0.4))), chosen * u_glow);
  float light = dot(n, sun);
  float day = smoothstep(-0.12, 0.30, light);
  float sea = smoothstep(0.02, 0.30, c.b - c.r) * (1.0 - chosen);
  float glint = pow(max(0.0, reflect(-sun, n).z), 18.0) * sea;
  float cover = texture2D(t2, uv + vec2(u_drift, 0.0)).r;
  float shade = texture2D(t2, uv + vec2(u_drift + 0.006, -0.008)).r;
  c *= 1.0 - 0.30 * shade * (1.0 - chosen);
  c = c * (0.42 + 0.78 * max(light, 0.0)) + glint * vec3(0.50, 0.55, 0.45);
  c = mix(c, vec3(1.0) * (0.55 + 0.55 * max(light, 0.0)), cover * 0.82 * (1.0 - 0.7 * chosen * u_glow));
  vec3 dark = ground.rgb * vec3(0.10, 0.13, 0.26) + ground.a * vec3(1.35, 0.92, 0.42) * (1.0 - 0.6 * cover);
  c = mix(dark + chosen * u_glow * vec3(0.5, 0.36, 0.06), c, day);
  float rim = pow(1.0 - max(n.z, 0.0), 2.6);
  c += rim * vec3(0.30, 0.62, 1.0) * (0.25 + 0.75 * day);
  gl_FragColor = vec4(c, 1.0);
}
"""


class PlanetEarth(Scene):
    id, name, category = "planet_earth", "Planet Earth", "world"
    camera = "front"
    hint = "Swipe to spin the globe, touch a landmark to visit it"
    description = "A globe of the whole Earth. Spin it with a swipe, pause on a country to learn its name, open postcards from twelve landmarks."
    accent = (110, 196, 255)
    music = "space"

    def build(self):
        g = self.gfx
        self.sky = g.backdrop("galaxy", 0.5)
        day, night = cv2.imread(str(WORLD / "globe_day.jpg")), cv2.imread(str(WORLD / "globe_night.jpg"), cv2.IMREAD_GRAYSCALE)
        both = cv2.cvtColor(day, cv2.COLOR_BGR2RGBA)
        cv2.insertChannel(cv2.resize(night, both.shape[1::-1]), both, 3)
        self.maps = (Texture.from_array(self.ren, both, mipmap=True), g.image("world/globe_ids.png", smooth=False),
                     g.image("world/clouds.jpg", repeat=True))
        self.ids = cv2.imread(str(WORLD / "globe_ids.png"), cv2.IMREAD_GRAYSCALE)
        self.shader = self.ren.globe_shader(_EARTH)
        self.models = g.sheet("landmarks")
        self.countries = {c["id"]: c for c in load_countries()}
        self.lon, self.lat = 10.0, 18.0
        self.turn = np.array([14.0, 0.0])  # degrees per second
        self.pick, self.glow, self.dwell, self.candidate = 0, 0.0, 0.0, 0
        self.card, self.card_age, self.closing = None, 0.0, False
        self.picture = None
        self.slide = 0.0
        self.halo = self._halo()
        turn = np.linspace(0, TAU, 49)
        rim = np.stack((np.cos(turn), np.sin(turn)), 1)
        inner, outer = rim * 0.97, rim * 1.4  # the first is hidden by the edge of the globe
        self.ring = np.concatenate((np.stack((inner[:-1], outer[:-1], outer[1:]), 1), np.stack((inner[:-1], outer[1:], inner[1:]), 1)))
        self.stars = np.stack((self.random(0, W, 130), self.random(0, H, 130), self.random(5, 17, 130), self.random(0, TAU, 130)))
        self.held = np.zeros(len(CARDS))
        lon, lat = np.radians([c[4] for c in CARDS]), np.radians([c[5] for c in CARDS])
        self.sights = np.stack((np.cos(lat) * np.sin(lon), np.sin(lat), np.cos(lat) * np.cos(lon)))
        self.hands = False, np.zeros(2)
        self._place()

    def _hands(self, f):
        """Whether somebody touches the globe, and where the hands are going."""
        y, x = np.nonzero(f.occupied > 0.4)
        on = np.hypot(x * 8 + 4 - self.cx, y * 8 + 4 - self.cy) < self.radius * 1.12
        count = np.count_nonzero(on)
        return count > 0, f.flow[y[on], x[on]].mean(0) if count > 3 else np.zeros(2)

    def _halo(self):
        y, x = np.mgrid[-1.4:1.4:256j, -1.4:1.4:256j]
        r = np.hypot(x, y)
        side = np.clip(0.62 - 0.4 * x - 0.32 * y, 0.15, 1.2)
        a = np.where(r > 1.0, np.exp(-(r - 1.0) * 11), 1.0) * np.clip((1.38 - r) * 8, 0, 1) * side
        return Texture.from_array(self.ren, (np.dstack((a * 0.32, a * 0.66, a, a * 0)) * 235).clip(0, 255).astype(np.uint8))

    def _place(self):
        move = float(ease(self.slide))
        self.cx, self.cy = W / 2 - 330 * move, H / 2 + 6
        self.radius = 322 - 62 * move
        a, p = math.radians(self.lon), math.radians(self.lat)
        self.rotation = np.array(((math.cos(a), 0, -math.sin(a)), (-math.sin(p) * math.sin(a), math.cos(p), -math.sin(p) * math.cos(a)),
                                  (math.cos(p) * math.sin(a), math.sin(p), math.cos(p) * math.cos(a))))

    def sights_at(self, lift=1.0):
        """Screen places of the landmarks, and how much they face the viewer."""
        v = self.rotation @ self.sights * lift
        zoom = GLOBE_EYE / (GLOBE_EYE - v[2])
        return self.cx + v[0] * zoom * self.radius, self.cy - v[1] * zoom * self.radius, v[2]

    def locate(self, x, y):
        """Longitude and latitude under a screen point, or None beside the globe."""
        sx, sy = (x - self.cx) / self.radius, (self.cy - y) / self.radius
        k, e = (sx * sx + sy * sy) / GLOBE_EYE ** 2, GLOBE_EYE
        root = k * k * e * e - (k + 1) * (k * e * e - 1)
        if root < 0:
            return None
        z = (k * e + math.sqrt(root)) / (k + 1)
        v = self.rotation.T @ (sx * (e - z) / e, sy * (e - z) / e, z)
        return math.degrees(math.atan2(v[0], v[2])), math.degrees(math.asin(clamp(v[1], -1, 1)))

    def country_at(self, x, y):
        at = self.locate(x, y)
        if at is None:
            return 0
        h, w = self.ids.shape
        column, row = int((at[0] + 180) / 360 * w) % w, min(h - 1, int((90 - at[1]) / 180 * h))
        patch = self.ids[max(0, row - 6):row + 7, max(0, column - 6):column + 7]
        found = np.bincount(patch.ravel(), minlength=256)
        found[0] = 0
        return int(self.ids[row, column]) or int(found.argmax()) * bool(found.any())

    def update(self, dt, room):
        f = room.field
        # Hands on the globe drag its surface along.
        if room.news:
            self.hands = self._hands(f)
        touched, flow = self.hands
        pace = math.hypot(*flow) if touched else 0.0
        if pace > 60:
            want = np.degrees(flow / self.radius) * np.array([-1.25, 0.8])
            self.turn += (np.clip(want, -260, 260) - self.turn) * min(1, 7 * dt)
        elif touched:
            self.turn *= max(0, 1 - 5 * dt)
        else:
            calm = 0.0 if self.card is not None else -7.0
            self.turn += ((calm, -(self.lat - 16) * 0.35) - self.turn) * min(1, 0.9 * dt)
        self.lon = (self.lon + self.turn[0] * dt + 180) % 360 - 180
        self.lat = clamp(self.lat + self.turn[1] * dt, -58, 68)
        self.slide = clamp(self.slide + (2.2 if self.card is not None and not self.closing else -2.2) * dt)
        if self.card is not None:
            # Bring the landmark to the middle while its postcard is open.
            _, _, _, _, lon, lat = CARDS[self.card]
            self.lon += ((lon - self.lon + 180) % 360 - 180) * min(1, 2.4 * dt)
            self.lat += (clamp(lat, -50, 60) - self.lat) * min(1, 2.4 * dt)
        self._place()
        self._browse(dt, room, pace)
        self._cards(dt, f, pace)

    def _browse(self, dt, room, pace):
        """Name the country that somebody points at for a moment."""
        self.glow = max(0.0, self.glow - dt * 0.45)
        found = 0
        for blob in sorted(room.blobs, key=lambda b: b.speed)[:4]:
            if blob.speed < 130 and pace < 130 and self.card is None:
                found = self.country_at(blob.x, blob.y)
                if found:
                    break
        self.dwell = self.dwell + dt if found and found == self.candidate else 0.0
        self.candidate = found
        if self.dwell > 0.45:
            if found != self.pick or self.glow < 0.1:
                self.sound.play_chime(found % 8)
            self.pick, self.glow = found, 1.0

    def _cards(self, dt, f, pace):
        if self.card is None:
            x, y, z = self.sights_at(1.06)
            touch = (z > 0.35) & (f.hit(x, y - 30, 34) > 0.5) & (pace < 420)
            self.held = np.where(touch, self.held + dt, np.maximum(0, self.held - 2 * dt))
            if self.held.max() > 0.22:
                self.card = int(self.held.argmax())
                self.card_age, self.closing, self.held[:] = 0.0, False, 0
                self.picture = self.gfx.backdrop(f"card_{CARDS[self.card][0]}", 0.5)
                self.sound.play("whoosh")
        else:
            self.card_age += dt
            wave = self.card_age > 2.5 and f.covers(900, 360, 200) > 0.3 and np.abs(f.flow[20:70, 80:150]).mean() > 90
            if (self.card_age > 12 or wave) and not self.closing:
                self.closing = True
                self.sound.play("whoosh")
            if self.closing and self.slide <= 0:
                self.card, self.closing = None, False
                self.picture = None

    def draw(self, room):
        gfx, ren = self.gfx, self.ren
        ren.backdrop(self.sky, (0.29, 0.26, 0.46))
        x, y, size, phase = self.stars
        ren.points(gfx.spark, (x - self.lon * 0.9) % W, y, size, alpha=0.35 + 0.5 * np.sin(self.age * 1.4 + phase) ** 2)
        if room.mirror is not None:
            gfx.mirror(room.mirror, room.mirror_alpha)
        ren.mesh(self.halo, self.ring * self.radius * 1.02 + (self.cx, self.cy), self.ring / 2.8 + 0.5)
        ren.globe(self.shader, self.cx, self.cy, self.radius, self.rotation, *self.maps,
                  u_pick=float(self.pick), u_glow=min(1.0, self.glow * 1.6), u_drift=(self.age * 0.0016) % 1.0)
        self._pins()
        if self.glow > 0 and self.pick and self.card is None:
            self._name(self.countries[self.pick])
        if self.card is not None:
            self._postcard()

    def _pins(self):
        x, y, z = self.sights_at()
        stand = []
        for i in np.argsort(z):
            if z[i] < 0.08:
                continue
            size = (62 + 46 * z[i]) * min(1, (z[i] - 0.08) * 6) * (1 + 0.8 * min(1, self.held[i] * 5))
            size *= 1 + 0.04 * math.sin(self.age * 2.2 + i * 1.7)
            lean = (x[i] - self.cx) / self.radius
            self.gfx.draw(self.gfx.shadow, x[i] + 4, y[i] + 2, size * 0.7, size * 0.26, alpha=0.5, color=(0, 0, 20))
            stand.append((i, x[i] + lean * 14, y[i] - size * 0.42, size, lean * 0.45))
        for i, px, py, size, lean in stand:  # after all shadows, so that they share one draw call
            self.models.draw(i, px, py, size, angle=lean)

    def _name(self, country):
        alpha = min(1, self.glow * 4)
        people = country["population"]
        count = f"{people / 1e9:.1f} billion" if people >= 1e9 else f"{people / 1e6:.0f} million" if people >= 2e6 else f"{people:,}"
        line = f"{country['continent']}   -   {count} people" if people > 0 else country["continent"]
        wide = max(self.gfx.width(short(country), 56), self.gfx.width(line, 28, edge=None)) + 90
        self.gfx.plate(W / 2, H - 78, wide, 118, self.dark(), 0.9 * alpha, 44)
        self.gfx.text(short(country), W / 2, H - 98, 56, GOLD, alpha=alpha)
        self.gfx.text(line, W / 2, H - 48, 28, edge=None, alpha=alpha)

    def _postcard(self):
        _, title, place, fact, *_ = CARDS[self.card]
        show = float(ease(self.slide))
        if show <= 0.02:
            return
        gfx, x, y = self.gfx, 880 + (1 - show) * 300, 330
        tilt = 0.035 * math.sin(self.age * 0.8) - (1 - show) * 0.5
        w = 640 * show
        gfx.draw(gfx.shadow, x + 10, y + 26, w * 1.16, w * 0.72, angle=tilt, alpha=0.6, color=(0, 0, 12))
        gfx.draw(self.picture, x, y, w, w * 9 / 16, angle=tilt)
        c, s, long, high = math.cos(tilt), math.sin(tilt), w / 2 + 6, w * 9 / 32 + 6
        for side in (-1, 1):  # the white border
            gfx.draw(gfx.white, x - side * high * s, y + side * high * c, w + 26, 14, angle=tilt, color=(255, 252, 244))
            gfx.draw(gfx.white, x + side * long * c, y + side * long * s, 14, w * 9 / 16 + 26, angle=tilt, color=(255, 252, 244))
        gfx.text(title, x, 80, 62, GOLD, alpha=show, fit=640)
        gfx.plate(x, 596, 690, 112, self.dark(), 0.92 * show, 40)
        gfx.text(place, x, 574, 38, alpha=show)
        gfx.text(fact, x, 620, 28, (214, 226, 255), alpha=show, edge=None, fit=650)

    def overlay(self, room):
        if self.card is None and self.glow <= 0:
            super().overlay(room)


# Everything on the map that never moves: land, the shadow it casts and shallow water. Alpha is the share of open sea.
_MAP_BASE = """
precision mediump float; varying vec2 uv; uniform sampler2D t0;
void main() {
  vec4 land = texture2D(t0, uv);
  float shadow = texture2D(t0, uv - vec2(0.0035, 0.0085)).a;
  float shelf = texture2D(t0, uv + vec2(0.012, 0.0)).a + texture2D(t0, uv - vec2(0.012, 0.0)).a + texture2D(t0, uv + vec2(0.0, 0.02)).a + texture2D(t0, uv - vec2(0.0, 0.02)).a;
  float sea = (1.0 - 0.42 * shadow) * (1.0 - land.a);
  gl_FragColor = vec4(land.rgb * 0.86 + shelf * vec3(0.0, 0.03, 0.035) * sea, sea * (1.0 + 0.07 * shelf) * 0.78);
}
"""
_MAP = """
precision mediump float; varying vec2 uv; uniform sampler2D t0; uniform sampler2D t1; uniform sampler2D t2; uniform sampler2D t3;
uniform float u_time; uniform float u_pulse;
void main() {
  vec4 base = texture2D(t1, uv);
  float lit = texture2D(t3, vec2(texture2D(t2, uv).r * 0.99609 + 0.00195, 0.5)).r;
  vec2 sway = vec2(0.006, 0.005) * sin(uv.y * 14.0 + uv.x * 5.0 + u_time * 0.5);
  gl_FragColor = vec4(texture2D(t0, uv + sway).rgb * (base.a * 1.282) + base.rgb * (1.0 + 0.28 * lit) + lit * u_pulse * vec3(0.24, 0.17, 0.02), 1.0);
}
"""


class WorldMap:
    """The flat map with countries that can light up."""

    def __init__(self, gfx):
        self.gfx = gfx
        self.base = gfx.ren.target(W, H)
        gfx.ren.draw_to(self.base)
        gfx.ren.fullscreen(gfx.ren.shader(_MAP_BASE), gfx.image("world/map_land.png", mipmap=False))
        gfx.ren.draw_to(None)
        gfx.ren.flush()
        self.images = gfx.backdrop("ocean_map", 0.5), self.base, gfx.image("world/map_ids.png", smooth=False)
        self.shader = gfx.ren.shader(_MAP)
        self.ids = cv2.imread(str(WORLD / "map_ids.png"), cv2.IMREAD_GRAYSCALE)
        self.at_cell = self.ids[4::8, 4::8]
        # Give coasts to their country too: feet are bigger than the Netherlands.
        wide = cv2.dilate(self.ids, np.ones((17, 17), np.uint8))[4::8, 4::8]
        self.reach = np.where(self.at_cell > 0, self.at_cell, wide)
        self.countries = {c["id"]: c for c in load_countries()}
        self.lit = np.zeros(256, np.float32)
        self.table = Texture.from_array(gfx.ren, np.zeros((1, 256), np.uint8), smooth=False)

    def touched(self, field, minimum=1.6):
        """Countries under fresh steps, with the strongest first."""
        weight = np.bincount(self.reach.ravel(), field.fresh.ravel() * (field.fresh.ravel() > 0.45), 256)
        weight[0] = 0
        order = np.argsort(-weight)[:6]
        return [int(i) for i in order if weight[i] >= minimum]

    def draw(self, age):
        self.table.update((np.clip(self.lit, 0, 1) * 255).astype(np.uint8)[None])
        self.gfx.ren.fullscreen(self.shader, *self.images, self.table, u_time=age % 1000, u_pulse=0.8 + 0.2 * math.sin(age * 4))


# Cell of the "animals" sheet, home, and place on the map.
WILDLIFE = (("CHN", 0), ("AUS", 1), ("TZA", 2), ("BWA", 3), ("GRL", 4), ("PER", 5), ("SAU", 6), ("BRA", 7), ("USA", 8), ("IND", 9), ("RUS", 10))


class WorldExplorer(Scene):
    id, name, category = "world_explorer", "World Explorer", "world"
    camera = "any"
    hint = "Step on a country to discover it"
    description = "A giant map of the world for the floor. Every country lights up and tells its name when you step on it."
    accent = (255, 206, 92)
    music = "world"

    def build(self):
        self.map, self.animals = WorldMap(self.gfx), self.gfx.sheet("animals")
        self.seen, self.labels, self.hold = set(), [], np.zeros(256)
        self.goal = sum(c["pixels"] > 150 for c in self.map.countries.values())
        by_code = {c["code"]: c for c in self.map.countries.values()}
        self.pets = [(by_code[code], cell) for code, cell in WILDLIFE]
        self.joy = np.zeros(len(self.pets))
        self.whale = [260.0, 610.0, 1.0]
        self.done = self.wait = 0.0

    def clear(self):
        self.seen.clear()
        self.map.lit[:] = 0

    def update(self, dt, room):
        self.hold -= dt
        self.wait -= dt
        for number in self.map.touched(room.field)[:3]:
            if self.hold[number] > 0 or self.wait > 0:
                continue
            self.wait = 0.22
            country = self.map.countries[number]
            self.hold[number] = 2.6
            self.map.lit[number] = 1.0
            self.labels = [entry for entry in self.labels if entry[0] is not country][-3:] + [[country, 0.0]]
            self.sound.play_chime(number % 8)
            if number not in self.seen and country["pixels"] > 150:
                self.seen.add(number)
                self.fx.burst(country["x"], country["y"], GOLD, 12, 260, 26)
            for i, (home, _) in enumerate(self.pets):
                if home is country:
                    self.joy[i] = 1.6
        target = np.zeros(256)
        target[list(self.seen)] = 0.42
        self.map.lit += (target - self.map.lit) * min(1, 0.7 * dt)
        for entry in self.labels:
            entry[1] += dt
        self.labels = [e for e in self.labels if e[1] < 3.2]
        self.joy = np.maximum(0, self.joy - dt)
        self.whale[0] += 14 * self.whale[2] * dt
        if not 150 < self.whale[0] < 330:
            self.whale[2] *= -1
        if len(self.seen) >= self.goal * 0.9 and not self.done:
            self.done = 0.01
            self.sound.play("win")
            for x in range(160, W, 160):
                self.fx.confetti(x, 160, 30)
            self.fx.word("Around the world!", W / 2, H / 2, GOLD, 100, 4)
        if self.done:
            self.done += dt
            if self.done > 12:
                self.done = 0.0
                self.clear()

    def draw(self, room):
        self.map.draw(self.age)
        if room.mirror is not None:
            self.gfx.mirror(room.mirror, room.mirror_alpha)
        gfx = self.gfx
        gfx.draw(gfx.shadow, self.whale[0], self.whale[1] + 26, 96, 30, alpha=0.4, color=(0, 30, 60))
        size = 62 + 26 * np.minimum(1, self.joy)
        for (home, _), wide in zip(self.pets, size.tolist(), strict=True):
            gfx.draw(gfx.shadow, home["x"], home["y"] + wide * 0.42, wide * 0.8, wide * 0.28, alpha=0.45, color=(20, 12, 40))
        self.animals.draw(11, self.whale[0], self.whale[1] + math.sin(self.age * 1.4) * 4, 88, flip=self.whale[2] < 0)
        for (home, cell), wide, joy in zip(self.pets, size.tolist(), self.joy.tolist(), strict=True):
            self.animals.draw(cell, home["x"], home["y"] - abs(math.sin(joy * 7)) * 34 * min(1, joy), wide)
        taken, names = [], []
        for country, age in reversed(self.labels):
            scale = float(bounce(age, 0.35)) * clamp((3.2 - age) * 4)
            wide = gfx.width(short(country), 44)
            x = clamp(country["x"], wide / 2 + 36, W - wide / 2 - 36)
            y = clamp(country["y"] - 62, 44, H - 120)
            while any(abs(x - x2) < (wide + w2) / 2 + 50 and abs(y - y2) < 66 for x2, y2, w2 in taken) and y > 44:
                y -= 66
            taken.append((x, y, wide))
            gfx.plate(x, y, (wide + 44) * scale, 62 * scale, self.dark(), 0.9, 30)
            names.append((short(country), x, y, scale))
        for name, x, y, scale in names:
            gfx.text(name, x, y, 44, GOLD, scale=scale)

    def overlay(self, room):
        super().overlay(room)
        if self.age > 5:
            text = f"{len(self.seen)} of {self.goal} countries"
            self.gfx.plate(W / 2, H - 40, self.gfx.width(text, 34) + 60, 54, self.dark(), 0.88, 27)
            self.gfx.text(text, W / 2, H - 40, 34)


class MapQuest(Game):
    id, name, category = "map_quest", "Map Quest", "world"
    camera = "any"
    hint = "Find the country and jump on it"
    description = "A geography race: a country is named, everybody looks for it on the giant map. Hints appear if it takes long."
    accent = (120, 220, 170)
    music = "world"
    seconds = 90
    medals = (40, 90, 150)

    def build(self):
        self.map = WorldMap(self.gfx)
        big = sorted((c for c in self.map.countries.values() if c["name"] != "Antarctica"), key=lambda c: -c["pixels"])
        self.levels = big[:18], big[8:44], big[24:74]
        self.target, self.since, self.found, self.queue = None, 0.0, 0, []
        self.wrong, self.rest = [], 0.0
        self.hold = np.zeros(256)

    def start(self, room):
        self.found, self.wrong, self.queue = 0, [], []
        self._next()

    def _next(self):
        pool = self.levels[min(2, self.found // 4)]
        while True:
            pick = pool[self.rng.integers(len(pool))]
            if pick["id"] not in self.queue[-12:]:
                break
        self.queue.append(pick["id"])
        self.target, self.since = pick, 0.0
        self.sound.play("whoosh")

    def play(self, dt, room):
        self.hold -= dt
        self.map.lit = np.maximum(0, self.map.lit - 0.6 * dt)
        self.wrong = [[c, age + dt] for c, age in self.wrong if age < 1.5]
        if self.rest > 0:
            self.rest -= dt
            if self.rest <= 0:
                self._next()
            return
        self.since += dt
        if self.since > 11:  # give the answer away slowly
            self.map.lit[self.target["id"]] = 0.45 + 0.4 * math.sin(self.age * 6)
        for number in self.map.touched(room.field, 1.2)[:3]:
            if number == self.target["id"]:
                points = 20 if self.since < 4 else 15 if self.since < 9 else 10
                self.award(points, self.target["x"], self.target["y"] - 60)
                self.found += 1
                self.map.lit[number] = 1.6
                self.fx.star(self.target["x"], self.target["y"], 9, 520)
                self.fx.confetti(self.target["x"], self.target["y"], 30)
                self.sound.play("goal")
                self.rest = 1.1
                break
            if self.hold[number] < 0 and not any(age < 0.3 for _, age in self.wrong):
                self.hold[number] = 1.5
                self.wrong = self.wrong[-3:] + [[self.map.countries[number], 0.0]]

    def ambient(self, dt, room):
        self.map.lit = np.maximum(0, self.map.lit - 0.5 * dt)
        if self.rng.random() < dt * 5:
            self.map.lit[self.rng.integers(1, 90)] = 0.8

    def draw(self, room):
        self.map.draw(self.age)
        if room.mirror is not None:
            self.gfx.mirror(room.mirror, room.mirror_alpha)
        for country, age in self.wrong:
            self.gfx.text(short(country), country["x"], country["y"], 34, (226, 232, 250), alpha=min(1, (1.5 - age) * 3))
        if self.playing and self.rest <= 0 and self.since > 6:
            t = self.age * 1.2 % 1
            self.gfx.draw(self.gfx.ring, self.target["x"], self.target["y"], 420 - 300 * t, color=GOLD, alpha=t * (1 - t) * 3.4)

    def hud(self):
        super().hud()
        if self.target is None:
            return
        gfx, name = self.gfx, short(self.target)
        grow = float(bounce(self.since, 0.5)) if self.rest <= 0 else 1.0
        wide = gfx.width(name, 72)
        gfx.plate(W / 2, H - 66, (wide + 250) * grow, 104 * grow, self.dark(), 0.94, 48)
        gfx.text("Find", W / 2 - wide / 2 - 24, H - 66, 40, (190, 240, 214), align=0.6, scale=grow, edge=None)
        gfx.text(name + ("!" if self.rest <= 0 else ""), W / 2 + 40, H - 68, 72, GOLD, scale=grow)


_SKY = """
precision mediump float; varying vec2 uv; uniform sampler2D t0; uniform sampler2D t1; uniform sampler2D t2; uniform float u_time;
void main() {
  float wiped = texture2D(t2, uv).r;
  vec2 p = uv * vec2(1.1, 0.75);
  float a = texture2D(t1, p + vec2(u_time * 0.006, 0.0)).r;
  float b = texture2D(t1, p * 1.9 + vec2(-u_time * 0.004, u_time * 0.002)).r;
  float puff = a * 0.66 + b * 0.34;
  float lit = puff - (texture2D(t1, p + vec2(u_time * 0.006 + 0.05, 0.07)).r * 0.66 + texture2D(t1, p * 1.9 + vec2(0.06 - u_time * 0.004, 0.08 + u_time * 0.002)).r * 0.34);
  float edge = wiped * 1.5 - 0.20;
  float cover = smoothstep(edge - 0.16, edge + 0.16, puff + 0.12);
  vec3 cloud = mix(vec3(0.72, 0.78, 0.95), vec3(1.0, 0.985, 0.96), clamp(0.50 + lit * 0.9 + puff * 0.35, 0.0, 1.0));
  vec3 view = texture2D(t0, uv).rgb;
  gl_FragColor = vec4(mix(view * (1.0 - 0.25 * cover), cloud, cover), 1.0);
}
"""


class CloudSweep(Scene):
    id, name, category = "cloud_sweep", "Above the Clouds", "world"
    camera = "front"
    hint = "Sweep the clouds away. Where are we?"
    description = "Twelve famous places hide below the clouds. Sweep the sky clear together and find out where you landed."
    accent = (255, 190, 140)
    music = "world"

    def build(self):
        self.noise, self.shader = self.gfx.image("noise.png", repeat=True), self.ren.shader(_SKY)
        self.order = list(self.rng.permutation(len(CARDS)))
        self.wiped = np.zeros((90, 160), np.float32)
        self.mask = Texture.from_array(self.ren, np.zeros((90, 160), np.uint8))
        self.found = 0.0
        self._land()

    def _land(self):
        self.at = self.order.pop(0)
        self.order.append(self.at)
        self.picture = self.gfx.image(f"bg/card_{CARDS[self.at][0]}.jpg", mipmap=False)
        self.found = 0.0

    def clear(self):
        self.wiped[:] = 0
        self._land()

    def update(self, dt, room):
        f = room.field
        speed = np.hypot(f.flow[:, :, 0], f.flow[:, :, 1])
        self.wiped += cv2.blur(f.occupied * (0.35 + np.minimum(speed / 500, 1)), (9, 9)) * dt * 7
        if self.found:
            self.found += dt
            self.wiped += dt * 0.9 * (self.found < 8)
        closing = self.found > 9
        self.wiped = np.clip(cv2.blur(self.wiped, (3, 3)) * 0.3 + self.wiped * 0.7 - (0.9 if closing else 0.012) * dt, 0, 1)
        if not self.found and self.wiped.mean() > 0.55:
            self.found = 0.01
            self.sound.play("win")
            for x in (220, 640, 1060):
                self.fx.star(x, 220, 7, 480)
        if closing and self.wiped.max() < 0.02:
            self._land()

    def draw(self, room):
        self.mask.update((self.wiped * 255).astype(np.uint8))
        self.ren.fullscreen(self.shader, self.picture, self.noise, self.mask, u_time=self.age % 1000)
        if room.mirror is not None:
            self.gfx.mirror(room.mirror, room.mirror_alpha * 0.6)
        if self.found:
            _, title, place, fact, *_ = CARDS[self.at]
            show = clamp(self.found * 2) * clamp((9.6 - self.found) * 2)
            grow = float(bounce(self.found, 0.5))
            self.gfx.plate(W / 2, H - 104, 860, 168, self.dark(), 0.9 * show, 54)
            self.gfx.text(title, W / 2, H - 144, 64, GOLD, alpha=show, scale=grow, fit=800)
            self.gfx.text(place, W / 2, H - 92, 36, alpha=show)
            self.gfx.text(fact, W / 2, H - 52, 28, (222, 230, 255), alpha=show, edge=None, fit=800)


SCENES = (PlanetEarth, WorldExplorer, MapQuest, CloudSweep)
