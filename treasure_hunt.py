"""
AI TREASURE HUNT  -  Jungle Edition
===================================
A top-down action-adventure written with pygame.  Everything (terrain, trees,
hero, monsters, items, UI icons) is drawn procedurally - no image files needed.

Run:    python treasure_hunt.py          (needs:  pip install pygame)

Levels
  1. Sunlit Meadow   - open grassland, a stream with a bridge, a red gate.
  2. Emerald Jungle  - dense jungle, swamp mud, thorns, two gates, ranged enemies.
  3. Ancient Temple  - overgrown ruins, three gates, a sealed chest and a boss.

Controls
  WASD / Arrows  move          SPACE  sword attack (also chops trees, deflects fireballs)
  SHIFT          dash (i-frames) H      drink potion
  R              toggle AI radar (A* path to the current objective)
  Q              toggle AI autopilot (follows the A* path and fights for you)
  P / ESC        pause         1 / 2 / 3 on the title screen jumps to a level
"""

import heapq
import math
import random
import sys
from collections import deque

import pygame

# ==========================================================
# CONFIGURATION & CONSTANTS
# ==========================================================
TILE_SIZE = 48
GRID_WIDTH = 22
GRID_HEIGHT = 14
WORLD_W = GRID_WIDTH * TILE_SIZE          # 1056
WORLD_H = GRID_HEIGHT * TILE_SIZE         # 672
HUD_H = 96
SCREEN_WIDTH = WORLD_W
SCREEN_HEIGHT = WORLD_H + HUD_H
FPS = 60
OVERHANG = 16                              # how far walls/trees rise above their tile

# Tile ids
(GRASS, WALL, TREE, ROCK, DOOR_RED, DOOR_BLUE, DOOR_GOLD,
 WATER, PATH, MUD, THORN, BRIDGE) = range(12)

CHAR_TO_TILE = {
    '.': GRASS, '#': WALL, 'T': TREE, 'R': ROCK, 'r': DOOR_RED, 'b': DOOR_BLUE,
    'g': DOOR_GOLD, '~': WATER, ',': PATH, 'm': MUD, '^': THORN, '=': BRIDGE,
}
DOOR_COLOR = {DOOR_RED: 'red', DOOR_BLUE: 'blue', DOOR_GOLD: 'gold'}
SOLID_FOR_PLAYER = {WALL, TREE, ROCK, DOOR_RED, DOOR_BLUE, DOOR_GOLD, WATER}
SOLID_FOR_ENEMY = SOLID_FOR_PLAYER | {THORN}       # monsters avoid thorn bushes
BLOCKS_SIGHT = {WALL, TREE, ROCK, DOOR_RED, DOOR_BLUE, DOOR_GOLD}
PATH_LIKE = {PATH, DOOR_RED, DOOR_BLUE, DOOR_GOLD, BRIDGE}

COLOR_TEXT = (240, 245, 250)
COLOR_HUD_BG = (15, 18, 24)
COLOR_PATH = (46, 204, 113)
GOLD = (241, 196, 15)
KEY_COLORS = {'red': (231, 76, 60), 'blue': (52, 152, 219), 'gold': (241, 196, 15)}

SWING_FRAMES = 18          # length of the sword animation
STRIKE_FRAME = 10          # frame of the animation where damage is applied
ATTACK_COOLDOWN = 24
DASH_COOLDOWN = 70


# ==========================================================
# SMALL HELPERS
# ==========================================================
def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def lerp(a, b, t):
    return a + (b - a) * t


def mix(c1, c2, t):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))


def shade(c, f):
    return tuple(clamp(int(v * f), 0, 255) for v in c[:3])


def ang_diff(a, b):
    """Signed smallest difference between two angles (radians)."""
    return (a - b + math.pi) % (2 * math.pi) - math.pi


def new_surf(w, h):
    return pygame.Surface((int(w), int(h)), pygame.SRCALPHA)


def tile_type(grid, tx, ty):
    if 0 <= tx < GRID_WIDTH and 0 <= ty < GRID_HEIGHT:
        return grid[ty][tx]
    return WALL


def tile_of(pos):
    return int(pos[0] // TILE_SIZE), int(pos[1] // TILE_SIZE)


def tile_center(tx, ty):
    return pygame.Vector2(tx * TILE_SIZE + TILE_SIZE / 2, ty * TILE_SIZE + TILE_SIZE / 2)


# Integer-safe drawing shortcuts (pygame is picky about float / zero sizes)
def disc(s, color, x, y, r, width=0):
    pygame.draw.circle(s, color, (int(x), int(y)), max(1, int(r)), width)


def ell(s, color, x, y, w, h, width=0):
    pygame.draw.ellipse(s, color, (int(x), int(y), max(1, int(w)), max(1, int(h))), width)


def box(s, color, x, y, w, h, width=0, r=0):
    pygame.draw.rect(s, color, (int(x), int(y), max(1, int(w)), max(1, int(h))), width, border_radius=r)


def seg(s, color, a, b, width=1):
    pygame.draw.line(s, color, (int(a[0]), int(a[1])), (int(b[0]), int(b[1])), width)


def poly(s, color, pts, width=0):
    pygame.draw.polygon(s, color, [(int(x), int(y)) for x, y in pts], width)


def polyline(s, color, pts, width=1):
    pygame.draw.lines(s, color, False, [(int(x), int(y)) for x, y in pts], width)


_shadow_cache = {}


def draw_shadow(surface, x, y, rx, ry, alpha=95):
    """Soft oval ground shadow (cached)."""
    key = (int(rx), int(ry), alpha)
    sh = _shadow_cache.get(key)
    if sh is None:
        sh = new_surf(key[0] * 2, key[1] * 2)
        pygame.draw.ellipse(sh, (0, 0, 0, alpha), (0, 0, key[0] * 2, key[1] * 2))
        _shadow_cache[key] = sh
    surface.blit(sh, (int(x - key[0]), int(y - key[1])))


_glow_cache = {}


def draw_glow(surface, x, y, radius, color, strength=70):
    """Soft radial glow (cached, strength is rounded to steps of 10)."""
    radius = int(radius)
    strength = int(strength) // 10 * 10
    if strength <= 0:
        return
    key = (radius, tuple(color), strength)
    g = _glow_cache.get(key)
    if g is None:
        g = new_surf(radius * 2, radius * 2)
        for i in range(5):
            r = max(1, int(radius * (1 - i * 0.18)))
            a = int(strength * (i + 1) / 5)
            pygame.draw.circle(g, (color[0], color[1], color[2], a), (radius, radius), r)
        _glow_cache[key] = g
    surface.blit(g, (int(x - radius), int(y - radius)))


# ==========================================================
# THEMES  (the three map styles)
# ==========================================================
THEMES = {
    # Bright, open grassland with flowers
    'meadow': dict(
        label='Sunlit Meadow', style='forest',
        ground=(96, 168, 64), g_hi=(126, 198, 84), g_lo=(72, 142, 50),
        dirt=(168, 132, 84), d_hi=(192, 158, 108), d_lo=(138, 104, 62),
        wall=(26, 82, 40), w_mid=(40, 112, 54), w_hi=(76, 156, 78), w_dk=(16, 54, 28),
        leaf=((38, 118, 50), (58, 152, 62), (100, 190, 92)), trunk=(114, 78, 44),
        water=(60, 140, 205), w_light=(170, 220, 248), w_dark=(40, 108, 170), bank=(216, 198, 142),
        rock=(134, 140, 146), thorn=(72, 92, 46),
        ambient=(255, 244, 170), amb_kind='pollen', tint=(255, 236, 170, 14), vign=50,
    ),
    # Dark, humid jungle: palms, vines, swamp water
    'jungle': dict(
        label='Emerald Jungle', style='jungle',
        ground=(40, 106, 54), g_hi=(64, 140, 66), g_lo=(26, 80, 42),
        dirt=(124, 94, 60), d_hi=(148, 116, 76), d_lo=(92, 68, 42),
        wall=(16, 58, 34), w_mid=(26, 90, 48), w_hi=(52, 132, 62), w_dk=(8, 36, 22),
        leaf=((20, 96, 46), (36, 132, 58), (84, 188, 82)), trunk=(120, 86, 52),
        water=(44, 114, 106), w_light=(130, 196, 174), w_dark=(26, 82, 80), bank=(98, 86, 54),
        rock=(112, 124, 110), thorn=(58, 76, 40),
        ambient=(200, 255, 120), amb_kind='firefly', tint=(0, 60, 30, 34), vign=100,
    ),
    # Moss-covered temple ruins at dusk
    'ruins': dict(
        label='Ancient Temple', style='ruin',
        ground=(70, 80, 70), g_hi=(90, 102, 88), g_lo=(54, 64, 56),
        dirt=(112, 110, 98), d_hi=(134, 132, 118), d_lo=(84, 82, 72),
        wall=(84, 88, 84), w_mid=(102, 106, 100), w_hi=(136, 140, 130), w_dk=(46, 48, 46),
        leaf=((30, 72, 66), (44, 102, 84), (82, 152, 112)), trunk=(86, 68, 54),
        water=(34, 86, 112), w_light=(112, 172, 192), w_dark=(20, 58, 82), bank=(102, 102, 94),
        rock=(98, 100, 102), thorn=(68, 52, 86),
        ambient=(120, 255, 230), amb_kind='spore', tint=(10, 10, 56, 52), vign=130,
    ),
}
# ==========================================================
# LEVEL DATA  (legend:  # wall/forest  . grass  , path  T tree(choppable)  R rock/pillar
#   ~ water  = bridge  m mud(slow)  ^ thorns(hurt)  r/b/g red/blue/gold gate)
# Validated offline: every level is solvable and every gate is mandatory.
# ==========================================================
LEVELS = [
    dict(
        name='LEVEL 1  -  Sunlit Meadow', theme='meadow',
        blurb='Cross the stream, find the RED key and open the forest gate.',
        rows=[
            '######################',
            '#...T...~~....#..T...#',
            '#.T.....~~....#......#',
            '#.......~~.T..#..~~..#',
            '#..T....~~....#..~~..#',
            '#.R.....~~.R..#......#',
            '#.......==....#...T..#',
            '#.,,,,,,==,,,,r,,,,,.#',
            '#.,.....~~....#......#',
            '#.,T....~~..R.#.T....#',
            '#.,.....~~....#......#',
            '#.,.....~~.T..#R.....#',
            '#.......~~....#..T...#',
            '######################',
        ],
        start=(2, 11), treasure=(19, 7),
        items=[
            (12, 2, 'red_key'),
            (4, 9, 'potion'),
            (6, 3, 'gem'),
            (11, 10, 'gem'),
            (17, 5, 'gem'),
            (20, 12, 'gem'),
            (13, 5, 'gem'),
        ],
        enemies=[
            ('Slime', 6, 8),
            ('Slime', 5, 3),
            ('Slime', 16, 3),
            ('Goblin', 12, 4),
            ('Goblin', 12, 11),
            ('Wolf', 18, 8),
        ],
        scale=dict(hp=1.0, dmg=1.0, speed=1.0),
        boss_lock=False,
    ),
    dict(
        name='LEVEL 2  -  Emerald Jungle', theme='jungle',
        blurb='Poison spiders, fireball shamans, mud and thorns. Two gates.',
        rows=[
            '######################',
            '#..T...R.#.T...#....T#',
            '#.....T..#.....#.^^..#',
            '#.R......r..T..#..T..#',
            '#...mm...#.....#.T.^.#',
            '#..T.....#..R..#.....#',
            '###mm#####.T...#.m.m.#',
            '#........#.~~..#..T..#',
            '#.T..R...#.R..m#.....#',
            '#....mm..#.....b.....#',
            '#..R....T#T....#.T...#',
            '#.T......#.....#.....#',
            '#........#.T...#..~~.#',
            '######################',
        ],
        start=(1, 1), treasure=(19, 2),
        items=[
            (7, 11, 'red_key'),
            (12, 11, 'blue_key'),
            (3, 2, 'potion'),
            (11, 5, 'potion'),
            (18, 9, 'potion'),
            (6, 8, 'gem'),
            (13, 2, 'gem'),
            (12, 8, 'gem'),
            (17, 6, 'gem'),
            (20, 8, 'gem'),
            (2, 12, 'gem'),
        ],
        enemies=[
            ('Goblin', 6, 3),
            ('Spider', 6, 9),
            ('Slime', 3, 11),
            ('Wolf', 12, 4),
            ('Wolf', 13, 9),
            ('Spider', 11, 10),
            ('Shaman', 13, 2),
            ('Shaman', 18, 6),
            ('Spider', 18, 4),
            ('Goblin', 19, 10),
        ],
        scale=dict(hp=1.35, dmg=1.3, speed=1.1),
        boss_lock=False,
    ),
    dict(
        name='LEVEL 3  -  Ancient Temple', theme='ruins',
        blurb='Three gates guard the Titan. Defeat it to break the seal on the chest.',
        rows=[
            '######################',
            '#..T...#..R.......R..#',
            '#.R....#.....^.^.....#',
            '#..^...r...T.....T...#',
            '#.T....############b##',
            '#...m..#........#....#',
            '#.R....#........#.R..#',
            '###..###.R....R.#...^#',
            '#..m...#...mm...g....#',
            '#.R....#..m..m..#.^..#',
            '#....T.#...^^...#..R.#',
            '#......#.R....R.#....#',
            '#..^...#........#....#',
            '######################',
        ],
        start=(2, 11), treasure=(12, 6),
        items=[
            (5, 2, 'red_key'),
            (14, 2, 'blue_key'),
            (19, 11, 'gold_key'),
            (3, 10, 'potion'),
            (5, 4, 'potion'),
            (11, 2, 'potion'),
            (19, 6, 'potion'),
            (10, 11, 'potion'),
            (3, 9, 'gem'),
            (2, 5, 'gem'),
            (9, 2, 'gem'),
            (17, 1, 'gem'),
            (18, 8, 'gem'),
            (13, 8, 'gem'),
        ],
        enemies=[
            ('Spider', 6, 8),
            ('Shaman', 4, 4),
            ('Spider', 4, 2),
            ('Shaman', 12, 2),
            ('Shaman', 18, 2),
            ('Wolf', 10, 3),
            ('Wolf', 16, 3),
            ('Orc', 18, 7),
            ('Orc', 20, 10),
            ('Spider', 20, 5),
            ('Titan', 11, 9),
        ],
        scale=dict(hp=1.7, dmg=1.65, speed=1.2),
        boss_lock=True,
    ),
]

# ==========================================================
# PROCEDURAL TERRAIN ART
# ==========================================================
T = TILE_SIZE
FLOWER_COLORS = [(255, 255, 255), (255, 228, 90), (255, 140, 182), (190, 160, 255), (255, 170, 90)]


def _ground_grass(s, th, rng):
    for _ in range(380):
        col = mix(th['ground'], th['g_hi'] if rng.random() < 0.5 else th['g_lo'], 0.55)
        disc(s, col, rng.randrange(WORLD_W), rng.randrange(WORLD_H), rng.randint(6, 18))
    for _ in range(1600):
        x, y = rng.randrange(WORLD_W), rng.randrange(WORLD_H)
        col = th['g_hi'] if rng.random() < 0.55 else th['g_lo']
        seg(s, col, (x, y), (x + rng.randint(-2, 2), y - rng.randint(3, 6)), 1)
    if th['style'] == 'jungle':                       # fallen leaves
        for _ in range(120):
            col = rng.choice([(112, 84, 46), (146, 104, 44), (92, 70, 40)])
            ell(s, col, rng.randrange(WORLD_W), rng.randrange(WORLD_H), rng.randint(5, 9), rng.randint(3, 5))


def _ground_flagstone(s, th, rng):
    dark = shade(th['ground'], 0.55)
    for ty in range(GRID_HEIGHT):
        for tx in range(GRID_WIDTH):
            px, py = tx * T, ty * T
            box(s, mix(th['g_lo'], th['g_hi'], rng.random()), px, py, T, T)
            if rng.random() < 0.5:
                sx = px + rng.randint(14, 34)
                seg(s, dark, (sx, py), (sx, py + T), 2)
            if rng.random() < 0.3:
                x0, y0 = px + rng.randint(6, 38), py + rng.randint(4, 30)
                polyline(s, dark, [(x0, y0), (x0 + rng.randint(-8, 8), y0 + 7), (x0 + rng.randint(-10, 10), y0 + 15)], 1)
            box(s, dark, px, py, T, T, 2)
            seg(s, th['g_hi'], (px + 3, py + 3), (px + T - 4, py + 3), 1)
    for _ in range(170):                              # creeping moss
        col = mix(th['ground'], th['leaf'][1], rng.uniform(0.4, 0.8))
        disc(s, col, rng.randrange(WORLD_W), rng.randrange(WORLD_H), rng.randint(3, 9))


def _draw_path_cell(s, grid, tx, ty, th, rng):
    px, py = tx * T, ty * T
    box(s, th['dirt'], px, py, T, T)
    for _ in range(16):
        col = th['d_hi'] if rng.random() < 0.5 else th['d_lo']
        disc(s, col, px + rng.randint(2, T - 3), py + rng.randint(2, T - 3), rng.randint(1, 3))
    for _ in range(3):
        x, y = px + rng.randint(4, T - 12), py + rng.randint(4, T - 10)
        ell(s, shade(th['d_lo'], 0.9), x, y + 1, 8, 5)
        ell(s, th['d_hi'], x, y, 8, 4)
    edge = shade(th['dirt'], 0.74)
    for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
        if tile_type(grid, tx + dx, ty + dy) not in PATH_LIKE:
            if dx == 0:
                box(s, edge, px, py if dy < 0 else py + T - 4, T, 4)
            else:
                box(s, edge, px if dx < 0 else px + T - 4, py, 4, T)


def _draw_mud_cell(s, tx, ty, th, rng):
    px, py = tx * T, ty * T
    mud = (86, 62, 40) if th['style'] != 'ruin' else (62, 58, 52)
    for _ in range(3):
        w, h = rng.randint(30, 46), rng.randint(24, 38)
        x, y = px + rng.randint(-2, T - w + 2), py + rng.randint(-2, T - h + 2)
        ell(s, shade(mud, 0.78), x, y, w, h)
        ell(s, mud, x + 2, y + 2, w - 4, h - 5)
    for _ in range(4):
        x, y = px + rng.randint(6, T - 8), py + rng.randint(6, T - 8)
        ell(s, mix(mud, (200, 190, 160), 0.35), x, y, rng.randint(5, 9), 3)
        disc(s, shade(mud, 1.35), x + 2, y + 5, 1)


def _draw_bridge(s, grid, tx, ty):
    px, py = tx * T, ty * T
    wood, wood2, dark = (152, 108, 64), (130, 92, 54), (84, 56, 30)
    horiz = tile_type(grid, tx, ty - 1) == WATER or tile_type(grid, tx, ty + 1) == WATER
    if horiz:                                         # walkway runs left <-> right
        for i in range(6):
            box(s, wood if i % 2 == 0 else wood2, px + i * 8, py, 8, T)
            seg(s, dark, (px + i * 8, py), (px + i * 8, py + T), 1)
        if tile_type(grid, tx, ty - 1) == WATER:
            box(s, dark, px, py, T, 7)
            seg(s, (150, 110, 70), (px, py + 1), (px + T, py + 1), 1)
        if tile_type(grid, tx, ty + 1) == WATER:
            box(s, dark, px, py + T - 7, T, 7)
            seg(s, (150, 110, 70), (px, py + T - 6), (px + T, py + T - 6), 1)
    else:                                             # walkway runs up <-> down
        for i in range(6):
            box(s, wood if i % 2 == 0 else wood2, px, py + i * 8, T, 8)
            seg(s, dark, (px, py + i * 8), (px + T, py + i * 8), 1)
        if tile_type(grid, tx - 1, ty) == WATER:
            box(s, dark, px, py, 7, T)
        if tile_type(grid, tx + 1, ty) == WATER:
            box(s, dark, px + T - 7, py, 7, T)


def _draw_water_cell(s, grid, tx, ty, th, rng, bridge):
    px, py = tx * T, ty * T
    box(s, th['water'], px, py, T, T)
    for _ in range(7):
        col = th['w_dark'] if rng.random() < 0.5 else mix(th['water'], th['w_light'], 0.35)
        ell(s, col, px + rng.randint(0, T - 14), py + rng.randint(0, T - 6), rng.randint(8, 18), rng.randint(3, 6))
    for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
        if tile_type(grid, tx + dx, ty + dy) not in (WATER, BRIDGE):
            if dx == 0:
                yy = py if dy < 0 else py + T - 7
                fy = py + 7 if dy < 0 else py + T - 9
                box(s, th['bank'], px, yy, T, 7)
                box(s, th['w_light'], px, fy, T, 2)
            else:
                xx = px if dx < 0 else px + T - 7
                fx = px + 7 if dx < 0 else px + T - 9
                box(s, th['bank'], xx, py, 7, T)
                box(s, th['w_light'], fx, py, 2, T)
    if bridge:
        _draw_bridge(s, grid, tx, ty)


def _draw_thorn_cell(s, tx, ty, th, rng):
    """A tangled bramble bush: leafy clump, curved thorny canes and berries."""
    cx, cy = tx * T + T // 2, ty * T + T // 2 + 4
    draw_shadow(s, cx, cy + 12, 21, 7, 80)
    base = th['thorn']
    leaf_dark, leaf_mid, leaf_hi = shade(base, 0.6), base, mix(base, (170, 220, 120), 0.35)
    # curved thorny canes sprouting from the middle
    for _ in range(7):
        a = rng.uniform(math.pi * 1.05, math.pi * 1.95) if rng.random() < 0.7 else rng.uniform(0, math.pi)
        ex, ey = cx + math.cos(a) * rng.uniform(13, 20), cy + math.sin(a) * rng.uniform(9, 14) - 2
        mx, my = (cx + ex) / 2 + rng.randint(-5, 5), (cy + ey) / 2 + rng.randint(-5, 3)
        polyline(s, (74, 50, 40), [(cx, cy), (mx, my), (ex, ey)], 3)
        for t in (0.45, 0.75, 1.0):                          # thorns along the cane
            px, py = lerp(cx, ex, t), lerp(cy, ey, t)
            nx, ny = math.cos(a + 1.5), math.sin(a + 1.5)
            poly(s, (226, 210, 170), [(px - nx * 1, py - ny * 1), (px + nx * 1, py + ny * 1),
                                      (px + math.cos(a + 0.6) * 6, py + math.sin(a + 0.6) * 6)])
    # leafy clump
    for _ in range(11):
        lx, ly = cx + rng.randint(-14, 14), cy + rng.randint(-9, 7)
        r = rng.randint(5, 8)
        disc(s, leaf_dark, lx, ly + 1, r + 1)
        disc(s, leaf_mid if rng.random() < 0.6 else leaf_hi, lx, ly, r)
    for _ in range(3):
        disc(s, (214, 50, 74), cx + rng.randint(-12, 12), cy + rng.randint(-8, 5), 2)
        disc(s, (255, 150, 160), cx + rng.randint(-12, 12), cy + rng.randint(-8, 5), 1)


def _draw_decor(s, tx, ty, th, rng):
    px, py = tx * T, ty * T
    r = rng.random()
    style = th['style']

    def pt():
        return px + rng.randint(8, T - 8), py + rng.randint(10, T - 6)
    if style == 'forest':
        if r < 0.32:
            for _ in range(rng.randint(1, 3)):
                x, y = pt()
                col = rng.choice(FLOWER_COLORS)
                seg(s, (50, 120, 50), (x, y), (x, y + 5), 1)
                for ox, oy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
                    disc(s, col, x + ox, y + oy, 2)
                disc(s, (250, 200, 40), x, y, 1)
        elif r < 0.46:
            x, y = pt()
            for ox in (-4, 0, 4):
                disc(s, (40, 120, 52), x + ox, y - (2 if ox == 0 else 0), 3)
        elif r < 0.50:
            x, y = pt()
            ell(s, (110, 114, 120), x - 4, y, 9, 6)
            ell(s, (150, 154, 160), x - 3, y, 6, 3)
    elif style == 'jungle':
        if r < 0.22:                                  # fern
            x, y = pt()
            for i in range(7):
                a = -math.pi / 2 + (i - 3) * 0.42
                end = (x + math.cos(a) * 11, y + math.sin(a) * 9)
                seg(s, (36, 128, 56), (x, y), end, 2)
                seg(s, (80, 178, 84), (x, y), end, 1)
        elif r < 0.30:                                # toadstool
            x, y = pt()
            box(s, (232, 222, 200), x - 1, y, 3, 5)
            ell(s, (200, 50, 50), x - 5, y - 4, 10, 7)
            disc(s, (255, 255, 255), x - 2, y - 2, 1)
            disc(s, (255, 255, 255), x + 2, y - 1, 1)
        elif r < 0.38:                                # broad leaf
            x, y = pt()
            poly(s, (30, 124, 52), [(x - 9, y), (x, y - 5), (x + 9, y), (x, y + 5)])
            seg(s, (90, 190, 90), (x - 8, y), (x + 8, y), 1)
        elif r < 0.43:                                # jungle flower
            x, y = pt()
            for a in range(5):
                disc(s, (255, 130, 40), x + math.cos(a * 1.256) * 3, y + math.sin(a * 1.256) * 3, 2)
            disc(s, (255, 230, 90), x, y, 1)
    else:
        if r < 0.25:
            x, y = pt()
            for ox in (-3, 0, 3):
                disc(s, (52, 112, 70), x + ox, y - (1 if ox == 0 else 0), 3)
        elif r < 0.36:
            x, y = pt()
            poly(s, (120, 122, 118), [(x - 4, y + 2), (x - 1, y - 3), (x + 4, y - 1), (x + 3, y + 3)])
        elif r < 0.41:                                # glowing mushroom
            x, y = pt()
            draw_glow(s, x, y, 10, (90, 255, 230), 60)
            box(s, (200, 220, 215), x - 1, y, 2, 4)
            ell(s, (90, 240, 220), x - 4, y - 3, 8, 5)


def build_ground(grid, th, seed):
    """Whole-level ground picture (grass/stone + paths + water + mud + thorns + decor)."""
    rng = random.Random(seed)
    s = pygame.Surface((WORLD_W, WORLD_H))
    s.fill(th['ground'])
    if th['style'] == 'ruin':
        _ground_flagstone(s, th, rng)
    else:
        _ground_grass(s, th, rng)
    for ty in range(GRID_HEIGHT):
        for tx in range(GRID_WIDTH):
            t = grid[ty][tx]
            if t in PATH_LIKE and t != BRIDGE:
                _draw_path_cell(s, grid, tx, ty, th, rng)
            elif t == MUD:
                _draw_mud_cell(s, tx, ty, th, rng)
            elif t in (WATER, BRIDGE):
                _draw_water_cell(s, grid, tx, ty, th, rng, t == BRIDGE)
            elif t == THORN:
                _draw_thorn_cell(s, tx, ty, th, rng)
            elif t == WALL:
                box(s, th['w_dk'], tx * T, ty * T, T, T)
            elif t == GRASS:
                _draw_decor(s, tx, ty, th, rng)
    return s


# ----------------------------------------------------------
# Walls (static, drawn one row at a time so heroes can walk "behind" them)
# ----------------------------------------------------------
def _wall_forest(layer, tx, ty, grid, th, rng):
    ox, oy = tx * T, OVERHANG
    box(layer, th['w_dk'], ox, oy, T, T)
    spots = [(ox + rng.randint(5, T - 5), oy + rng.randint(6, T + 1), rng.randint(13, 19)) for _ in range(6)]
    if tile_type(grid, tx, ty - 1) != WALL:
        spots += [(ox + rng.randint(4, T - 4), oy + rng.randint(-2, 8), rng.randint(13, 18)) for _ in range(3)]
    spots.sort(key=lambda p: p[1])
    for x, y, r in spots:
        tone = th['wall'] if rng.random() < 0.5 else th['w_mid']
        disc(layer, shade(tone, 0.6), x, y + 1, r + 1)
        disc(layer, tone, x, y, r)
        disc(layer, mix(tone, th['w_hi'], 0.55), x - r // 3, y - r // 3, max(3, r // 2))
    if th['style'] == 'jungle':
        for _ in range(2):                            # hanging vines
            vx, vy = ox + rng.randint(6, T - 6), oy + rng.randint(-4, 10)
            pts = [(vx + math.sin(i * 0.9) * 2, vy + i * 3) for i in range(rng.randint(5, 10))]
            polyline(layer, (34, 112, 46), pts, 2)
            for i in range(1, len(pts), 2):
                disc(layer, (96, 196, 84), pts[i][0], pts[i][1], 2)
        if rng.random() < 0.4:                        # tropical flower
            fx, fy = ox + rng.randint(8, T - 8), oy + rng.randint(2, T - 12)
            disc(layer, (236, 84, 70), fx, fy, 4)
            disc(layer, (255, 224, 90), fx, fy, 2)


def _wall_ruin(layer, tx, ty, grid, th, rng):
    ox, oy = tx * T, OVERHANG
    box(layer, th['wall'], ox, oy, T, T)
    bh = T // 4
    for r in range(4):
        by = oy + r * bh
        off = 0 if r % 2 == 0 else 12
        for bx in range(-24, T + 24, 24):
            x0, x1 = max(ox + bx + off, ox), min(ox + bx + off + 24, ox + T)
            if x1 - x0 <= 1:
                continue
            col = mix(th['wall'], th['w_hi'] if rng.random() < 0.5 else th['w_dk'], rng.random() * 0.35)
            box(layer, col, x0, by, x1 - x0, bh)
            box(layer, th['w_dk'], x0, by, x1 - x0, bh, 1)
    if tile_type(grid, tx, ty - 1) != WALL:
        cap = 14
        box(layer, th['w_hi'], ox, oy - cap, T, cap)
        box(layer, th['w_dk'], ox, oy - cap, T, cap, 1)
        seg(layer, mix(th['w_hi'], (255, 255, 255), 0.3), (ox + 1, oy - cap + 1), (ox + T - 2, oy - cap + 1), 1)
        for _ in range(rng.randint(1, 3)):
            disc(layer, mix(th['leaf'][0], th['leaf'][2], rng.random()), ox + rng.randint(4, T - 4),
                 oy - rng.randint(3, cap - 3), rng.randint(3, 6))
    box(layer, shade(th['wall'], 0.55), ox, oy + T - 4, T, 4)
    for _ in range(rng.randint(0, 2)):                # moss and vines on the face
        x = ox + rng.randint(4, T - 4)
        polyline(layer, th['leaf'][1], [(x, oy), (x + 2, oy + 7), (x - 1, oy + 14), (x + 1, oy + rng.randint(18, 26))], 2)
    if rng.random() < 0.3:
        x0, y0 = ox + rng.randint(6, T - 12), oy + rng.randint(4, 20)
        polyline(layer, th['w_dk'], [(x0, y0), (x0 + 4, y0 + 6), (x0 + 1, y0 + 12)], 1)


def build_wall_layers(grid, th, seed):
    rng = random.Random(seed + 1)
    layers = {}
    for ty in range(GRID_HEIGHT):
        cells = [tx for tx in range(GRID_WIDTH) if grid[ty][tx] == WALL]
        if not cells:
            continue
        layer = new_surf(WORLD_W, T + OVERHANG)
        for tx in cells:
            if th['style'] == 'ruin':
                _wall_ruin(layer, tx, ty, grid, th, rng)
            else:
                _wall_forest(layer, tx, ty, grid, th, rng)
        layers[ty] = layer
    return layers


# ----------------------------------------------------------
# Tall sprites: trees, rocks, gates
# ----------------------------------------------------------
def _frond(s, x0, y0, ang, length, col, vein):
    n = 9
    mid = []
    for i in range(n + 1):
        t = i / n
        mid.append((x0 + math.cos(ang) * length * t,
                    y0 + math.sin(ang) * length * t * 0.55 + length * 0.55 * t * t))
    left, right = [], []
    for i, (x, y) in enumerate(mid):
        if i < n:
            dx, dy = mid[i + 1][0] - x, mid[i + 1][1] - y
        else:
            dx, dy = x - mid[i - 1][0], y - mid[i - 1][1]
        d = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / d, dx / d
        w = 1.0 + 5.0 * math.sin(math.pi * min(1.0, i / n * 1.05))
        left.append((x + nx * w, y + ny * w))
        right.append((x - nx * w, y - ny * w))
    poly(s, col, left + right[::-1])
    polyline(s, vein, mid, 1)


def _make_oak(th, rng):
    w, h = 64, 84
    s = new_surf(w, h)
    cx, base = w // 2, h - 6
    draw_shadow(s, cx, base - 2, 22, 8, 100)
    tr = th['trunk']
    poly(s, tr, [(cx - 10, base), (cx - 4, base - 26), (cx + 4, base - 26), (cx + 10, base)])
    poly(s, shade(tr, 0.68), [(cx + 2, base), (cx + 3, base - 26), (cx + 4, base - 26), (cx + 10, base)])
    seg(s, shade(tr, 0.6), (cx - 2, base - 6), (cx - 1, base - 20), 1)
    d, m, l = th['leaf']
    blobs = [(cx, base - 46, 22), (cx - 14, base - 36, 15), (cx + 14, base - 36, 15), (cx - 3, base - 54, 15)]
    for bx, by, br in blobs:
        disc(s, shade(d, 0.75), bx, by + 1, br + 1)
        disc(s, d, bx, by, br)
    for bx, by, br in blobs:
        disc(s, m, bx - 2, by - 3, br * 0.78)
    for bx, by, br in blobs:
        disc(s, l, bx - 4, by - 6, br * 0.42)
    for _ in range(16):
        a, r = rng.uniform(0, 2 * math.pi), rng.uniform(0, 20)
        disc(s, mix(m, l, rng.random()), cx + math.cos(a) * r, base - 46 + math.sin(a) * r * 0.8, 2)
    if th['style'] == 'forest' and rng.random() < 0.6:          # apples
        for _ in range(4):
            disc(s, (214, 56, 52), cx + rng.randint(-16, 16), base - 44 + rng.randint(-10, 12), 2)
    if th['style'] == 'ruin':                                     # hanging vines + glowing spores
        for _ in range(4):
            vx = cx + rng.randint(-16, 16)
            polyline(s, (50, 120, 90), [(vx, base - 36), (vx + 2, base - 28), (vx - 1, base - 20)], 2)
            draw_glow(s, vx + rng.randint(-2, 2), base - 22, 6, (90, 255, 220), 60)
    return s


def _make_palm(th, rng):
    w, h = 64, 84
    s = new_surf(w, h)
    cx, base = w // 2, h - 6
    draw_shadow(s, cx, base - 1, 20, 7, 100)
    lean = rng.choice((-1, 1)) * rng.randint(3, 8)
    pts = [(cx + lean * (i / 8) ** 2 * 2, base - (i / 8) * 46) for i in range(9)]
    tr = th['trunk']
    for i in range(8):
        seg(s, shade(tr, 0.68), pts[i], pts[i + 1], 10 - i // 2)
    for i in range(8):
        seg(s, tr, (pts[i][0] - 1, pts[i][1]), (pts[i + 1][0] - 1, pts[i + 1][1]), 7 - i // 3)
        seg(s, shade(tr, 0.6), (pts[i][0] - 4, pts[i][1]), (pts[i][0] + 3, pts[i][1]), 1)
    top = pts[-1]
    d, m, l = th['leaf']
    for k in range(9):
        a = k * 2 * math.pi / 9 + rng.uniform(-0.2, 0.2)
        _frond(s, top[0], top[1], a, rng.randint(21, 28), d if k % 2 else m, l)
    for ox in (-3, 3):
        disc(s, (86, 58, 32), top[0] + ox, top[1] + 4, 3)
    return s


def make_tree_sprite(th, rng):
    return _make_palm(th, rng) if th['style'] == 'jungle' else _make_oak(th, rng)


def make_rock_sprite(th, rng):
    w, h = 56, 56
    s = new_surf(w, h)
    cx, base = w // 2, h - 6
    draw_shadow(s, cx, base - 3, 22, 8, 100)
    col = th['rock']
    if th['style'] == 'ruin':                                     # broken pillar
        box(s, shade(col, 0.6), cx - 12, base - 34, 24, 34)
        box(s, col, cx - 11, base - 34, 22, 34)
        for fx in (-6, 0, 6):
            seg(s, shade(col, 0.72), (cx + fx, base - 32), (cx + fx, base - 4), 1)
        poly(s, mix(col, (255, 255, 255), 0.18), [(cx - 11, base - 34), (cx - 6, base - 41), (cx - 2, base - 35),
                                                    (cx + 4, base - 43), (cx + 11, base - 34)])
        box(s, shade(col, 0.8), cx - 14, base - 6, 28, 6)
        for _ in range(3):
            disc(s, th['leaf'][1], cx + rng.randint(-12, 12), base - rng.randint(2, 30), rng.randint(2, 4))
        disc(s, col, cx + 17, base - 3, 3)
        disc(s, shade(col, 0.8), cx - 17, base - 2, 2)
        return s
    pts = []
    cy = base - 18
    for i in range(9):
        a = i * 2 * math.pi / 9 + rng.uniform(-0.15, 0.15)
        r = rng.uniform(16, 21)
        pts.append((cx + math.cos(a) * r, cy + math.sin(a) * r * 0.78))
    poly(s, shade(col, 0.6), [(x + 1, y + 2) for x, y in pts])
    poly(s, col, pts)
    poly(s, mix(col, (255, 255, 255), 0.25), [(cx + (x - cx) * 0.62 - 3, cy + (y - cy) * 0.55 - 4) for x, y in pts])
    for _ in range(2):
        x0, y0 = cx + rng.randint(-8, 8), cy + rng.randint(-2, 8)
        polyline(s, shade(col, 0.5), [(x0, y0), (x0 + rng.randint(-5, 5), y0 + 5), (x0 + rng.randint(-6, 6), y0 + 10)], 1)
    if th['style'] == 'jungle':                                   # mossy top
        for _ in range(4):
            disc(s, th['leaf'][1], cx + rng.randint(-10, 10), cy - rng.randint(6, 12), rng.randint(3, 5))
    return s


def make_door_sprite(th, color_name):
    w, h = T, T + OVERHANG
    s = new_surf(w, h)
    key = KEY_COLORS[color_name]
    cx, cy = w // 2, OVERHANG + T // 2
    if th['style'] == 'ruin':
        box(s, th['w_dk'], 0, 0, w, h)
        box(s, th['wall'], 3, 3, w - 6, h - 3)
        box(s, th['w_hi'], 3, 3, w - 6, 5)
        for by in range(OVERHANG + 6, h - 4, 12):
            seg(s, th['w_dk'], (4, by), (w - 5, by), 1)
        draw_glow(s, cx, cy, 22, key, 90)
        disc(s, key, cx, cy, 10, 3)
        seg(s, key, (cx, cy - 15), (cx, cy + 15), 2)
        seg(s, key, (cx - 9, cy), (cx + 9, cy), 2)
        box(s, key, 3, 3, w - 6, h - 3, 2)
    else:
        post = (88, 58, 30)
        box(s, th['w_dk'], 0, 4, w, h - 4)
        for i in range(7):
            box(s, (130, 90, 50) if i % 2 == 0 else (112, 76, 40), 10 + i * 4, 12, 4, h - 12)
        box(s, post, 0, 4, 10, h - 4)
        box(s, post, w - 10, 4, 10, h - 4)
        seg(s, shade(post, 1.4), (2, 6), (2, h - 3), 1)
        seg(s, shade(post, 1.4), (w - 8, 6), (w - 8, h - 3), 1)
        box(s, post, 0, 4, w, 10)
        seg(s, shade(post, 1.4), (1, 6), (w - 2, 6), 1)
        for by in (OVERHANG + 8, OVERHANG + T - 14):
            box(s, (58, 60, 68), 10, by, 28, 4)
        box(s, key, 10, 14, 28, h - 14, 2)
        draw_glow(s, cx, cy, 16, key, 80)
        disc(s, (50, 52, 60), cx, cy, 8)
        disc(s, key, cx, cy, 5)
        box(s, (20, 20, 24), cx - 1, cy - 1, 2, 5)
        if th['style'] == 'jungle':
            for vx in (4, w - 5):
                polyline(s, (34, 112, 46), [(vx, 4), (vx + 3, 16), (vx - 2, 28), (vx + 2, 40)], 2)
                disc(s, (96, 196, 84), vx + 1, 24, 2)
    return s


class SpriteSet:
    """All the tall pre-rendered terrain sprites for one theme."""

    def __init__(self, th, seed):
        rng = random.Random(seed + 7)
        self.trees = [make_tree_sprite(th, rng) for _ in range(3)]
        self.rocks = [make_rock_sprite(th, rng) for _ in range(3)]
        self.doors = {DOOR_RED: make_door_sprite(th, 'red'),
                      DOOR_BLUE: make_door_sprite(th, 'blue'),
                      DOOR_GOLD: make_door_sprite(th, 'gold')}

    def draw(self, surface, tile, tx, ty):
        if tile == TREE:
            spr, pad = self.trees[(tx * 7 + ty * 13) % 3], 6
        elif tile == ROCK:
            spr, pad = self.rocks[(tx * 5 + ty * 11) % 3], 6
        else:
            spr, pad = self.doors[tile], 0
        x = tx * T + T // 2 - spr.get_width() // 2
        y = (ty + 1) * T - spr.get_height() + pad
        surface.blit(spr, (x, y))


def build_vignette(th):
    """Dark edges + colour grading overlay (pre-rendered once per level)."""
    s = new_surf(WORLD_W, WORLD_H)
    tint = th['tint']
    s.fill(tint)
    steps = 46
    for i in range(steps):
        a = max(int(th['vign'] * (1 - i / steps) ** 2), tint[3])
        pygame.draw.rect(s, (0, 0, 0, a), (i, i, WORLD_W - 2 * i, WORLD_H - 2 * i), 1)
    if th['style'] == 'jungle':                       # soft sunbeams through the canopy
        for x0 in (160, 430, 700, 930):
            pygame.draw.polygon(s, (255, 255, 190, 16), [(x0, 0), (x0 + 70, 0), (x0 + 330, WORLD_H), (x0 + 170, WORLD_H)])
    return s


# ----------------------------------------------------------
# Treasure chest & item icons
# ----------------------------------------------------------
def draw_treasure_chest(surface, x, y, tick, locked=False):
    cx, cy = int(x), int(y)
    draw_shadow(surface, cx, cy + 15, 25, 9)
    if locked:
        draw_glow(surface, cx, cy, 36, (142, 68, 173), 60 + int(20 * math.sin(tick * 0.08)))
    else:
        draw_glow(surface, cx, cy, 38, (255, 215, 90), 50 + int(30 * (0.5 + 0.5 * math.sin(tick * 0.07))))
        for ox, oy in ((-16, 12), (-10, 15), (13, 13), (18, 9), (4, 16)):
            disc(surface, (241, 196, 15), cx + ox, cy + oy, 3)
            disc(surface, (255, 236, 130), cx + ox - 1, cy + oy - 1, 1)
    wood, wood_d, band = (128, 70, 26), (74, 38, 12), (230, 190, 60)
    box(surface, wood_d, cx - 20, cy - 4, 40, 21, r=4)
    box(surface, wood, cx - 19, cy - 3, 38, 19, r=4)
    box(surface, (146, 84, 34), cx - 20, cy - 17, 40, 15, r=6)          # lid
    box(surface, wood_d, cx - 20, cy - 17, 40, 15, 2, r=6)
    for bx in (-13, 9):
        box(surface, band, cx + bx, cy - 17, 5, 34)
    box(surface, band, cx - 20, cy - 4, 40, 3)
    for sx in (-17, 15):
        disc(surface, (255, 236, 130), cx + sx, cy + 12, 1)
    box(surface, band, cx - 5, cy - 8, 10, 11, r=2)
    disc(surface, (30, 20, 10), cx, cy - 3, 2)
    if locked:                                        # chains and purple seal
        seg(surface, (150, 150, 165), (cx - 22, cy - 15), (cx + 22, cy + 15), 3)
        seg(surface, (150, 150, 165), (cx + 22, cy - 15), (cx - 22, cy + 15), 3)
        disc(surface, (142, 68, 173), cx, cy, 6)
        disc(surface, (214, 160, 240), cx, cy, 3)


def draw_key_icon(surface, x, y, color, size=1.0):
    x, y = int(x), int(y)
    disc(surface, color, x, y - 5 * size, 5 * size, 2)
    seg(surface, color, (x, y), (x, y + 9 * size), 3)
    seg(surface, color, (x, y + 8 * size), (x + 4 * size, y + 8 * size), 2)
    seg(surface, color, (x, y + 5 * size), (x + 3 * size, y + 5 * size), 2)


def draw_potion_icon(surface, x, y, size=1.0):
    x, y = int(x), int(y)
    disc(surface, (226, 60, 70), x, y + 2 * size, 8 * size)
    disc(surface, (255, 150, 150), x - 3 * size, y - size, 2 * size)
    box(surface, (222, 226, 232), x - 3 * size, y - 11 * size, 6 * size, 6 * size)
    box(surface, (150, 100, 60), x - 3 * size, y - 13 * size, 6 * size, 3 * size)
    disc(surface, (255, 255, 255), x - 3 * size, y + 5 * size, 1)


def draw_gem_icon(surface, x, y, size=1.0):
    x, y = int(x), int(y)
    poly(surface, (60, 210, 200), [(x - 8 * size, y - 2 * size), (x - 4 * size, y - 8 * size), (x + 4 * size, y - 8 * size),
                                   (x + 8 * size, y - 2 * size), (x, y + 8 * size)])
    poly(surface, (170, 255, 245), [(x - 4 * size, y - 8 * size), (x + 4 * size, y - 8 * size), (x + 1 * size, y - 2 * size),
                                    (x - 3 * size, y - 2 * size)])
    poly(surface, (30, 150, 150), [(x + 8 * size, y - 2 * size), (x, y + 8 * size), (x + 1 * size, y - 2 * size)])


def draw_heart_icon(surface, x, y, color=(231, 76, 60), size=1.0):
    x, y = int(x), int(y)
    disc(surface, color, x - 4 * size, y - 2 * size, 5 * size)
    disc(surface, color, x + 4 * size, y - 2 * size, 5 * size)
    poly(surface, color, [(x - 9 * size, y), (x + 9 * size, y), (x, y + 10 * size)])
    disc(surface, (255, 190, 190), x - 5 * size, y - 4 * size, 1.5 * size)
# ==========================================================
# THE HERO  (3/4-view knight: helmet + plume, cape, shield, boots, sword)
# ==========================================================
SKIN = (238, 198, 158)
STEEL, STEEL_D = (178, 188, 204), (88, 98, 118)
TUNIC, TUNIC_D = (56, 112, 200), (26, 58, 128)
CAPE, CAPE_D = (184, 38, 54), (112, 20, 34)
LEATHER = (116, 74, 36)
PANTS = (62, 56, 76)


def _leg(s, x, y, f=1.0):
    box(s, shade(PANTS, f), x, y, 7, 9, r=2)
    box(s, shade(LEATHER, f), x - 1, y + 8, 9, 6, r=2)
    box(s, shade(LEATHER, 0.55 * f), x - 1, y + 8, 9, 6, 1, r=2)


def _pauldron(s, x, y):
    disc(s, STEEL_D, x, y, 6)
    disc(s, STEEL, x, y, 5)
    disc(s, (236, 240, 248), x - 1, y - 2, 2)


def _arm(s, x, y, hand=True):
    box(s, TUNIC, x, y, 6, 12, r=3)
    box(s, TUNIC_D, x, y, 6, 12, 1, r=3)
    if hand:
        disc(s, SKIN, x + 3, y + 13, 3)


def _hero_front(s, step, bob, oy):
    poly(s, CAPE_D, [(13, oy + 28 + bob), (35, oy + 28 + bob), (39, oy + 50), (9, oy + 50)])
    poly(s, CAPE, [(15, oy + 28 + bob), (33, oy + 28 + bob), (36, oy + 48), (12, oy + 48)])
    _leg(s, 16, oy + 42 + step * 3)
    _leg(s, 25, oy + 42 - step * 3)
    box(s, TUNIC, 14, oy + 24 + bob, 20, 20, r=5)
    box(s, TUNIC_D, 14, oy + 24 + bob, 20, 20, 2, r=5)
    box(s, STEEL, 17, oy + 26 + bob, 14, 11, r=3)
    box(s, STEEL_D, 17, oy + 26 + bob, 14, 11, 1, r=3)
    seg(s, (240, 244, 252), (19, oy + 28 + bob), (19, oy + 34 + bob), 1)
    poly(s, GOLD, [(24, oy + 28 + bob), (27, oy + 31 + bob), (24, oy + 35 + bob), (21, oy + 31 + bob)])
    box(s, LEATHER, 14, oy + 38 + bob, 20, 4)
    box(s, GOLD, 22, oy + 38 + bob, 4, 4)
    _arm(s, 8, oy + 27 + bob - step)
    _arm(s, 34, oy + 27 + bob + step)
    # kite shield on the viewer-left arm
    poly(s, STEEL_D, [(1, oy + 31 + bob), (12, oy + 29 + bob), (12, oy + 42 + bob), (6, oy + 49 + bob), (1, oy + 42 + bob)])
    poly(s, TUNIC, [(3, oy + 32 + bob), (10, oy + 31 + bob), (10, oy + 41 + bob), (6, oy + 46 + bob), (3, oy + 41 + bob)])
    seg(s, GOLD, (6, oy + 32 + bob), (6, oy + 45 + bob), 2)
    seg(s, GOLD, (3, oy + 37 + bob), (10, oy + 37 + bob), 2)
    _pauldron(s, 13, oy + 27 + bob)
    _pauldron(s, 35, oy + 27 + bob)
    hx, hy = 24, oy + 15 + bob
    box(s, SKIN, 21, hy + 9, 6, 5)
    disc(s, STEEL_D, hx, hy, 12)
    disc(s, STEEL, hx, hy, 11)
    disc(s, (214, 222, 234), hx - 3, hy - 5, 4)
    box(s, SKIN, hx - 7, hy - 1, 14, 11, r=4)
    seg(s, STEEL_D, (hx - 8, hy - 2), (hx + 8, hy - 2), 2)
    box(s, STEEL, hx - 1, hy - 3, 3, 8)
    for ex in (hx - 4, hx + 4):
        ell(s, (30, 34, 48), ex - 1, hy + 2, 3, 4)
        disc(s, (255, 255, 255), ex, hy + 3, 1)
    seg(s, (160, 96, 86), (hx - 2, hy + 8), (hx + 2, hy + 8), 1)
    poly(s, CAPE, [(hx - 2, hy - 10), (hx + 3, hy - 17), (hx + 11, hy - 15), (hx + 12, hy - 8), (hx + 5, hy - 9)])
    polyline(s, CAPE_D, [(hx - 1, hy - 10), (hx + 4, hy - 16), (hx + 11, hy - 14)], 1)


def _hero_back(s, step, bob, oy):
    _leg(s, 16, oy + 42 + step * 3)
    _leg(s, 25, oy + 42 - step * 3)
    box(s, TUNIC, 14, oy + 24 + bob, 20, 20, r=5)
    _arm(s, 8, oy + 27 + bob - step)
    _arm(s, 34, oy + 27 + bob + step)
    poly(s, CAPE_D, [(14, oy + 26 + bob), (34, oy + 26 + bob), (38, oy + 53), (10, oy + 53)])
    poly(s, CAPE, [(16, oy + 26 + bob), (32, oy + 26 + bob), (35, oy + 51), (13, oy + 51)])
    seg(s, CAPE_D, (24, oy + 28 + bob), (24, oy + 51), 1)
    seg(s, CAPE_D, (19, oy + 30 + bob), (18, oy + 50), 1)
    seg(s, CAPE_D, (29, oy + 30 + bob), (30, oy + 50), 1)
    disc(s, STEEL_D, 24, oy + 36 + bob, 8)                    # round shield on the back
    disc(s, STEEL, 24, oy + 36 + bob, 7)
    disc(s, GOLD, 24, oy + 36 + bob, 2)
    _pauldron(s, 13, oy + 27 + bob)
    _pauldron(s, 35, oy + 27 + bob)
    hx, hy = 24, oy + 15 + bob
    box(s, SKIN, 21, hy + 9, 6, 5)
    disc(s, STEEL_D, hx, hy, 12)
    disc(s, STEEL, hx, hy, 11)
    seg(s, STEEL_D, (hx, hy - 10), (hx, hy + 9), 2)
    for rx in (-6, 6):
        disc(s, (226, 232, 242), hx + rx, hy + 2, 1)
    poly(s, CAPE, [(hx - 4, hy - 10), (hx, hy - 18), (hx + 8, hy - 16), (hx + 9, hy - 8), (hx + 3, hy - 9)])
    polyline(s, CAPE_D, [(hx - 3, hy - 10), (hx + 1, hy - 17), (hx + 8, hy - 15)], 1)


def _hero_side(s, step, bob, oy):
    near_dx, far_dx = step * 4, -step * 4
    fl = step * 2
    _leg(s, 21 + far_dx, oy + 42, 0.7)
    poly(s, CAPE_D, [(18, oy + 27 + bob), (25, oy + 27 + bob), (12 - fl, oy + 52), (3 - fl, oy + 46)])
    poly(s, CAPE, [(19, oy + 28 + bob), (24, oy + 28 + bob), (14 - fl, oy + 49), (6 - fl, oy + 45)])
    _leg(s, 21 + near_dx, oy + 42)
    box(s, TUNIC, 16, oy + 24 + bob, 17, 20, r=5)
    box(s, TUNIC_D, 16, oy + 24 + bob, 17, 20, 2, r=5)
    box(s, STEEL, 24, oy + 26 + bob, 8, 11, r=3)
    box(s, STEEL_D, 24, oy + 26 + bob, 8, 11, 1, r=3)
    box(s, LEATHER, 16, oy + 38 + bob, 17, 4)
    box(s, GOLD, 27, oy + 38 + bob, 4, 4)
    _arm(s, 21 - step * 3, oy + 27 + bob, hand=False)
    disc(s, STEEL_D, 27 - step * 3, oy + 36 + bob, 8)         # round shield held in front
    disc(s, TUNIC, 27 - step * 3, oy + 36 + bob, 6)
    disc(s, GOLD, 27 - step * 3, oy + 36 + bob, 2)
    _pauldron(s, 24, oy + 27 + bob)
    hx, hy = 25, oy + 15 + bob
    box(s, SKIN, 22, hy + 9, 6, 5)
    disc(s, STEEL_D, hx, hy, 12)
    disc(s, STEEL, hx, hy, 11)
    box(s, SKIN, hx, hy - 1, 11, 11, r=4)
    seg(s, STEEL_D, (hx - 1, hy - 2), (hx + 11, hy - 2), 2)
    box(s, STEEL, hx + 8, hy - 3, 3, 8)
    ell(s, (30, 34, 48), hx + 5, hy + 2, 3, 4)
    disc(s, (255, 255, 255), hx + 6, hy + 3, 1)
    seg(s, (160, 96, 86), (hx + 5, hy + 8), (hx + 9, hy + 8), 1)
    disc(s, (214, 222, 234), hx - 5, hy - 5, 3)
    poly(s, CAPE, [(hx - 3, hy - 10), (hx - 8 - fl, hy - 16), (hx - 17 - fl, hy - 14), (hx - 19 - fl, hy - 7), (hx - 10, hy - 8)])
    polyline(s, CAPE_D, [(hx - 4, hy - 10), (hx - 10 - fl, hy - 15), (hx - 18 - fl, hy - 12)], 1)


def build_hero_frame(facing, f):
    flip = facing == 'left'
    base = 'right' if flip else facing
    s = new_surf(48, 66)
    step = (0, 1, 0, -1)[f % 4]
    bob = 1 if f % 2 == 1 else 0
    if base == 'down':
        _hero_front(s, step, bob, 4)
    elif base == 'up':
        _hero_back(s, step, bob, 4)
    else:
        _hero_side(s, step, bob, 4)
    if flip:
        s = pygame.transform.flip(s, True, False)
    return s


_HERO_CACHE = {}


def hero_sprite(facing, f, hurt):
    key = (facing, f, hurt)
    spr = _HERO_CACHE.get(key)
    if spr is None:
        spr = build_hero_frame(facing, f)
        if hurt:
            spr = spr.copy()
            spr.fill((130, 30, 30, 0), special_flags=pygame.BLEND_RGB_ADD)
        _HERO_CACHE[key] = spr
    return spr


def draw_sword(surface, hx, hy, ang, length=36):
    dx, dy = math.cos(ang), math.sin(ang)
    nx, ny = -dy, dx
    bx, by = hx + dx * 4, hy + dy * 4
    tx, ty = hx + dx * length, hy + dy * length
    seg(surface, LEATHER, (hx - dx * 7, hy - dy * 7), (hx + dx * 2, hy + dy * 2), 4)
    disc(surface, GOLD, hx - dx * 8, hy - dy * 8, 3)
    poly(surface, (84, 94, 112), [(bx + nx * 4, by + ny * 4), (tx + nx * 2, ty + ny * 2), (tx + dx * 6, ty + dy * 6),
                                  (tx - nx * 2, ty - ny * 2), (bx - nx * 4, by - ny * 4)])
    poly(surface, (214, 224, 238), [(bx + nx * 2.6, by + ny * 2.6), (tx + nx * 1.2, ty + ny * 1.2), (tx + dx * 4, ty + dy * 4),
                                    (tx - nx * 1.2, ty - ny * 1.2), (bx - nx * 2.6, by - ny * 2.6)])
    seg(surface, (255, 255, 255), (bx, by), (tx, ty), 1)
    seg(surface, GOLD, (hx + dx * 3 + nx * 7, hy + dy * 3 + ny * 7), (hx + dx * 3 - nx * 7, hy + dy * 3 - ny * 7), 4)


SWORD_REST = -2.3


def sword_offset(p):
    """Angle offset of the blade relative to the aim direction, p = swing progress 0..1."""
    if p <= 0:
        return SWORD_REST
    if p < 0.25:
        return lerp(SWORD_REST, -1.5, p / 0.25)
    if p < 0.7:
        q = (p - 0.25) / 0.45
        return lerp(-1.5, 1.4, q * q * (3 - 2 * q))
    return lerp(1.4, SWORD_REST, (p - 0.7) / 0.3)


def draw_slash_trail(surface, hx, hy, ang, p):
    """Translucent crescent that follows the blade during the strike phase."""
    if not (0.25 < p < 0.85):
        return
    cur = sword_offset(p)
    start = -1.5
    if cur <= start + 0.05:
        return
    size = 150
    tmp = new_surf(size, size)
    c = size // 2
    n = 12
    outer = [(c + math.cos(ang + start + (cur - start) * i / n) * 60, c + math.sin(ang + start + (cur - start) * i / n) * 60)
             for i in range(n + 1)]
    inner = [(c + math.cos(ang + start + (cur - start) * i / n) * 24, c + math.sin(ang + start + (cur - start) * i / n) * 24)
             for i in range(n, -1, -1)]
    fade = 1.0 if p < 0.7 else (0.85 - p) / 0.15
    pygame.draw.polygon(tmp, (255, 255, 255, int(95 * fade)), [(int(x), int(y)) for x, y in outer + inner])
    pygame.draw.lines(tmp, (255, 255, 255, int(230 * fade)), False, [(int(x), int(y)) for x, y in outer], 3)
    surface.blit(tmp, (int(hx - c), int(hy - c)))
# ==========================================================
# MONSTER ART  (drawn each frame on a scratch surface so we can flash / tint them)
# f = +1 when facing right, -1 when facing left.
# ==========================================================
WINDUP_STATES = ('windup', 'slam_windup', 'roar')


def _eye(s, x, y, r, f, white=(255, 255, 255), pupil=(20, 20, 30)):
    disc(s, white, x, y, r)
    disc(s, pupil, x + f * max(1, r // 3), y, max(1, r // 2))


def attack_pose(e, rest, raised, slam):
    if e.state in WINDUP_STATES:
        return lerp(rest, raised, e.windup_ratio)
    if e.state == 'recover':
        return lerp(rest, slam, clamp(e.state_t / max(1, e.state_len), 0, 1))
    return rest


def draw_slime(s, cx, cy, f, e, tick):
    col = {0: (98, 208, 94), 1: (60, 178, 158), 2: (156, 114, 224)}.get(e.variant, (98, 208, 94))
    breathe = math.sin(tick * 0.08 + e.seed)
    hop = max(0.0, math.sin(e.anim * 0.9)) if e.moving else 0.0
    crouch = e.windup_ratio if e.state == 'windup' else 0.0
    wide = 15 + breathe * 1.2 + (1 - hop) * 2 + crouch * 4
    tall = 13 - breathe * 1.2 + hop * 5 - crouch * 3
    base_y = cy + 12 - hop * 7
    top = base_y - tall * 1.7
    ell(s, shade(col, 0.5), cx - wide - 1, top - 1, wide * 2 + 2, tall * 1.7 + 7)
    ell(s, col, cx - wide, top, wide * 2, tall * 1.7 + 5)
    ell(s, mix(col, (255, 255, 255), 0.2), cx - wide + 3, top + 2, wide * 2 - 6, tall * 1.7 - 2)
    ell(s, shade(col, 0.72), cx - 6, base_y - 6, 12, 7)                # inner core
    for bx, by, br in ((-8, -4, 2), (7, -7, 1), (3, -2, 2)):          # bubbles
        disc(s, mix(col, (255, 255, 255), 0.55), cx + bx, base_y + by, br)
    ell(s, (255, 255, 255), cx - wide * 0.6, top + 3, wide * 0.55, tall * 0.45)
    disc(s, (255, 255, 255), cx - wide * 0.7, top + 10, 1)
    ey = base_y - tall * 0.95
    _eye(s, cx - 6 + f * 2, ey, 3, f)
    _eye(s, cx + 6 + f * 2, ey, 3, f)
    if e.aggro:
        seg(s, shade(col, 0.4), (cx - 9 + f * 2, ey - 5), (cx - 3 + f * 2, ey - 3), 2)
        seg(s, shade(col, 0.4), (cx + 9 + f * 2, ey - 5), (cx + 3 + f * 2, ey - 3), 2)
    if e.state == 'windup':
        ell(s, (40, 20, 40), cx - 5 + f * 2, ey + 6, 10, 6)
    else:
        seg(s, shade(col, 0.4), (cx - 3 + f * 2, ey + 7), (cx + 3 + f * 2, ey + 7), 1)
    for dx in (-wide + 3, wide - 5):                                  # drips
        disc(s, col, cx + dx, base_y + 5, 2)


def draw_goblin(s, cx, cy, f, e, tick):
    skin, skin_d, leather = (112, 178, 72), (64, 122, 46), (128, 88, 48)
    mv = 1 if e.moving else 0
    for sgn in (-1, 1):
        ly = cy + 6 + math.sin(e.anim + (0 if sgn < 0 else math.pi)) * 2.5 * mv
        box(s, skin_d, cx + sgn * 4 - 2, ly, 4, 8)
        ell(s, (70, 50, 30), cx + sgn * 4 - 3, ly + 6, 7, 4)
    disc(s, skin_d, cx - f * 9, cy - 1, 3)                              # back arm
    box(s, leather, cx - 8, cy - 8, 16, 16, r=4)
    box(s, shade(leather, 0.6), cx - 8, cy - 8, 16, 16, 1, r=4)
    box(s, (86, 58, 30), cx - 8, cy + 3, 16, 3)
    seg(s, (86, 58, 30), (cx - 6, cy - 7), (cx + 6, cy + 3), 2)
    hand = (cx + f * 10, cy - 1)
    a = attack_pose(e, -0.3 + 0.15 * math.sin(e.anim * 1.3) * mv, -1.9, 0.9)
    dx, dy = math.cos(a) * f, math.sin(a)
    tip = (hand[0] + dx * 15, hand[1] + dy * 15)
    seg(s, skin_d, (cx + f * 6, cy - 3), hand, 3)
    seg(s, (90, 60, 34), hand, (hand[0] + dx * 4, hand[1] + dy * 4), 3)
    poly(s, (214, 220, 228), [(hand[0] + dx * 4 - dy * 2, hand[1] + dy * 4 + dx * 2), (tip[0] + dx * 3, tip[1] + dy * 3),
                              (hand[0] + dx * 4 + dy * 2, hand[1] + dy * 4 - dx * 2)])
    disc(s, skin, hand[0], hand[1], 3)
    hy = cy - 15
    for sgn in (-1, 1):                                                 # big pointy ears
        poly(s, skin, [(cx + sgn * 7, hy - 1), (cx + sgn * 21, hy - 9), (cx + sgn * 8, hy + 5)])
        poly(s, (232, 150, 140), [(cx + sgn * 9, hy), (cx + sgn * 17, hy - 5), (cx + sgn * 9, hy + 3)])
    disc(s, skin_d, cx, hy, 10)
    disc(s, skin, cx, hy, 9)
    for sgn in (-1, 1):
        _eye(s, cx + sgn * 4 + f, hy - 1, 3, f, white=(255, 240, 120), pupil=(200, 30, 30))
        seg(s, skin_d, (cx + sgn * 7, hy - 5), (cx + sgn * 1, hy - 3), 2)
    disc(s, skin_d, cx + f * 2, hy + 3, 2)
    seg(s, (40, 30, 20), (cx - 4, hy + 6), (cx + 4, hy + 6), 1)
    poly(s, (250, 250, 238), [(cx - 3, hy + 6), (cx - 1, hy + 6), (cx - 2, hy + 9)])
    poly(s, (250, 250, 238), [(cx + 1, hy + 6), (cx + 3, hy + 6), (cx + 2, hy + 9)])
    poly(s, (96, 66, 38), [(cx - 9, hy - 3), (cx - 6, hy - 10), (cx + 6, hy - 10), (cx + 9, hy - 3), (cx, hy - 6)])


def draw_wolf(s, cx, cy, f, e, tick):
    fur, fur_d, belly = (128, 128, 142), (82, 82, 96), (196, 196, 208)
    mv = 1 if e.moving or e.state == 'lunge' else 0
    crouch = e.windup_ratio * 4 if e.state == 'windup' else 0
    stretch = 5 if e.state == 'lunge' else 0
    cy = cy + crouch
    for i, (lx, ph) in enumerate(((f * 11, 0), (f * 11, math.pi), (-f * 11, math.pi), (-f * 11, 0))):
        sw = math.sin(e.anim * 1.4 + ph) * 5 * mv
        col = fur_d if i % 2 else fur
        seg(s, col, (cx + lx, cy + 3), (cx + lx + sw, cy + 13), 4)
        disc(s, shade(col, 0.8), cx + lx + sw, cy + 14, 3)
    wag = math.sin(tick * 0.2 + e.seed) * 3
    polyline(s, fur_d, [(cx - f * 16, cy - 3), (cx - f * 24, cy - 9 + wag), (cx - f * 30, cy - 8 + wag * 1.5)], 6)
    polyline(s, fur, [(cx - f * 16, cy - 3), (cx - f * 24, cy - 9 + wag), (cx - f * 30, cy - 8 + wag * 1.5)], 3)
    ell(s, fur_d, cx - 19 - stretch, cy - 10, 38 + stretch * 2, 20)
    ell(s, fur, cx - 18 - stretch, cy - 10, 36 + stretch * 2, 16)
    ell(s, belly, cx - 11, cy + 1, 22, 7)
    for i in range(5):                                                   # mane / back fur
        mx = cx + f * (4 + i * 3)
        poly(s, fur_d, [(mx - 2, cy - 9), (mx, cy - 15 + (i % 2) * 2), (mx + 3, cy - 9)])
    hx, hy = cx + f * 20 + f * stretch, cy - 7
    ell(s, fur_d, hx - 9, hy - 7, 18, 15)
    ell(s, fur, hx - 8, hy - 7, 16, 12)
    ell(s, belly, hx + f * 5 - 6, hy - 1, 12, 8)
    jaw = 5 if e.state in ('windup', 'lunge') else 0
    ell(s, (60, 54, 66), hx + f * 7 - 5, hy + 1, 11, 5 + jaw)
    disc(s, (30, 26, 34), hx + f * 13, hy - 1, 2)
    for tx in (-1, 1):
        poly(s, (250, 250, 240), [(hx + f * (6 + tx * 3) - 1, hy + 4), (hx + f * (6 + tx * 3) + 1, hy + 4), (hx + f * (6 + tx * 3), hy + 7 + jaw)])
    poly(s, fur_d, [(hx - f * 6, hy - 6), (hx - f * 8, hy - 15), (hx - f * 1, hy - 8)])
    poly(s, fur, [(hx - f * 1, hy - 7), (hx + f * 1, hy - 15), (hx + f * 5, hy - 7)])
    disc(s, (255, 214, 60), hx + f * 3, hy - 3, 3)
    seg(s, (20, 20, 20), (hx + f * 3, hy - 5), (hx + f * 3, hy - 1), 1)
    seg(s, fur_d, (hx - f * 1, hy - 7), (hx + f * 7, hy - 4), 2)


def draw_spider(s, cx, cy, f, e, tick):
    dark, mid = (44, 32, 58), (74, 54, 96)
    mv = 1 if e.moving else 0
    for side in (-1, 1):
        for i in range(4):
            bx, by = cx + side * 5, cy - 2 + (i - 1.5) * 3
            ph = e.anim * 1.5 + i * 0.9 + (math.pi if side > 0 else 0)
            jx = bx + side * (12 + math.sin(ph) * 2 * mv)
            jy = by - 8 + math.cos(ph) * 2 * mv
            fx = jx + side * (8 + i)
            fy = cy + 11 + math.sin(ph) * 1.5 * mv
            seg(s, dark, (bx, by), (jx, jy), 3)
            seg(s, dark, (jx, jy), (fx, fy), 2)
    ell(s, dark, cx - 11, cy - 5, 22, 19)
    ell(s, mid, cx - 10, cy - 5, 20, 16)
    poly(s, (210, 44, 54), [(cx - 4, cy - 1), (cx + 4, cy - 1), (cx, cy + 3)])
    poly(s, (210, 44, 54), [(cx - 3, cy + 7), (cx + 3, cy + 7), (cx, cy + 3)])
    ell(s, (130, 104, 160), cx - 7, cy - 4, 6, 3)
    hx, hy = cx + f * 6, cy - 5
    disc(s, dark, hx, hy, 8)
    disc(s, mid, hx, hy, 7)
    for ox, oy, r in ((-3, -3, 2), (3, -3, 2), (-5, 0, 1), (5, 0, 1), (-1, -5, 1), (1, -5, 1)):
        disc(s, (255, 70, 70), hx + ox + f, hy + oy, r)
    bite = 3 if e.state == 'windup' else 0
    seg(s, (230, 224, 200), (hx - 2 + f, hy + 5), (hx - 2 + f, hy + 9 + bite), 2)
    seg(s, (230, 224, 200), (hx + 2 + f, hy + 5), (hx + 2 + f, hy + 9 + bite), 2)
    if e.state == 'windup':
        disc(s, (140, 255, 90), hx - 2 + f, hy + 11 + bite, 2)
        disc(s, (140, 255, 90), hx + 2 + f, hy + 11 + bite, 2)


def draw_shaman(s, cx, cy, f, e, tick):
    robe = {0: (120, 60, 160), 1: (46, 124, 140), 2: (150, 50, 90)}.get(e.variant, (120, 60, 160))
    fy = math.sin(tick * 0.07 + e.seed) * 3
    cy2 = cy - 4 + fy
    poly(s, shade(robe, 0.62), [(cx - 10, cy2 - 8), (cx + 10, cy2 - 8), (cx + 17, cy2 + 16), (cx - 17, cy2 + 16)])
    poly(s, robe, [(cx - 8, cy2 - 8), (cx + 8, cy2 - 8), (cx + 14, cy2 + 15), (cx - 14, cy2 + 15)])
    for i in range(5):
        disc(s, robe, cx - 12 + i * 6, cy2 + 16, 4)
    seg(s, GOLD, (cx - 13, cy2 + 14), (cx + 13, cy2 + 14), 2)
    seg(s, GOLD, (cx, cy2 - 6), (cx, cy2 + 14), 1)
    for i in range(7):                                                   # bead necklace
        a = math.pi * (0.1 + 0.8 * i / 6)
        disc(s, (240, 230, 200) if i % 2 else (230, 90, 70), cx - math.cos(a) * 9, cy2 - 7 + math.sin(a) * 6, 2)
    sx = cx + f * 17
    seg(s, (110, 78, 44), (sx, cy2 + 19), (sx, cy2 - 22), 3)
    seg(s, shade(robe, 0.8), (cx + f * 7, cy2 - 4), (sx, cy2 - 2), 4)       # arm
    disc(s, SKIN, sx, cy2 - 2, 3)
    ch = e.windup_ratio if e.state == 'windup' else 0.0
    draw_glow(s, sx, cy2 - 27, 15 + int(ch * 8), (255, 150, 40), 60 + int(ch * 90))
    disc(s, (255, 170, 60), sx, cy2 - 27, 5 + ch * 4)
    disc(s, (255, 240, 200), sx - 1, cy2 - 28, (5 + ch * 4) * 0.45)
    hy = cy2 - 15
    disc(s, shade(robe, 0.55), cx, hy, 10)
    ell(s, (238, 230, 208), cx - 6, hy - 6, 12, 13)
    for ex in (-3, 3):
        ell(s, (30, 24, 34), cx + ex - 2 + f, hy - 1, 4, 5)
        disc(s, (80, 255, 230), cx + ex + f, hy + 1, 1)
    seg(s, (200, 50, 50), (cx - 5, hy + 4), (cx - 2, hy + 6), 1)
    seg(s, (200, 50, 50), (cx + 5, hy + 4), (cx + 2, hy + 6), 1)
    for ang, col in ((-0.5, (230, 70, 60)), (0.0, (250, 210, 70)), (0.5, (70, 170, 230))):   # feathers
        poly(s, col, [(cx + math.sin(ang) * 6, hy - 8), (cx + math.sin(ang) * 17 - 2, hy - 8 - math.cos(ang) * 14),
                      (cx + math.sin(ang) * 17 + 2, hy - 8 - math.cos(ang) * 14)])


def draw_orc(s, cx, cy, f, e, tick):
    skin, skin_d = (118, 148, 86), (70, 98, 52)
    iron, iron_d = (112, 116, 128), (62, 66, 76)
    mv = 1 if e.moving else 0
    for sgn in (-1, 1):
        ly = cy + 9 + math.sin(e.anim + (0 if sgn < 0 else math.pi)) * 3 * mv
        box(s, (74, 56, 42), cx + sgn * 8 - 4, ly, 8, 10)
        box(s, (46, 36, 28), cx + sgn * 8 - 5, ly + 8, 10, 5, r=2)
    disc(s, skin_d, cx - f * 20, cy + 1, 5)
    box(s, skin_d, cx - 17, cy - 13, 34, 27, r=8)
    box(s, skin, cx - 16, cy - 13, 32, 24, r=8)
    box(s, iron_d, cx - 14, cy - 9, 28, 17, r=4)
    box(s, iron, cx - 13, cy - 9, 26, 14, r=4)
    seg(s, iron_d, (cx, cy - 9), (cx, cy + 8), 2)
    for rx, ry in ((-10, -6), (10, -6), (-10, 3), (10, 3)):
        disc(s, (200, 204, 214), cx + rx, cy + ry, 1)
    box(s, (86, 58, 30), cx - 16, cy + 8, 32, 4)
    disc(s, (236, 232, 218), cx, cy + 10, 3)                              # skull buckle
    for sgn in (-1, 1):                                                   # spiked pauldrons
        px = cx + sgn * 18
        for ang in (-2.2, -1.57, -0.9):
            poly(s, (214, 218, 226), [(px + math.cos(ang) * 5, cy - 11 + math.sin(ang) * 5),
                                      (px + math.cos(ang) * 11, cy - 11 + math.sin(ang) * 11),
                                      (px + math.cos(ang + 0.5) * 5, cy - 11 + math.sin(ang + 0.5) * 5)])
        disc(s, iron_d, px, cy - 10, 7)
        disc(s, iron, px, cy - 11, 6)
    hy = cy - 24
    disc(s, skin_d, cx, hy, 12)
    disc(s, skin, cx, hy, 11)
    ell(s, skin, cx - 9, hy + 2, 18, 10)
    for sgn in (-1, 1):
        poly(s, (246, 242, 226), [(cx + sgn * 6 - 2, hy + 8), (cx + sgn * 6 + 2, hy + 8), (cx + sgn * 8, hy + 1)])
        disc(s, (250, 90, 60), cx + sgn * 4 + f, hy - 1, 2)
        seg(s, skin_d, (cx + sgn * 8, hy - 6), (cx + sgn * 1, hy - 2), 3)
    poly(s, iron, [(cx - 11, hy - 3), (cx - 9, hy - 11), (cx, hy - 14), (cx + 9, hy - 11), (cx + 11, hy - 3), (cx, hy - 6)])
    poly(s, (160, 50, 50), [(cx - 2, hy - 12), (cx, hy - 20), (cx + 2, hy - 12)])
    hand = (cx + f * 21, cy - 2)
    a = attack_pose(e, -1.0, -2.3, 1.25)
    dx, dy = math.cos(a) * f, math.sin(a)
    seg(s, skin, (cx + f * 12, cy - 8), hand, 6)
    tip = (hand[0] + dx * 30, hand[1] + dy * 30)
    nx, ny = -dy, dx
    poly(s, (110, 78, 44), [(hand[0] + nx * 2, hand[1] + ny * 2), (tip[0] + nx * 6, tip[1] + ny * 6),
                            (tip[0] - nx * 6, tip[1] - ny * 6), (hand[0] - nx * 2, hand[1] - ny * 2)])
    for t in (0.7, 0.9):
        disc(s, (200, 204, 214), hand[0] + dx * 30 * t + nx * 3, hand[1] + dy * 30 * t + ny * 3, 2)
    disc(s, skin, hand[0], hand[1], 5)


def draw_titan(s, cx, cy, f, e, tick):
    stone, stone_d, stone_l = (118, 126, 116), (66, 74, 68), (160, 168, 154)
    moss = (58, 126, 62)
    glow = ((255, 170, 60), (255, 110, 40), (255, 50, 50))[e.phase - 1]
    mv = 1 if e.moving else 0
    pulse = 0.5 + 0.5 * math.sin(tick * 0.1)
    for sgn in (-1, 1):
        off = math.sin(e.anim + (0 if sgn < 0 else math.pi)) * 4 * mv
        box(s, stone_d, cx + sgn * 20 - 12, cy + 8 + off, 24, 26, r=5)
        box(s, stone, cx + sgn * 20 - 11, cy + 8 + off, 21, 22, r=5)
        box(s, stone_d, cx + sgn * 20 - 14, cy + 29 + off, 28, 8, r=3)
        disc(s, moss, cx + sgn * 20 - 5, cy + 31 + off, 3)
    raise_amt = attack_pose(e, 0.0, 1.0, -0.4) if e.state in ('slam_windup', 'recover') else (0.5 if e.state == 'roar' else 0.0)
    for sgn in (-1, 1):
        sx, sy = cx + sgn * 40, cy - 22
        hx, hy = sx + sgn * 8, lerp(sy + 42, sy - 36, clamp(raise_amt, 0.0, 1.0))
        seg(s, stone_d, (sx, sy), (hx, hy), 18)
        seg(s, stone, (sx, sy), (hx, hy), 13)
        disc(s, stone_d, hx, hy, 14)
        disc(s, stone, hx, hy, 12)
        disc(s, moss, hx - 4, hy - 6, 4)
        seg(s, stone_d, (hx - 5, hy + 2), (hx + 5, hy + 2), 1)
    box(s, stone_d, cx - 37, cy - 34, 74, 58, r=14)
    box(s, stone, cx - 35, cy - 34, 70, 53, r=14)
    box(s, stone_l, cx - 30, cy - 32, 42, 9, r=5)
    for mx, my, mr in ((-24, 12, 6), (22, 14, 5), (-30, -10, 4), (28, -4, 5)):
        disc(s, moss, cx + mx, cy + my, mr)
    polyline(s, stone_d, [(cx + 16, cy - 28), (cx + 22, cy - 18), (cx + 17, cy - 8)], 2)
    polyline(s, stone_d, [(cx - 22, cy + 4), (cx - 15, cy + 14), (cx - 20, cy + 20)], 2)
    draw_glow(s, cx, cy - 8, 28, glow, 80 + int(pulse * 60))
    disc(s, stone_d, cx, cy - 8, 12)
    disc(s, glow, cx, cy - 8, 9, 3)
    seg(s, glow, (cx, cy - 15), (cx, cy - 1), 2)
    seg(s, glow, (cx - 6, cy - 8), (cx + 6, cy - 8), 2)
    for sgn in (-1, 1):                                                   # shoulder boulders + crystals
        disc(s, stone_d, cx + sgn * 36, cy - 30, 15)
        disc(s, stone, cx + sgn * 36, cy - 31, 13)
        disc(s, moss, cx + sgn * 40, cy - 36, 5)
        poly(s, glow, [(cx + sgn * 34, cy - 40), (cx + sgn * 36, cy - 54), (cx + sgn * 39, cy - 40)])
    box(s, stone_d, cx - 16, cy - 62, 32, 28, r=8)
    box(s, stone, cx - 15, cy - 62, 30, 25, r=8)
    box(s, stone_l, cx - 12, cy - 60, 20, 5, r=2)
    for ex in (-8, 3):
        draw_glow(s, cx + ex + 4, cy - 48, 10, glow, 90)
        box(s, glow, cx + ex, cy - 51, 8, 5)
    seg(s, stone_d, (cx - 8, cy - 40), (cx + 8, cy - 40), 2)
    for vx in (-14, -6, 4, 12):                                           # crown of vines and leaves
        polyline(s, (40, 120, 52), [(vx + cx, cy - 62), (vx + cx + 2, cy - 70), (vx + cx - 1, cy - 76)], 3)
        disc(s, (96, 196, 84), vx + cx - 1, cy - 76, 3)
    for sgn in (-1, 1):
        poly(s, (110, 78, 44), [(cx + sgn * 14, cy - 58), (cx + sgn * 26, cy - 72), (cx + sgn * 20, cy - 54)])


DRAWERS = {'Slime': draw_slime, 'Goblin': draw_goblin, 'Wolf': draw_wolf, 'Spider': draw_spider,
           'Shaman': draw_shaman, 'Orc': draw_orc, 'Titan': draw_titan}
SCRATCH_SIZE = {'Slime': (64, 64), 'Goblin': (80, 84), 'Wolf': (112, 80), 'Spider': (88, 72),
                'Shaman': (88, 100), 'Orc': (104, 112), 'Titan': (184, 184)}
BAR_OFFSET = {'Slime': 28, 'Goblin': 36, 'Wolf': 28, 'Spider': 24, 'Shaman': 46, 'Orc': 52, 'Titan': 0}
_scratch = {}


def scratch_surface(size):
    s = _scratch.get(size)
    if s is None:
        s = new_surf(*size)
        _scratch[size] = s
    s.fill((0, 0, 0, 0))
    return s
# ==========================================================
# COLLISION & PATHFINDING
# ==========================================================
def _resolve(pos, r, grid, solid, horiz, d):
    x0, x1 = int((pos.x - r) // T), int((pos.x + r) // T)
    y0, y1 = int((pos.y - r) // T), int((pos.y + r) // T)
    for ty in range(y0, y1 + 1):
        for tx in range(x0, x1 + 1):
            if tile_type(grid, tx, ty) in solid:
                left, top = tx * T, ty * T
                if pos.x + r > left and pos.x - r < left + T and pos.y + r > top and pos.y - r < top + T:
                    if horiz:
                        pos.x = left - r if d > 0 else left + T + r
                    else:
                        pos.y = top - r if d > 0 else top + T + r


def move_and_collide(pos, dx, dy, r, grid, solid):
    """Axis-separated box-vs-tile collision (replaces the old full-grid scan). Mutates pos."""
    if dx:
        pos.x += dx
        _resolve(pos, r, grid, solid, True, dx)
    if dy:
        pos.y += dy
        _resolve(pos, r, grid, solid, False, dy)


def astar_pathfinding(grid, start, goal, keys):
    """A* over tiles for the player. Doors are passable only if we hold their key.
    Thorns and mud are walkable but cost more, so the route avoids them when it can."""
    if start == goal:
        return []

    def walkable(t):
        if t in (WALL, TREE, ROCK, WATER):
            return False
        if t in DOOR_COLOR:
            return keys.get(DOOR_COLOR[t], 0) > 0
        return True

    def cost(t):
        return 7 if t == THORN else 2.5 if t == MUD else 1

    def h(a):
        return abs(a[0] - goal[0]) + abs(a[1] - goal[1])

    open_set = [(h(start), 0, start)]
    came, g_score = {}, {start: 0}
    while open_set:
        _, g, cur = heapq.heappop(open_set)
        if cur == goal:
            path = []
            while cur in came:
                path.append(cur)
                cur = came[cur]
            path.reverse()
            return path
        if g > g_score.get(cur, 1e9):
            continue
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nb = (cur[0] + dx, cur[1] + dy)
            if not (0 <= nb[0] < GRID_WIDTH and 0 <= nb[1] < GRID_HEIGHT):
                continue
            t = grid[nb[1]][nb[0]]
            if not walkable(t):
                continue
            ng = g + cost(t)
            if ng < g_score.get(nb, 1e9):
                g_score[nb] = ng
                came[nb] = cur
                heapq.heappush(open_set, (ng + h(nb), ng, nb))
    return []


# ==========================================================
# ENTITIES
# ==========================================================
class Player:
    RADIUS = 14

    def __init__(self, x, y):
        self.pos = pygame.Vector2(x, y)
        self.kb = pygame.Vector2(0, 0)
        self.speed = 3.5
        self.angle = math.pi / 2
        self.facing = 'down'
        self.anim = 0.0
        self.moving = False
        self.hp = self.max_hp = 100
        self.damage = 26
        self.keys = {'red': 0, 'blue': 0, 'gold': 0}
        self.potions = 0
        self.attack_cd = 0
        self.swing = 0
        self.strike_pending = False
        self.strike_now = False
        self.dash_cd = 0
        self.dash_t = 0
        self.dash_dir = pygame.Vector2(1, 0)
        self.iframes = 0
        self.hurt_flash = 0
        self.poison_ticks = 0
        self.poison_timer = 0

    # ---- actions -------------------------------------------------
    def start_attack(self, enemies):
        if self.attack_cd > 0:
            return False
        near = None
        for e in enemies:                    # gentle aim-assist toward the closest monster
            d = (e.pos - self.pos).length()
            if d < 100 and (near is None or d < near[0]):
                near = (d, e)
        if near:
            v = near[1].pos - self.pos
            self.angle = math.atan2(v.y, v.x)
            self._update_facing()
        self.attack_cd = ATTACK_COOLDOWN
        self.swing = SWING_FRAMES
        self.strike_pending = True
        return True

    def start_dash(self, move):
        if self.dash_cd > 0 or self.dash_t > 0:
            return False
        if move.length_squared() > 0:
            self.dash_dir = move.normalize()
        else:
            self.dash_dir = pygame.Vector2(math.cos(self.angle), math.sin(self.angle))
        self.dash_t = 9
        self.dash_cd = DASH_COOLDOWN
        self.iframes = max(self.iframes, 14)
        return True

    def _update_facing(self):
        if abs(math.cos(self.angle)) > abs(math.sin(self.angle)):
            self.facing = 'right' if math.cos(self.angle) > 0 else 'left'
        else:
            self.facing = 'down' if math.sin(self.angle) > 0 else 'up'

    # ---- per-frame update --------------------------------------------
    def update(self, game, move):
        under = tile_type(game.grid, int(self.pos.x // T), int(self.pos.y // T))
        mult = 0.55 if under == MUD else 1.0
        vel = pygame.Vector2(0, 0)
        self.moving = False
        if self.dash_t > 0:
            vel = self.dash_dir * 10.0
            self.dash_t -= 1
            if game.ticks % 2 == 0:
                game.burst(self.pos.x, self.pos.y + 12, (214, 196, 150), 2, 1.2, 14, 3, 0.0)
        elif move.length_squared() > 0:
            m = move.normalize()
            vel = m * (self.speed * mult)
            self.moving = True
            if self.swing <= 0:
                self.angle = math.atan2(m.y, m.x)
                self._update_facing()
            self.anim += 0.24 * mult
        if self.kb.length_squared() > 0.2:
            vel = vel + self.kb
            self.kb *= 0.8
        else:
            self.kb = pygame.Vector2(0, 0)
        move_and_collide(self.pos, vel.x, vel.y, self.RADIUS, game.grid, SOLID_FOR_PLAYER)
        for name in ('attack_cd', 'dash_cd', 'iframes', 'hurt_flash'):
            if getattr(self, name) > 0:
                setattr(self, name, getattr(self, name) - 1)
        if self.swing > 0:
            self.swing -= 1
            if self.swing == STRIKE_FRAME and self.strike_pending:
                self.strike_now = True
                self.strike_pending = False

    # ---- drawing -----------------------------------------------------
    def draw(self, surface, tick):
        foot_y = self.pos.y + self.RADIUS
        draw_shadow(surface, self.pos.x, foot_y - 1, 15, 7)
        if self.iframes > 0 and self.dash_t <= 0 and self.hurt_flash <= 0 and (tick // 3) % 2 == 0:
            return                                                  # blink while invulnerable
        f = int(self.anim) % 4 if self.moving else 0
        spr = hero_sprite(self.facing, f, self.hurt_flash > 0)
        p = 1 - self.swing / SWING_FRAMES if self.swing > 0 else 0.0
        hand_x = self.pos.x + math.cos(self.angle) * 11
        hand_y = self.pos.y - 8 + math.sin(self.angle) * 8
        sword_ang = self.angle + sword_offset(p)
        if self.facing == 'up':
            draw_sword(surface, hand_x, hand_y, sword_ang)
        surface.blit(spr, (int(self.pos.x - 24), int(foot_y - 60)))
        if self.facing != 'up':
            draw_sword(surface, hand_x, hand_y, sword_ang)
        if self.swing > 0:
            draw_slash_trail(surface, hand_x, hand_y, self.angle, p)


class Item:
    def __init__(self, x, y, kind, tile=True):
        self.pos = tile_center(x, y) if tile else pygame.Vector2(x, y)
        self.kind = kind
        self.phase = random.uniform(0, 6.28)

    def draw(self, surface, tick):
        bob = math.sin(tick * 0.08 + self.phase) * 3
        x, y = self.pos.x, self.pos.y
        draw_shadow(surface, x, y + 11, 9, 4, 80)
        if self.kind.endswith('_key'):
            col = KEY_COLORS[self.kind.split('_')[0]]
            draw_glow(surface, x, y + bob, 22, col, 70)
            draw_key_icon(surface, x - 1, y + bob - 4, col, 1.3)
        elif self.kind == 'potion':
            draw_glow(surface, x, y + bob, 20, (255, 90, 90), 60)
            draw_potion_icon(surface, x, y + bob, 1.1)
        else:
            draw_glow(surface, x, y + bob, 18, (90, 255, 230), 60)
            draw_gem_icon(surface, x, y + bob, 1.0)


class Projectile:
    def __init__(self, pos, vel, damage, color=(255, 150, 40), radius=7, life=260):
        self.pos = pygame.Vector2(pos.x, pos.y)
        self.vel = vel
        self.damage = damage
        self.color = color
        self.radius = radius
        self.life = life
        self.alive = True

    def update(self, game):
        self.pos += self.vel
        self.life -= 1
        t = tile_type(game.grid, int(self.pos.x // T), int(self.pos.y // T))
        if self.life <= 0 or t in BLOCKS_SIGHT:
            self.alive = False
            game.burst(self.pos.x, self.pos.y - 8, self.color, 6, 2.0, 16, 3, 0.0)
            return
        p = game.player
        if (p.pos - self.pos).length() < self.radius + 11:
            if game.damage_player(self.damage, self.pos - self.vel, 5):
                self.alive = False
                game.burst(self.pos.x, self.pos.y - 8, self.color, 10, 3.0, 18, 3, 0.0)

    def draw(self, surface, tick):
        draw_shadow(surface, self.pos.x, self.pos.y + 6, 7, 3, 70)
        x, y = self.pos.x, self.pos.y - 10
        for i in range(1, 4):                                       # short trail
            disc(surface, shade(self.color, 1.0 - i * 0.2), x - self.vel.x * i * 1.5, y - self.vel.y * i * 1.5, self.radius - i)
        draw_glow(surface, x, y, self.radius * 3, self.color, 90)
        disc(surface, self.color, x, y, self.radius)
        disc(surface, (255, 245, 210), x - 1, y - 1, self.radius * 0.5)


ENEMY_SPECS = {
    #            hp   speed dmg radius aggro reach windup cooldown kind     score knock
    'Slime':  dict(hp=32,  speed=1.05, dmg=8,  radius=12, aggro=190, reach=30, windup=18, cooldown=70,  kind='melee',  score=10, knock=5),
    'Goblin': dict(hp=48,  speed=1.75, dmg=11, radius=12, aggro=260, reach=34, windup=16, cooldown=60,  kind='melee',  score=20, knock=6),
    'Wolf':   dict(hp=42,  speed=2.30, dmg=10, radius=13, aggro=330, reach=0,  windup=14, cooldown=90,  kind='lunge',  score=25, knock=8),
    'Spider': dict(hp=36,  speed=2.00, dmg=7,  radius=11, aggro=250, reach=30, windup=12, cooldown=55,  kind='melee',  score=25, knock=3, poison=True),
    'Shaman': dict(hp=44,  speed=1.25, dmg=12, radius=12, aggro=380, reach=0,  windup=26, cooldown=105, kind='ranged', score=35, knock=0),
    'Orc':    dict(hp=140, speed=1.25, dmg=24, radius=16, aggro=280, reach=48, windup=28, cooldown=95,  kind='melee',  score=60, knock=12, heavy=True),
    'Titan':  dict(hp=600, speed=1.15, dmg=24, radius=26, aggro=340, reach=0,  windup=46, cooldown=90,  kind='boss',   score=500, knock=14, heavy=True),
}
EIGHT_DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))


class Enemy:
    def __init__(self, kind, tx, ty, scale, variant):
        self.kind = kind
        self.spec = ENEMY_SPECS[kind]
        sp = self.spec
        self.pos = tile_center(tx, ty)
        self.home = self.pos.copy()
        self.radius = sp['radius']
        self.max_hp = int(sp['hp'] * (scale['hp'] if kind != 'Titan' else 1.5))
        self.hp = self.max_hp
        self.damage = int(round(sp['dmg'] * scale['dmg']))
        self.speed = sp['speed'] * scale['speed']
        self.variant = variant
        self.seed = random.uniform(0, 10)
        self.anim = random.uniform(0, 6)
        self.facing = 1
        self.kb = pygame.Vector2(0, 0)
        self.flash = 0
        self.stun = 0
        self.cooldown = random.randint(20, 70)
        self.state = 'idle'
        self.state_t = 0
        self.state_len = 1
        self.aggro = False
        self.moving = False
        self.wander_t = random.randint(0, 120)
        self.wander_target = None
        self.lunge_dir = pygame.Vector2(1, 0)
        self.strafe = random.choice((-1, 1))
        self.phase = 1
        self.ring_cd = 120

    # ---- helpers -----------------------------------------------------
    @property
    def windup_ratio(self):
        if self.state in WINDUP_STATES:
            return 1 - self.state_t / max(1, self.state_len)
        return 0.0

    def set_state(self, name, frames=0):
        self.state, self.state_t, self.state_len = name, frames, max(1, frames)

    def face(self, dx):
        if abs(dx) > 2:
            self.facing = 1 if dx > 0 else -1

    def step(self, game, dirv, mult=1.0):
        if self.kind == 'Slime':                                    # slimes move in hops
            mult *= 0.2 + 1.5 * max(0.0, math.sin(self.anim * 0.9))
        v = dirv * (self.speed * mult)
        move_and_collide(self.pos, v.x, v.y, self.radius, game.grid, SOLID_FOR_ENEMY)
        self.anim += 0.18
        self.moving = True
        self.face(dirv.x)

    def walk_toward(self, game, target, mult=1.0, use_flow=False):
        d = target - self.pos
        dist = d.length()
        if dist < 1:
            return
        dirv = d / dist
        if use_flow and not game.los(self.pos, target):
            fl = game.flow_step(self.pos)
            if fl is not None:
                dirv = fl
        self.step(game, dirv, mult)

    def wander(self, game):
        self.wander_t -= 1
        if self.wander_t <= 0:
            self.wander_t = random.randint(90, 180)
            if random.random() < 0.4:
                self.wander_target = None
            else:
                a, r = random.uniform(0, 2 * math.pi), random.uniform(10, 70)
                self.wander_target = self.home + pygame.Vector2(math.cos(a) * r, math.sin(a) * r)
        if self.wander_target is not None:
            d = self.wander_target - self.pos
            if d.length() > 4:
                self.step(game, d.normalize(), 0.45)
            else:
                self.wander_target = None

    def notice(self, game, p, dist):
        sp = self.spec
        if game.grace > 0:
            return False
        if dist < sp['aggro'] and (dist < sp['aggro'] * 0.45 or game.los(self.pos, p.pos)):
            self.aggro = True
            self.set_state('chase')
            game.add_floater(self.pos.x, self.pos.y - 34, '!', (255, 220, 60))
            return True
        return False

    def take_damage(self, dmg, from_pos, knock):
        self.hp -= dmg
        self.flash = 6
        if self.state == 'idle':
            self.aggro = True
            self.set_state('chase')
        if knock and self.kind != 'Titan':
            v = self.pos - from_pos
            if v.length_squared() > 0:
                kb = v.normalize() * knock * (0.4 if self.spec.get('heavy') else 1.0)
                self.kb += kb
            if not self.spec.get('heavy') and self.state not in ('lunge',):
                self.stun = 6
                if self.state == 'windup' and self.kind == 'Slime':
                    self.set_state('chase')          # only the weakest monster loses its wind-up when hit
        return self.hp <= 0

    # ---- AI -------------------------------------------------------------
    def update(self, game):
        p = game.player
        self.moving = False
        if self.flash > 0:
            self.flash -= 1
        if self.cooldown > 0:
            self.cooldown -= 1
        if self.kb.length_squared() > 0.25:
            move_and_collide(self.pos, self.kb.x, self.kb.y, self.radius, game.grid, SOLID_FOR_ENEMY)
            self.kb *= 0.82
        else:
            self.kb = pygame.Vector2(0, 0)
        if self.stun > 0:
            self.stun -= 1
            return
        to_p = p.pos - self.pos
        dist = to_p.length()
        if self.state in ('windup', 'slam_windup', 'roar') or (self.aggro and self.state != 'idle'):
            self.face(to_p.x)
        kind = self.spec['kind']
        if kind == 'boss':
            self.ai_boss(game, p, dist)
        elif kind == 'lunge':
            self.ai_lunge(game, p, dist, to_p)
        elif kind == 'ranged':
            self.ai_ranged(game, p, dist, to_p)
        else:
            self.ai_melee(game, p, dist)

    def ai_melee(self, game, p, dist):
        sp = self.spec
        if self.state == 'idle':
            if not self.notice(game, p, dist):
                self.wander(game)
        elif self.state == 'chase':
            if dist > sp['aggro'] * 1.7:
                self.aggro = False
                self.set_state('idle')
            elif dist < sp['reach'] and self.cooldown <= 0:
                self.set_state('windup', sp['windup'])
            else:
                self.walk_toward(game, p.pos, 1.0, True)
        elif self.state == 'windup':
            self.state_t -= 1
            if self.state_t <= 0:
                if (p.pos - self.pos).length() <= sp['reach'] + 14:
                    if game.damage_player(self.damage, self.pos, sp['knock'], sp.get('poison', False)):
                        game.burst(p.pos.x, p.pos.y - 6, (255, 255, 255), 5, 2.5, 10, 2, 0.0)
                self.cooldown = sp['cooldown']
                self.set_state('recover', 20)
        elif self.state == 'recover':
            self.state_t -= 1
            if self.state_t <= 0:
                self.set_state('chase')

    def ai_lunge(self, game, p, dist, to_p):
        sp = self.spec
        if self.state == 'idle':
            if not self.notice(game, p, dist):
                self.wander(game)
        elif self.state == 'chase':
            if dist > sp['aggro'] * 1.7:
                self.aggro = False
                self.set_state('idle')
            elif self.cooldown <= 0 and dist < 150 and game.los(self.pos, p.pos):
                self.set_state('windup', sp['windup'])
            else:
                self.walk_toward(game, p.pos, 1.0, True)
        elif self.state == 'windup':
            self.state_t -= 1
            if self.state_t <= 0 and dist > 0:
                self.lunge_dir = to_p.normalize()
                self.set_state('lunge', 16)
        elif self.state == 'lunge':
            self.state_t -= 1
            before = self.pos.copy()
            v = self.lunge_dir * 7.2
            move_and_collide(self.pos, v.x, v.y, self.radius, game.grid, SOLID_FOR_ENEMY)
            self.anim += 0.3
            hit = (p.pos - self.pos).length() < self.radius + p.RADIUS + 4
            if hit:
                game.damage_player(self.damage, self.pos, sp['knock'])
            if hit or self.state_t <= 0 or (self.pos - before).length() < 2:
                self.cooldown = sp['cooldown']
                self.set_state('recover', 36)
        elif self.state == 'recover':
            self.state_t -= 1
            if self.state_t <= 0:
                self.set_state('chase')

    def ai_ranged(self, game, p, dist, to_p):
        sp = self.spec
        if self.state == 'idle':
            if not self.notice(game, p, dist):
                self.wander(game)
        elif self.state == 'chase':
            if dist > sp['aggro'] * 1.7:
                self.aggro = False
                self.set_state('idle')
                return
            if dist < 150 and dist > 0:                      # keep your distance
                self.step(game, -to_p.normalize(), 1.0)
            elif dist > 280:
                self.walk_toward(game, p.pos, 1.0, True)
            elif dist > 0:
                perp = pygame.Vector2(-to_p.y, to_p.x).normalize() * self.strafe
                self.step(game, perp, 0.5)
            if (game.ticks // 90) % 2 == 0:
                self.strafe = 1
            else:
                self.strafe = -1
            if self.cooldown <= 0 and dist < 340 and game.los(self.pos, p.pos):
                self.set_state('windup', sp['windup'])
        elif self.state == 'windup':
            self.state_t -= 1
            if self.state_t <= 0 and dist > 0:
                d = to_p.normalize()
                game.projectiles.append(Projectile(self.pos + d * 16, d * 4.0, self.damage))
                self.cooldown = sp['cooldown'] + random.randint(0, 40)
                self.set_state('recover', 22)
        elif self.state == 'recover':
            self.state_t -= 1
            if self.state_t <= 0:
                self.set_state('chase')

    def ai_boss(self, game, p, dist):
        sp = self.spec
        ratio = self.hp / self.max_hp
        ph = 1 if ratio > 0.6 else (2 if ratio > 0.3 else 3)
        if ph != self.phase:
            self.phase = ph
            game.boss_phase_change(self)
        if self.state == 'idle':
            if dist < sp['aggro'] and game.los(self.pos, p.pos):      # must actually see the hero
                self.aggro = True
                self.set_state('chase')
                game.boss_awake(self)
            return
        if self.ring_cd > 0:
            self.ring_cd -= 1
        mult = 1.4 if self.phase == 3 else 1.0
        if self.state == 'chase':
            if self.cooldown <= 0 and dist < 125:
                self.set_state('slam_windup', 34 if self.phase == 3 else 46)
            elif self.phase >= 2 and self.ring_cd <= 0 and dist > 90:
                self.set_state('roar', 30)
            else:
                self.walk_toward(game, p.pos, mult, True)
        elif self.state == 'slam_windup':
            self.state_t -= 1
            if self.state_t <= 0:
                game.boss_slam(self, 105)
                self.cooldown = 50 if self.phase == 3 else 75
                self.set_state('recover', 34)
        elif self.state == 'roar':
            self.state_t -= 1
            if self.state_t <= 0:
                n = 14 if self.phase == 3 else 10
                off = random.uniform(0, 6.28)
                for i in range(n):
                    a = off + i * 2 * math.pi / n
                    v = pygame.Vector2(math.cos(a), math.sin(a))
                    game.projectiles.append(Projectile(self.pos + v * 30, v * 3.1, max(6, self.damage // 2), (255, 90, 60)))
                game.shake = max(game.shake, 8)
                self.ring_cd = 150 if self.phase == 3 else 220
                self.set_state('recover', 24)
        elif self.state == 'recover':
            self.state_t -= 1
            if self.state_t <= 0:
                self.set_state('chase')

    # ---- drawing -----------------------------------------------------
    def draw_telegraph(self, surface):
        """Danger zone on the ground (boss slam)."""
        if self.state != 'slam_windup':
            return
        r = 105
        k = self.windup_ratio
        tmp = new_surf(r * 2 + 4, r * 2 + 4)
        pygame.draw.circle(tmp, (255, 50, 40, 55), (r + 2, r + 2), r)
        pygame.draw.circle(tmp, (255, 80, 50, 110), (r + 2, r + 2), max(2, int(r * k)))
        pygame.draw.circle(tmp, (255, 120, 80, 230), (r + 2, r + 2), r, 3)
        surface.blit(tmp, (int(self.pos.x - r - 2), int(self.pos.y - r - 2 + 12)))

    def draw(self, surface, tick):
        r = self.radius
        draw_shadow(surface, self.pos.x, self.pos.y + r - 2, r + 6 + (6 if self.kind in ('Wolf', 'Titan') else 0), max(4, r // 2 + 1))
        size = SCRATCH_SIZE[self.kind]
        scr = scratch_surface(size)
        cx, cy = size[0] // 2, int(size[1] * 0.6)
        DRAWERS[self.kind](scr, cx, cy, self.facing, self, tick)
        if self.flash > 0:
            scr.fill((150, 150, 150, 0), special_flags=pygame.BLEND_RGB_ADD)
        elif self.state in WINDUP_STATES:
            glow = int(40 + 60 * (0.5 + 0.5 * math.sin(tick * 0.6)))
            scr.fill((glow, 0, 0, 0), special_flags=pygame.BLEND_RGB_ADD)
        surface.blit(scr, (int(self.pos.x - cx), int(self.pos.y - cy)))
        if self.state in ('windup', 'slam_windup'):                 # "!" warning
            ex, ey = self.pos.x, self.pos.y - BAR_OFFSET[self.kind] - 14
            box(surface, (255, 60, 50), ex - 2, ey - 8, 5, 10)
            disc(surface, (255, 60, 50), ex, ey + 6, 3)
        if self.kind != 'Titan' and self.hp < self.max_hp:
            bw = 36
            bx, by = int(self.pos.x - bw // 2), int(self.pos.y - BAR_OFFSET[self.kind])
            box(surface, (20, 20, 24), bx - 1, by - 1, bw + 2, 6)
            box(surface, (150, 36, 36), bx, by, bw, 4)
            box(surface, (80, 220, 110), bx, by, bw * max(0, self.hp) / self.max_hp, 4)
# ==========================================================
# MAIN GAME ENGINE
# ==========================================================
class AITreasureHunt:

    def __init__(self):
        pygame.init()
        self.screen = pygame.display.set_mode((SCREEN_WIDTH, SCREEN_HEIGHT))
        pygame.display.set_caption('AI Treasure Hunt - Jungle Edition')
        self.clock = pygame.time.Clock()
        face = 'trebuchetms,verdana,arial'
        self.fonts = {
            's': pygame.font.SysFont(face, 13, bold=True),
            'm': pygame.font.SysFont(face, 16, bold=True),
            'l': pygame.font.SysFont(face, 22, bold=True),
            'xl': pygame.font.SysFont(face, 40, bold=True),
            'xxl': pygame.font.SysFont(face, 58, bold=True),
        }
        self.text_cache = {}
        self.panel_cache = {}
        self.world = pygame.Surface((WORLD_W, WORLD_H))
        self.state = 'TITLE'
        self.ai_radar = True
        self.ai_autoplay = False
        self.ticks = 0
        self.title_hero = None
        self.level_bonus = 0
        self.load_level(0)

    # ------------------------------------------------------------------
    # LEVEL LOADING
    # ------------------------------------------------------------------
    @staticmethod
    def default_carry(index):
        mhp = 100 + 15 * index
        return dict(hp=mhp, max_hp=mhp, damage=26 + 4 * index, potions=index, score=0, kills=0)

    def load_level(self, index, carry=None):
        self.level_index = index
        lv = LEVELS[index]
        th = THEMES[lv['theme']]
        self.level, self.theme = lv, th
        self.grid = [[CHAR_TO_TILE[c] for c in row] for row in lv['rows']]
        seed = 1000 + index * 77
        self.ground = build_ground(self.grid, th, seed)
        self.wall_layers = build_wall_layers(self.grid, th, seed)
        self.sprites = SpriteSet(th, seed)
        self.vignette = build_vignette(th)
        solid_sprites = (TREE, ROCK, DOOR_RED, DOOR_BLUE, DOOR_GOLD)
        self.sprite_cells = [(x, y) for y in range(GRID_HEIGHT) for x in range(GRID_WIDTH) if self.grid[y][x] in solid_sprites]
        self.water_cells = [(x, y) for y in range(GRID_HEIGHT) for x in range(GRID_WIDTH) if self.grid[y][x] == WATER]

        c = tile_center(*lv['start'])
        self.player = Player(c.x, c.y)
        carry = dict(carry) if carry else self.default_carry(index)
        p = self.player
        p.max_hp, p.hp, p.damage, p.potions = carry['max_hp'], carry['hp'], carry['damage'], carry['potions']
        self.score, self.kills = carry['score'], carry['kills']
        self.level_start_carry = dict(carry)

        self.items = [Item(x, y, k) for x, y, k in lv['items']]
        self.enemies = [Enemy(k, x, y, lv['scale'], index) for k, x, y in lv['enemies']]
        self.boss = next((e for e in self.enemies if e.kind == 'Titan'), None)
        self.boss_dead = False
        self.treasure_pos = tile_center(*lv['treasure'])
        self.projectiles, self.particles, self.floaters = [], [], []
        self.level_time = 0.0
        self.level_kills = 0
        self.logs = [f'Entered {th["label"]}.']
        self.shake = 0
        self.fade = 45
        self.banner = 170
        self.seal_cd = 0
        self.grace = 150            # monsters stay calm for the first 2.5 seconds
        self.flow_origin, self.flow = None, None
        self.ap_path, self.ap_timer = [], 0
        self.init_ambient()

    # ------------------------------------------------------------------
    # SMALL UTILITIES
    # ------------------------------------------------------------------
    def log(self, msg):
        self.logs.append(msg)
        if len(self.logs) > 3:
            self.logs.pop(0)

    def add_floater(self, x, y, text, color):
        self.floaters.append([x, y, text, color, 42])

    def burst(self, x, y, color, n=10, speed=3.0, life=26, size=3, grav=0.0):
        if len(self.particles) > 500:
            return
        for _ in range(n):
            a = random.uniform(0, 2 * math.pi)
            s = random.uniform(0.4, 1.0) * speed
            lf = life * random.uniform(0.6, 1.0)
            self.particles.append([x, y, math.cos(a) * s, math.sin(a) * s, lf, lf, color, size, grav])

    def tile_at(self, pos):
        return tile_type(self.grid, int(pos[0] // T), int(pos[1] // T))

    def grid_changed(self):
        self.flow_origin = None

    def los(self, a, b):
        d = b - a
        dist = d.length()
        if dist < 1:
            return True
        n = int(dist // 12) + 1
        for i in range(1, n):
            if self.tile_at(a + d * (i / n)) in BLOCKS_SIGHT:
                return False
        return True

    def compute_flow(self):
        origin = tile_of(self.player.pos)
        if origin == self.flow_origin and self.flow is not None:
            return
        self.flow_origin = origin
        dist = [[None] * GRID_WIDTH for _ in range(GRID_HEIGHT)]
        ox, oy = origin
        if not (0 <= ox < GRID_WIDTH and 0 <= oy < GRID_HEIGHT):
            self.flow = dist
            return
        dist[oy][ox] = 0
        q = deque([origin])
        g = self.grid
        while q:
            x, y = q.popleft()
            for dx, dy in EIGHT_DIRS:
                nx, ny = x + dx, y + dy
                if not (0 <= nx < GRID_WIDTH and 0 <= ny < GRID_HEIGHT) or dist[ny][nx] is not None:
                    continue
                if g[ny][nx] in SOLID_FOR_ENEMY:
                    continue
                if dx and dy and (g[y][x + dx] in SOLID_FOR_ENEMY or g[y + dy][x] in SOLID_FOR_ENEMY):
                    continue
                dist[ny][nx] = dist[y][x] + 1
                q.append((nx, ny))
        self.flow = dist

    def flow_step(self, pos):
        """Direction an enemy should walk to reach the player around walls."""
        if self.flow is None:
            return None
        tx, ty = tile_of(pos)
        if not (0 <= tx < GRID_WIDTH and 0 <= ty < GRID_HEIGHT) or self.flow[ty][tx] is None:
            return None
        best, bd = None, self.flow[ty][tx]
        for dx, dy in EIGHT_DIRS:
            nx, ny = tx + dx, ty + dy
            if not (0 <= nx < GRID_WIDTH and 0 <= ny < GRID_HEIGHT):
                continue
            nd = self.flow[ny][nx]
            if nd is None or nd >= bd:
                continue
            if dx and dy and (self.grid[ty][tx + dx] in SOLID_FOR_ENEMY or self.grid[ty + dy][tx] in SOLID_FOR_ENEMY):
                continue
            best, bd = (nx, ny), nd
        if best is None:
            return None
        v = tile_center(*best) - pos
        return v.normalize() if v.length() > 1 else None

    # ------------------------------------------------------------------
    # COMBAT CALLBACKS
    # ------------------------------------------------------------------
    def damage_player(self, amount, src, knock, poison=False):
        p = self.player
        if self.state != 'PLAYING' or p.iframes > 0 or p.dash_t > 0:
            return False
        p.hp -= amount
        p.iframes = 40
        p.hurt_flash = 8
        v = p.pos - src
        if knock and v.length_squared() > 0:
            p.kb += v.normalize() * knock
        self.shake = max(self.shake, 7)
        self.add_floater(p.pos.x, p.pos.y - 36, f'-{amount}', (255, 90, 80))
        self.burst(p.pos.x, p.pos.y - 6, (220, 40, 40), 8, 3.0, 20, 3, 0.1)
        if poison:
            p.poison_ticks, p.poison_timer = 4, 30
            self.log('You are poisoned!')
        if p.hp <= 0:
            p.hp = 0
            self.state = 'GAMEOVER'
        return True

    def spawn_enemy(self, kind, near):
        for k in range(8):
            a = k * math.pi / 4
            pos = near + pygame.Vector2(math.cos(a) * 62, math.sin(a) * 62)
            if self.tile_at(pos) not in SOLID_FOR_ENEMY:
                e = Enemy(kind, 0, 0, self.level['scale'], self.level_index)
                e.pos, e.home = pos.copy(), pos.copy()
                e.aggro = True
                e.set_state('chase')
                self.enemies.append(e)
                self.burst(pos.x, pos.y, (142, 68, 173), 12, 3.0, 24, 3, 0.0)
                return e
        return None

    def boss_awake(self, boss):
        self.log('The Jungle Titan awakens!')
        self.shake = 14

    def boss_phase_change(self, boss):
        self.shake = 16
        if boss.phase == 2:
            self.log('The Titan roars - fire rings incoming!')
        else:
            self.log('ENRAGED! The Titan calls its spiders!')
            self.spawn_enemy('Spider', boss.pos)
            self.spawn_enemy('Spider', boss.pos)

    def boss_slam(self, boss, radius):
        self.shake = 18
        for i in range(24):
            a = i * 2 * math.pi / 24
            self.particles.append([boss.pos.x + math.cos(a) * 30, boss.pos.y + 14 + math.sin(a) * 18,
                                   math.cos(a) * 4.5, math.sin(a) * 3, 24, 24, (190, 170, 130), 4, 0.0])
        if (self.player.pos - boss.pos).length() <= radius + self.player.RADIUS:
            self.damage_player(boss.damage, boss.pos, 14)

    def kill_enemy(self, e):
        if e in self.enemies:
            self.enemies.remove(e)
        sp = e.spec
        self.score += sp['score']
        self.kills += 1
        self.level_kills += 1
        col = {'Slime': (98, 208, 94), 'Goblin': (112, 178, 72), 'Wolf': (150, 150, 165), 'Spider': (120, 80, 160),
               'Shaman': (150, 90, 200), 'Orc': (118, 148, 86), 'Titan': (255, 150, 60)}[e.kind]
        self.burst(e.pos.x, e.pos.y, col, 22 if e.kind != 'Titan' else 90, 4.0 if e.kind != 'Titan' else 7.0, 30, 4, 0.05)
        self.add_floater(e.pos.x, e.pos.y - 30, f'+{sp["score"]}', (255, 224, 90))
        self.log(f'Defeated {e.kind}!')
        if e.kind == 'Titan':
            self.boss_dead = True
            self.shake = 24
            self.log('The seal is broken! Claim the treasure!')
            return
        roll = random.random()
        if roll < (0.5 if sp.get('heavy') else 0.15):
            self.items.append(Item(e.pos.x, e.pos.y, 'potion', tile=False))
        elif roll < 0.5:
            self.items.append(Item(e.pos.x, e.pos.y, 'gem', tile=False))

    def sword_hit(self):
        p = self.player
        reach = 76
        hit_any = False
        for e in list(self.enemies):
            d = e.pos - p.pos
            dist = d.length()
            if dist < reach + e.radius and (dist < 30 or abs(ang_diff(math.atan2(d.y, d.x), p.angle)) < 1.3):
                dmg = p.damage + random.randint(-3, 3)
                dead = e.take_damage(dmg, p.pos, 9)
                self.add_floater(e.pos.x, e.pos.y - 28, str(dmg), (255, 255, 255))
                self.burst(e.pos.x, e.pos.y - 4, (255, 255, 220), 6, 3.0, 12, 2, 0.0)
                hit_any = True
                if dead:
                    self.kill_enemy(e)
        for pr in self.projectiles:                      # deflect fireballs
            d = pr.pos - p.pos
            if d.length() < 64 and abs(ang_diff(math.atan2(d.y, d.x), p.angle)) < 1.5:
                pr.alive = False
                self.burst(pr.pos.x, pr.pos.y - 8, (255, 230, 150), 10, 3.5, 16, 3, 0.0)
                self.add_floater(pr.pos.x, pr.pos.y - 22, 'Deflected!', (160, 230, 255))
                self.score += 5
                hit_any = True
        px, py = tile_of(p.pos)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                tx, ty = px + dx, py + dy
                if tile_type(self.grid, tx, ty) == TREE:
                    c = tile_center(tx, ty)
                    d = c - p.pos
                    if d.length() < 70 and abs(ang_diff(math.atan2(d.y, d.x), p.angle)) < 1.3:
                        self.grid[ty][tx] = GRASS
                        self.grid_changed()
                        self.burst(c.x, c.y - 10, self.theme['leaf'][1], 24, 3.5, 30, 4, 0.12)
                        self.burst(c.x, c.y + 6, self.theme['trunk'], 8, 2.5, 24, 3, 0.1)
                        self.log('Chopped down a tree!')
                        self.shake = max(self.shake, 4)
        if hit_any:
            self.shake = max(self.shake, 4)

    def use_potion(self):
        p = self.player
        if p.potions > 0 and p.hp < p.max_hp:
            p.potions -= 1
            heal = min(45, p.max_hp - p.hp)
            p.hp += heal
            p.poison_ticks = 0
            self.add_floater(p.pos.x, p.pos.y - 36, f'+{heal}', (120, 255, 150))
            self.burst(p.pos.x, p.pos.y - 6, (120, 255, 150), 14, 2.5, 26, 3, -0.05)
            self.log(f'Used Health Potion! +{heal} HP')

    # ------------------------------------------------------------------
    # AI AUTOPILOT & RADAR (A*)
    # ------------------------------------------------------------------
    def refresh_path(self):
        p = self.player
        start = tile_of(p.pos)
        best = None

        def consider(pos):
            nonlocal best
            path = astar_pathfinding(self.grid, start, tile_of(pos), p.keys)
            if path and (best is None or len(path) < len(best)):
                best = path

        if p.hp < p.max_hp * 0.5 and p.potions == 0:
            for it in self.items:
                if it.kind == 'potion':
                    consider(it.pos)
        if best is None:
            for it in self.items:
                if it.kind.endswith('_key'):
                    consider(it.pos)
        if best is None and self.level['boss_lock'] and self.boss and not self.boss_dead:
            consider(self.boss.pos)
        if best is None:
            consider(self.treasure_pos)
        self.ap_path = best or []

    def ap_tick(self):
        self.ap_timer -= 1
        if self.ap_timer <= 0:
            self.ap_timer = 10
            self.refresh_path()

    def autopilot(self):
        p = self.player
        self.ap_tick()
        move = pygame.Vector2(0, 0)
        if p.hp < p.max_hp * 0.4 and p.potions > 0:
            self.use_potion()
        if p.dash_cd <= 0:                                # dodge fireballs and heavy attacks
            for pr in self.projectiles:
                to = p.pos - pr.pos
                if to.length() < 85 and pr.vel.x * to.x + pr.vel.y * to.y > 0:
                    perp = pygame.Vector2(-pr.vel.y, pr.vel.x)
                    if perp.length_squared() > 0:
                        p.start_dash(perp.normalize())
                    break
            else:
                for e in self.enemies:
                    if e.state in ('slam_windup',) and (e.pos - p.pos).length() < 135:
                        away = p.pos - e.pos
                        if away.length_squared() > 0:
                            p.start_dash(away.normalize())
                        break
        nearest = None
        for e in self.enemies:
            d = (e.pos - p.pos).length()
            if nearest is None or d < nearest[0]:
                nearest = (d, e)
        if nearest and nearest[0] < 84 and p.hp > p.max_hp * 0.3:
            p.start_attack(self.enemies)
            return move
        while self.ap_path:
            c = tile_center(*self.ap_path[0])
            d = c - p.pos
            if d.length() < 8:
                self.ap_path.pop(0)
                continue
            return d.normalize()
        return move

    # ------------------------------------------------------------------
    # INPUT
    # ------------------------------------------------------------------
    def handle_input(self):
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()
            if event.type != pygame.KEYDOWN:
                continue
            k = event.key
            if self.state == 'TITLE':
                if k == pygame.K_RETURN:
                    self.start_game(0)
                elif k in (pygame.K_1, pygame.K_2, pygame.K_3):
                    self.start_game({pygame.K_1: 0, pygame.K_2: 1, pygame.K_3: 2}[k])
                elif k == pygame.K_ESCAPE:
                    pygame.quit()
                    sys.exit()
            elif self.state == 'PLAYING':
                if k in (pygame.K_LSHIFT, pygame.K_RSHIFT) and not self.ai_autoplay:
                    self.player.start_dash(self.read_move(pygame.key.get_pressed()))
                elif k == pygame.K_h:
                    self.use_potion()
                elif k == pygame.K_r:
                    self.ai_radar = not self.ai_radar
                elif k == pygame.K_q:
                    self.ai_autoplay = not self.ai_autoplay
                elif k in (pygame.K_p, pygame.K_ESCAPE):
                    self.state = 'PAUSED'
            elif self.state == 'PAUSED':
                if k in (pygame.K_p, pygame.K_ESCAPE):
                    self.state = 'PLAYING'
                elif k == pygame.K_t:
                    self.state = 'TITLE'
                    self.load_level(0)
            elif self.state == 'LEVEL_CLEAR':
                if k == pygame.K_RETURN:
                    p = self.player
                    carry = dict(max_hp=p.max_hp + 15, damage=p.damage + 4, hp=min(p.max_hp + 15, p.hp + 35),
                                 potions=p.potions, score=self.score, kills=self.kills)
                    self.load_level(self.level_index + 1, carry)
                    self.state = 'PLAYING'
            elif self.state == 'GAMEOVER':
                if k == pygame.K_RETURN:
                    self.load_level(self.level_index, self.level_start_carry)
                    self.state = 'PLAYING'
                elif k == pygame.K_ESCAPE:
                    self.state = 'TITLE'
                    self.load_level(0)
            elif self.state == 'WIN':
                if k == pygame.K_RETURN:
                    self.state = 'TITLE'
                    self.load_level(0)

    def start_game(self, index):
        self.ai_autoplay = False
        self.load_level(index, None)
        self.state = 'PLAYING'

    @staticmethod
    def read_move(keys):
        m = pygame.Vector2(0, 0)
        if keys[pygame.K_w] or keys[pygame.K_UP]:
            m.y -= 1
        if keys[pygame.K_s] or keys[pygame.K_DOWN]:
            m.y += 1
        if keys[pygame.K_a] or keys[pygame.K_LEFT]:
            m.x -= 1
        if keys[pygame.K_d] or keys[pygame.K_RIGHT]:
            m.x += 1
        return m

    # ------------------------------------------------------------------
    # UPDATE
    # ------------------------------------------------------------------
    def update_doors(self):
        p = self.player
        px, py = tile_of(p.pos)
        for ty in range(py - 1, py + 2):
            for tx in range(px - 1, px + 2):
                t = tile_type(self.grid, tx, ty)
                if t in DOOR_COLOR and p.keys[DOOR_COLOR[t]] > 0:
                    c = tile_center(tx, ty)
                    if (c - p.pos).length() < 52:
                        col = DOOR_COLOR[t]
                        p.keys[col] -= 1
                        self.grid[ty][tx] = PATH
                        self.grid_changed()
                        self.burst(c.x, c.y, KEY_COLORS[col], 26, 4.0, 34, 4, 0.05)
                        self.shake = max(self.shake, 5)
                        self.log(f'Unlocked the {col.upper()} gate!')

    def update_items(self):
        p = self.player
        for it in list(self.items):
            if (p.pos - it.pos).length() < 26:
                if it.kind.endswith('_key'):
                    col = it.kind.split('_')[0]
                    p.keys[col] += 1
                    self.log(f'Picked up the {col.upper()} key!')
                    self.burst(it.pos.x, it.pos.y, KEY_COLORS[col], 16, 3.0, 28, 3, -0.04)
                elif it.kind == 'potion':
                    p.potions = min(5, p.potions + 1)
                    self.log('Found a Health Potion!')
                    self.burst(it.pos.x, it.pos.y, (255, 120, 120), 12, 2.5, 24, 3, -0.04)
                else:
                    self.score += 25
                    self.add_floater(it.pos.x, it.pos.y - 14, '+25', (110, 255, 235))
                    self.burst(it.pos.x, it.pos.y, (110, 255, 235), 10, 2.5, 22, 2, -0.04)
                self.items.remove(it)

    def update_hazards(self):
        p = self.player
        if tile_type(self.grid, *tile_of(p.pos)) == THORN:
            self.damage_player(6, p.pos, 0)
        if p.poison_ticks > 0 and self.state == 'PLAYING':
            p.poison_timer -= 1
            if p.poison_timer <= 0:
                p.hp = max(1, p.hp - 2)                 # poison hurts but never kills
                p.poison_ticks -= 1
                p.poison_timer = 30
                self.add_floater(p.pos.x, p.pos.y - 36, '-2', (140, 255, 90))

    def treasure_open(self):
        return not self.level['boss_lock'] or self.boss_dead

    def update(self):
        p = self.player
        self.ticks += 1
        self.level_time += 1 / FPS
        keys = pygame.key.get_pressed()
        if self.ai_autoplay:
            move = self.autopilot()
        else:
            move = self.read_move(keys)
            if keys[pygame.K_SPACE]:
                p.start_attack(self.enemies)
            if self.ai_radar:
                self.ap_tick()
        p.update(self, move)
        if p.strike_now:
            p.strike_now = False
            self.sword_hit()
        self.update_doors()
        self.update_items()
        self.update_hazards()
        self.compute_flow()
        for e in list(self.enemies):
            e.update(self)
            if self.state != 'PLAYING':
                return
        self.separate_enemies()
        for pr in self.projectiles:
            pr.update(self)
        self.projectiles = [pr for pr in self.projectiles if pr.alive]
        if self.state != 'PLAYING':
            return
        self.update_effects()
        if self.seal_cd > 0:
            self.seal_cd -= 1
        if self.grace > 0:
            self.grace -= 1
        if (p.pos - self.treasure_pos).length() < 30:
            if self.treasure_open():
                self.finish_level()
            elif self.seal_cd <= 0:
                self.seal_cd = 120
                self.log('The chest is sealed by the Titan\'s magic!')

    def separate_enemies(self):
        es = self.enemies
        for i in range(len(es)):
            for j in range(i + 1, len(es)):
                a, b = es[i], es[j]
                d = a.pos - b.pos
                dist = d.length()
                m = a.radius + b.radius
                if 0 < dist < m:
                    push = d / dist * ((m - dist) * 0.5)
                    move_and_collide(a.pos, push.x, push.y, a.radius, self.grid, SOLID_FOR_ENEMY)
                    move_and_collide(b.pos, -push.x, -push.y, b.radius, self.grid, SOLID_FOR_ENEMY)

    def update_effects(self):
        for pt in self.particles:
            pt[0] += pt[2]
            pt[1] += pt[3]
            pt[3] += pt[8]
            pt[2] *= 0.96
            pt[4] -= 1
        self.particles = [pt for pt in self.particles if pt[4] > 0]
        for fl in self.floaters:
            fl[1] -= 0.6
            fl[4] -= 1
        self.floaters = [fl for fl in self.floaters if fl[4] > 0]
        if self.shake > 0:
            self.shake -= 1
        if self.fade > 0:
            self.fade -= 1
        if self.banner > 0:
            self.banner -= 1
        for a in self.ambient:
            a[0] += a[2] + math.sin(a[4]) * 0.3
            a[1] += a[3]
            a[4] += 0.03
            a[0] %= WORLD_W
            a[1] %= WORLD_H

    def finish_level(self):
        self.level_bonus = max(0, int(900 - self.level_time * 5))
        self.score += self.level_bonus
        self.burst(self.treasure_pos.x, self.treasure_pos.y, (255, 215, 90), 40, 6.0, 40, 4, 0.1)
        self.state = 'WIN' if self.level_index == len(LEVELS) - 1 else 'LEVEL_CLEAR'

    def objective_text(self):
        keys_left = [it for it in self.items if it.kind.endswith('_key')]
        doors_left = sum(1 for row in self.grid for t in row if t in DOOR_COLOR)
        if keys_left and doors_left:
            order = {'red': 0, 'blue': 1, 'gold': 2}
            col = sorted((it.kind.split('_')[0] for it in keys_left), key=lambda c: order[c])[0]
            return f'Find the {col.upper()} key'
        if doors_left:
            return 'Reach the locked gate'
        if self.level['boss_lock'] and not self.boss_dead:
            return 'Defeat the Jungle Titan!'
        return 'Reach the treasure chest!'

    # ------------------------------------------------------------------
    # AMBIENT PARTICLES
    # ------------------------------------------------------------------
    def init_ambient(self):
        self.ambient = [[random.uniform(0, WORLD_W), random.uniform(0, WORLD_H), random.uniform(-0.3, 0.3),
                         random.uniform(-0.25, 0.1), random.uniform(0, 6.28)] for _ in range(26)]

    def draw_ambient(self, surf):
        kind, col = self.theme['amb_kind'], self.theme['ambient']
        for a in self.ambient:
            tw = 0.5 + 0.5 * math.sin(a[4] * 2)
            if kind == 'pollen':
                disc(surf, col, a[0], a[1], 2)
            else:
                draw_glow(surf, a[0], a[1], 8, col, 30 + int(60 * tw))
                disc(surf, mix(col, (255, 255, 255), 0.5), a[0], a[1], 1)

    # ------------------------------------------------------------------
    # DRAWING
    # ------------------------------------------------------------------
    def text(self, s, size, color):
        key = (s, size, color)
        surf = self.text_cache.get(key)
        if surf is None:
            if len(self.text_cache) > 500:
                self.text_cache.clear()
            surf = self.fonts[size].render(s, True, color)
            self.text_cache[key] = surf
        return surf

    def put_text(self, surf, s, size, color, x, y, anchor='l', shadow=True):
        t = self.text(s, size, color)
        w = t.get_width()
        px = x if anchor == 'l' else (x - w // 2 if anchor == 'c' else x - w)
        if shadow:
            surf.blit(self.text(s, size, (0, 0, 0)), (px + 1, y + 1))
        surf.blit(t, (px, y))

    def panel(self, surf, x, y, w, h, alpha=215, border=(70, 80, 100)):
        key = (w, h, alpha, border)
        p = self.panel_cache.get(key)
        if p is None:
            p = new_surf(w, h)
            pygame.draw.rect(p, (14, 18, 26, alpha), (0, 0, w, h), border_radius=8)
            pygame.draw.rect(p, border + (255,), (0, 0, w, h), 2, border_radius=8)
            self.panel_cache[key] = p
        surf.blit(p, (x, y))

    def draw_radar(self, w):
        pts = self.ap_path
        if not pts:
            return
        pulse = 0.5 + 0.5 * math.sin(self.ticks * 0.15)
        for i, (tx, ty) in enumerate(pts):
            c = tile_center(tx, ty)
            disc(w, COLOR_PATH, c.x, c.y + 6, 3 + (1 if (i + self.ticks // 6) % 4 == 0 else 0))
        end = tile_center(*pts[-1])
        disc(w, COLOR_PATH, end.x, end.y + 6, 8 + pulse * 3, 2)

    def render_world(self):
        w = self.world
        w.blit(self.ground, (0, 0))
        t = self.ticks
        col = self.theme['w_light']
        for tx, ty in self.water_cells:
            for k in range(2):
                ox = (t * 0.4 + k * 23 + tx * 11 + ty * 7) % (T - 12)
                oy = 9 + k * 22 + math.sin((t + tx * 9) * 0.05 + k) * 2
                seg(w, col, (tx * T + ox, ty * T + oy), (tx * T + ox + 10, ty * T + oy), 1)
        if self.ai_radar or self.ai_autoplay:
            self.draw_radar(w)
        for e in self.enemies:
            e.draw_telegraph(w)

        buckets = [[] for _ in range(GRID_HEIGHT)]

        def row_of(y):
            return clamp(int(y // T), 0, GRID_HEIGHT - 1)
        for tx, ty in self.sprite_cells:
            tt = self.grid[ty][tx]
            if tt in (TREE, ROCK, DOOR_RED, DOOR_BLUE, DOOR_GOLD):
                buckets[ty].append(((ty + 1) * T - 2, 0, (tt, tx, ty)))
        for it in self.items:
            buckets[row_of(it.pos.y)].append((it.pos.y + 8, 1, it))
        buckets[row_of(self.treasure_pos.y)].append((self.treasure_pos.y + 14, 1, 'chest'))
        for e in self.enemies:
            buckets[row_of(e.pos.y)].append((e.pos.y + e.radius, 2, e))
        p = self.player
        buckets[row_of(p.pos.y)].append((p.pos.y + p.RADIUS, 2, p))
        for ty in range(GRID_HEIGHT):
            layer = self.wall_layers.get(ty)
            if layer is not None:
                w.blit(layer, (0, ty * T - OVERHANG))
            for _, kind, obj in sorted(buckets[ty], key=lambda b: b[0]):
                if kind == 0:
                    self.sprites.draw(w, obj[0], obj[1], obj[2])
                elif obj == 'chest':
                    draw_treasure_chest(w, self.treasure_pos.x, self.treasure_pos.y, t, not self.treasure_open())
                else:
                    obj.draw(w, t)
        for pr in self.projectiles:
            pr.draw(w, t)
        for pt in self.particles:
            r = max(1, int(pt[7] * pt[4] / pt[5]))
            disc(w, pt[6], pt[0], pt[1], r)
        self.draw_ambient(w)
        w.blit(self.vignette, (0, 0))
        for fl in self.floaters:
            self.put_text(w, fl[2], 'm', fl[3], int(fl[0]), int(fl[1]), 'c')

    def draw_top_ui(self):
        """Only small, unobtrusive overlays on the playfield (so the hero is never hidden)."""
        s = self.screen
        self.panel(s, SCREEN_WIDTH - 290, 8, 282, 40, alpha=150)
        self.put_text(s, 'OBJECTIVE', 's', (150, 160, 180), SCREEN_WIDTH - 280, 11)
        self.put_text(s, self.objective_text(), 'm', GOLD, SCREEN_WIDTH - 280, 26)
        boss_bar = self.boss and not self.boss_dead and self.boss.aggro
        if boss_bar:
            bw = 420
            bx = SCREEN_WIDTH // 2 - bw // 2
            self.panel(s, bx - 10, 8, bw + 20, 44, alpha=170, border=(142, 68, 173))
            self.put_text(s, 'THE JUNGLE TITAN', 's', (230, 200, 255), SCREEN_WIDTH // 2, 12, 'c')
            box(s, (60, 20, 30), bx, 32, bw, 12, r=4)
            box(s, (200, 60, 200) if self.boss.phase < 3 else (255, 70, 70), bx, 32, bw * max(0, self.boss.hp) / self.boss.max_hp, 12, r=4)
        if self.ai_autoplay:
            self.put_text(s, 'AUTOPILOT ON', 'm', (110, 255, 160), SCREEN_WIDTH // 2, 58 if boss_bar else 12, 'c')

    def draw_hud(self):
        s = self.screen
        p = self.player
        y0 = WORLD_H
        pygame.draw.rect(s, COLOR_HUD_BG, (0, y0, SCREEN_WIDTH, HUD_H))
        pygame.draw.line(s, (60, 70, 85), (0, y0), (SCREEN_WIDTH, y0), 2)
        # --- left column: level, health, dash ---
        self.put_text(s, self.level['name'], 'm', GOLD, 16, y0 + 8)
        draw_heart_icon(s, 28, y0 + 38)
        self.put_text(s, f'HP  {max(0, p.hp)} / {p.max_hp}', 'm', COLOR_TEXT, 48, y0 + 28)
        ratio = clamp(p.hp / p.max_hp, 0, 1)
        bar_col = (80, 220, 110) if ratio > 0.5 else (240, 200, 60) if ratio > 0.25 else (230, 70, 60)
        box(s, (60, 22, 22), 48, y0 + 48, 250, 12, r=4)
        box(s, bar_col, 48, y0 + 48, 250 * ratio, 12, r=4)
        dash_ratio = 1 - p.dash_cd / DASH_COOLDOWN
        box(s, (30, 40, 60), 48, y0 + 66, 250, 6, r=3)
        box(s, (90, 190, 255) if dash_ratio >= 1 else (70, 110, 150), 48, y0 + 66, 250 * dash_ratio, 6, r=3)
        self.put_text(s, 'DASH', 's', (150, 190, 230), 304, y0 + 62)
        if p.poison_ticks > 0:
            self.put_text(s, 'POISONED', 's', (140, 255, 90), 298, y0 + 30, 'r')
        # --- middle column: keys, potions, score ---
        x = 380
        for col in ('red', 'blue', 'gold'):
            draw_key_icon(s, x, y0 + 21, KEY_COLORS[col], 1.2)
            self.put_text(s, f'x{p.keys[col]}', 'm', KEY_COLORS[col], x + 12, y0 + 10)
            x += 64
        draw_potion_icon(s, 585, y0 + 22, 1.0)
        self.put_text(s, f'x{p.potions}', 'm', (255, 150, 150), 599, y0 + 10)
        draw_gem_icon(s, 645, y0 + 21, 1.0)
        self.put_text(s, f'{self.score}', 'm', (120, 255, 235), 659, y0 + 10)
        self.put_text(s, f'Sword {p.damage}', 's', (200, 210, 225), 380, y0 + 38)
        self.put_text(s, f'Enemies {len(self.enemies)}', 's', (200, 210, 225), 470, y0 + 38)
        self.put_text(s, f'Time {int(self.level_time)}s', 's', (200, 210, 225), 570, y0 + 38)
        ctrl = 'WASD/Arrows Move | SPACE Attack | SHIFT Dash | H Potion | R Radar | Q Autopilot | P Pause'
        self.put_text(s, ctrl, 's', (130, 142, 160), 380, y0 + 74)
        # --- right column: message log ---
        for i, line in enumerate(reversed(self.logs)):
            shade_v = (230, 235, 245) if i == 0 else (150, 158, 172)
            self.put_text(s, line[:40], 's', shade_v, SCREEN_WIDTH - 16, y0 + 10 + i * 18, 'r')

    def draw_overlay_dim(self, alpha):
        d = new_surf(SCREEN_WIDTH, WORLD_H)
        d.fill((0, 0, 0, alpha))
        self.screen.blit(d, (0, 0))

    def draw_banner(self):
        if self.banner <= 0:
            return
        k = clamp(min(1.0, self.banner / 40.0, (170 - self.banner) / 25.0), 0.0, 1.0)
        band = new_surf(SCREEN_WIDTH, 120)
        band.fill((8, 12, 18, int(170 * k)))
        self.screen.blit(band, (0, 130))
        for txt, size, col, y in ((self.level['name'], 'xl', GOLD, 140), (self.level['blurb'], 'm', COLOR_TEXT, 200)):
            t = self.text(txt, size, col).copy()
            t.set_alpha(int(255 * k))
            self.screen.blit(t, (SCREEN_WIDTH // 2 - t.get_width() // 2, y))

    def draw_title(self):
        s = self.screen
        self.draw_overlay_dim(150)
        self.panel(s, SCREEN_WIDTH // 2 - 430, 70, 860, 520, alpha=225, border=(200, 160, 40))
        self.put_text(s, 'AI TREASURE HUNT', 'xxl', GOLD, SCREEN_WIDTH // 2, 92, 'c')
        self.put_text(s, 'JUNGLE EDITION', 'l', (130, 230, 150), SCREEN_WIDTH // 2, 158, 'c')
        if self.title_hero is None:
            self.title_hero = pygame.transform.smoothscale(hero_sprite('down', 0, False), (48 * 4, 66 * 4))
        s.blit(self.title_hero, (SCREEN_WIDTH // 2 - 430 + 50, 230))
        x = SCREEN_WIDTH // 2 - 170
        lines = [('1  Sunlit Meadow', (150, 230, 120)), ('2  Emerald Jungle', (90, 220, 150)), ('3  Ancient Temple', (150, 200, 200))]
        self.put_text(s, 'THREE LEVELS', 'm', COLOR_TEXT, x, 215)
        for i, (txt, col) in enumerate(lines):
            self.put_text(s, txt, 'l', col, x, 245 + i * 30)
        ctl = ['WASD / Arrows  -  move', 'SPACE  -  sword (also chops trees,', '            deflects fireballs)', 'SHIFT  -  dash (dodge attacks)',
               'H  -  potion       R  -  AI radar', 'Q  -  AI autopilot   P  -  pause']
        for i, c in enumerate(ctl):
            self.put_text(s, c, 's', (200, 210, 225), x, 350 + i * 20)
        self.put_text(s, 'Press ENTER to start  (or 1 / 2 / 3 to pick a level)', 'l', (255, 255, 255), SCREEN_WIDTH // 2, 520, 'c')

    def draw_center_panel(self, title, title_col, lines, footer):
        s = self.screen
        self.draw_overlay_dim(170)
        self.panel(s, SCREEN_WIDTH // 2 - 300, 180, 600, 300, alpha=230, border=title_col)
        self.put_text(s, title, 'xl', title_col, SCREEN_WIDTH // 2, 200, 'c')
        for i, ln in enumerate(lines):
            self.put_text(s, ln, 'm', COLOR_TEXT, SCREEN_WIDTH // 2, 275 + i * 28, 'c')
        self.put_text(s, footer, 'l', (255, 255, 255), SCREEN_WIDTH // 2, 430, 'c')

    def draw(self):
        s = self.screen
        s.fill((0, 0, 0))
        self.render_world()
        ox = oy = 0
        if self.shake > 0 and self.state == 'PLAYING':
            m = min(8, self.shake // 2 + 1)
            ox, oy = random.randint(-m, m), random.randint(-m, m)
        s.blit(self.world, (ox, oy))
        if self.state == 'TITLE':
            self.draw_title()
            pygame.display.flip()
            return
        self.draw_top_ui()
        self.draw_hud()
        if self.fade > 0:
            f = new_surf(SCREEN_WIDTH, WORLD_H)
            f.fill((0, 0, 0, int(255 * self.fade / 45)))
            s.blit(f, (0, 0))
        if self.state == 'PLAYING':
            self.draw_banner()
        elif self.state == 'PAUSED':
            self.draw_center_panel('PAUSED', (120, 200, 255),
                                   ['P / ESC  -  resume', 'T  -  quit to title', f'Score {self.score}   Kills {self.kills}'],
                                   'Take a breath, hero.')
        elif self.state == 'LEVEL_CLEAR':
            self.draw_center_panel('LEVEL CLEARED!', (110, 255, 160),
                                   [f'Time  {int(self.level_time)}s     Monsters defeated  {self.level_kills}',
                                    f'Time bonus  +{self.level_bonus}', f'Score  {self.score}',
                                    'Sword +4 damage    Max HP +15    Healed +35'],
                                   'Press ENTER for the next level')
        elif self.state == 'GAMEOVER':
            self.draw_center_panel('YOU WERE DEFEATED', (231, 76, 60),
                                   [f'Score  {self.score}', 'The jungle claims another adventurer...'],
                                   'ENTER  retry level      ESC  title')
        elif self.state == 'WIN':
            self.draw_center_panel('VICTORY!', GOLD,
                                   ['The Jungle Titan is defeated and the treasure is yours!',
                                    f'Final score  {self.score}', f'Monsters defeated  {self.kills}'],
                                   'Press ENTER to return to the title')
        pygame.display.flip()

    # ------------------------------------------------------------------
    # MAIN LOOP
    # ------------------------------------------------------------------
    def step(self):
        self.clock.tick(FPS)
        self.handle_input()
        if self.state == 'PLAYING':
            self.update()
        else:
            self.ticks += 1
            if self.state in ('LEVEL_CLEAR', 'WIN', 'TITLE'):
                self.update_effects()
        self.draw()

    def run(self):
        while True:
            self.step()


if __name__ == '__main__':
    AITreasureHunt().run()
