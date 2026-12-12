"""Particle emitters and a deterministic simulation. No Qt."""
import math
import random
from dataclasses import dataclass

from .model import lerp_color

MAX_PARTICLES = 5000


@dataclass
class Emitter:
    name: str = 'Emitter'
    x: int = 40
    y: int = 12
    shape: str = 'point'      # point | line | area
    w: int = 1
    h: int = 1
    rate: float = 20.0        # particles per second
    burst: int = 0            # extra particles at t=0
    life: float = 1.5         # seconds
    speed: float = 8.0        # cells per second
    angle: float = 90.0       # degrees, 90 = up
    spread: float = 30.0      # degrees
    gravity: float = 0.0      # cells/s², positive pulls down
    wind: float = 0.0         # cells/s², positive pushes right
    drag: float = 0.0         # velocity loss per second (0-1 typical)
    chars: str = '*+.'
    char_mode: str = 'age'    # age | random
    color_start: int = 0xffffff
    color_end: int = 0x808080
    duration: float = 0.0     # seconds of emission, 0 = forever


class System:
    def __init__(self, emitters, seed=0, fps=12):
        self.emitters = emitters
        self.rng = random.Random(seed)
        self.dt = 1.0 / max(1, fps)
        self.t = 0.0
        self.parts = []  # [x, y, vx, vy, age, life, emitter_index, fixed_char]
        self.acc = [0.0] * len(emitters)

    def spawn(self, ei, e):
        r = self.rng
        if e.shape == 'line':
            x, y = e.x + r.random() * e.w, e.y + 0.5
        elif e.shape == 'area':
            x, y = e.x + r.random() * e.w, e.y + r.random() * e.h
        else:
            x, y = e.x + 0.5, e.y + 0.5
        a = math.radians(e.angle + r.uniform(-e.spread / 2, e.spread / 2))
        sp = e.speed * r.uniform(0.6, 1.0)
        chars = e.chars or '*'
        ch = r.choice(chars) if e.char_mode == 'random' else None
        self.parts.append([x, y, math.cos(a) * sp, -math.sin(a) * sp, 0.0, max(0.05, e.life * r.uniform(0.6, 1.0)), ei, ch])

    def step(self):
        dt = self.dt
        # the emitter list is shared with the editor and can change while a preview runs
        self.acc += [0.0] * (len(self.emitters) - len(self.acc))
        self.parts = [p for p in self.parts if p[6] < len(self.emitters)]
        for ei, e in enumerate(self.emitters):
            n = e.burst if self.t == 0 else 0
            if e.duration <= 0 or self.t < e.duration:
                self.acc[ei] += e.rate * dt
                k = int(self.acc[ei])
                self.acc[ei] -= k
                n += k
            for _ in range(max(0, min(n, MAX_PARTICLES - len(self.parts)))):
                self.spawn(ei, e)
        alive = []
        for p in self.parts:
            e = self.emitters[p[6]]
            p[2] += e.wind * dt
            p[3] += e.gravity * dt
            f = max(0.0, 1.0 - e.drag * dt)
            p[2] *= f
            p[3] *= f
            p[0] += p[2] * dt
            p[1] += p[3] * dt * 0.5  # a cell is ~2x taller than wide, so vertical travel covers half the rows
            p[4] += dt
            if p[4] < p[5]:
                alive.append(p)
        self.parts = alive
        self.t += dt

    def cells(self, w=None, h=None):
        out = {}
        for p in self.parts:
            if p[6] >= len(self.emitters):
                continue
            x, y = math.floor(p[0]), math.floor(p[1])
            if w is not None and not (0 <= x < w and 0 <= y < h):
                continue
            e = self.emitters[p[6]]
            t = p[4] / p[5]
            chars = e.chars or '*'
            ch = p[7] or chars[min(len(chars) - 1, int(t * len(chars)))]
            out[(x, y)] = (ch, lerp_color(e.color_start, e.color_end, t), None)
        return out


def bake(emitters, n, w, h, seed=0, fps=12):
    """List of n frame cell dicts {(x, y): cell}."""
    s = System(emitters, seed, fps)
    out = []
    for _ in range(n):
        s.step()
        out.append(s.cells(w, h))
    return out


def preset(name, w, h):
    """Emitter for a preset, placed sensibly on a w x h canvas."""
    cx, bottom = w // 2, h - 1
    p = {
        'Fire': dict(shape='line', x=cx - 6, y=bottom, w=12, rate=45, life=1.2, speed=7, angle=90, spread=40,
                     gravity=-3, chars='@#*+:.', color_start=0xffff80, color_end=0xb00000),
        'Smoke': dict(x=cx, y=bottom, rate=8, life=3.5, speed=4, angle=90, spread=50, wind=1.5, drag=0.3,
                      chars='@Oo°.', color_start=0xb0b0b0, color_end=0x303030),
        'Rain': dict(shape='line', x=0, y=0, w=w, rate=40, life=3, speed=22, angle=265, spread=2, chars='|',
                     color_start=0x80a0ff, color_end=0x3050c0),
        'Snow': dict(shape='line', x=0, y=0, w=w, rate=15, life=8, speed=3, angle=270, spread=40, wind=0.5,
                     chars='*.+', char_mode='random', color_start=0xffffff, color_end=0xc0c0ff),
        'Sparks': dict(x=cx, y=h // 2, rate=30, life=0.9, speed=18, angle=90, spread=120, gravity=25, drag=0.5,
                       chars="*'.", color_start=0xffff40, color_end=0xff4000),
        'Explosion': dict(x=cx, y=h // 2, rate=0, burst=150, life=1.6, speed=22, spread=360, drag=1.5,
                          chars='@#*+:.', color_start=0xffffff, color_end=0xff3000),
        'Fountain': dict(x=cx, y=bottom, rate=40, life=2.6, speed=30, angle=90, spread=20, gravity=18,
                         chars='Oo°.', color_start=0x80c0ff, color_end=0x2040ff),
        'Matrix rain': dict(shape='line', x=0, y=0, w=w, rate=25, life=3, speed=10, angle=270, spread=0,
                            chars='01<>{}[]|$#=+', char_mode='random', color_start=0xc0ffc0, color_end=0x003300),
        'Starfield': dict(shape='area', x=0, y=0, w=w, h=h, rate=20, life=2, speed=0, spread=0,
                          chars='.+*+.', color_start=0xffffff, color_end=0x404080),
        'Bubbles': dict(shape='line', x=cx - 10, y=bottom, w=20, rate=6, life=4, speed=4, angle=90, spread=20,
                        wind=0.5, chars='oO0°', char_mode='random', color_start=0x80e0ff, color_end=0xffffff),
    }[name]
    return Emitter(name=name, **p)


PRESETS = ['Fire', 'Smoke', 'Rain', 'Snow', 'Sparks', 'Explosion', 'Fountain', 'Matrix rain', 'Starfield', 'Bubbles']
