#!/usr/bin/env python3
"""Keep the lamp for one night.

You are looking down on a lighthouse. The beam goes round. You only know about
the things it happens to touch, until morning, when you find out what else was
there.

Every date has its own night, the same for everyone who keeps it. The night is
as long as that night really is (one hour takes six seconds), so December is a
longer watch than June. The moon is the real moon.

    python3 lamp.py                     tonight
    python3 lamp.py --date 2027-06-21   some other night
    python3 lamp.py --lat 60            further north (default 50)
    python3 lamp.py --log               skip the watching, just read the log

Ctrl-C to leave early. The lamp doesn't mind.
"""
import argparse
import datetime as dt
import math
import random
import shutil
import sys
import time

TAU = math.tau
TICKS_PER_HOUR = 120      # simulation steps in an hour of night
SECONDS_PER_HOUR = 6.0    # how long that hour takes to watch
SWEEPS_PER_HOUR = 1.5
DAWN = 1.2                # hours of growing light before sunrise

# (sprite, what the log says by lamplight, what it says if only dawn finds it)
VISITORS = [
    ("<==|", "A trawler, low in the water. A good catch, or a slow leak.",
     "A trawler, already heading home."),
    ("_/|_", "A small sail. Nobody should be out in that.",
     "A small sail. They made it through without me noticing."),
    ("~~^", "A fin. Only the one.", "A fin, going the other way."),
    ("(__)~", "A whale came up, breathed, and stayed a while.",
     "A whale. It may have been there all night."),
    ("[##]", "A shipping container, afloat, doors shut.",
     "A shipping container. The doors are open now."),
    ("o", "One buoy, off its mooring.", "The buoy has wandered."),
    ("v v v", "Geese, late, and arguing about it.", "Geese on the water, asleep."),
    ("(\")", "A seal, looking at the lamp. I looked back.",
     "A seal, looking as if it had been waiting to be seen."),
    ("=====", "A raft of timber. No sign of what it used to be.",
     "Timber on the tide. Enough for a shed."),
    (":::", "Herring near the surface, a whole field of them shining.",
     "Gulls where the herring must have been."),
    ("u", "A rowing boat, empty, oars neatly stowed.",
     "A rowing boat. Someone is asleep in it."),
    ("<#####>", "The night ferry, every window lit. They can't see me, only the light.",
     "The night ferry, late, its lights still on in the daylight."),
    ("*", "A lantern on the water, very small.",
     "A paper lantern, gone out."),
    ("!", "A bottle. Too far to reach. There is something in it.",
     "A bottle on the rocks below the door. The note says: thank you for the light."),
]
RARE = [
    ("( )", "The moon's reflection, but in the wrong place.",
     "A round patch of calm water. No reason for it."),
    ("i", "Another lighthouse. There is no other lighthouse.",
     "Nothing at all where I had an odd feeling about the dark."),
    ("?", "I don't know what that was. It was polite about it.",
     "Large ripples, spreading, from nothing."),
]


# --- the real sky ---------------------------------------------------------

def days_since_2000(date):
    """Days from J2000 to the midnight in the middle of this date's night."""
    return (date - dt.date(2000, 1, 1)).days + 0.5


def night_hours(date, lat):
    d = days_since_2000(date)
    g = math.radians(357.529 + 0.98560028 * d)
    lon = math.radians(280.459 + 0.98564736 * d
                       + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g))
    dec = math.asin(math.sin(math.radians(23.439)) * math.sin(lon))
    phi = math.radians(lat)
    # -0.833 degrees: refraction, and the sun being a disc and not a point
    c = ((math.sin(math.radians(-0.833)) - math.sin(phi) * math.sin(dec))
         / (math.cos(phi) * math.cos(dec)))
    return 24 - 2 * math.degrees(math.acos(max(-1, min(1, c)))) / 15


def moon(date):
    """(fraction lit, name)"""
    age = ((days_since_2000(date) - 5.26) / 29.530588853) % 1
    names = ["new moon", "waxing crescent", "half moon, waxing", "waxing gibbous",
             "full moon", "waning gibbous", "half moon, waning", "waning crescent"]
    return (1 - math.cos(TAU * age)) / 2, names[int(age * 8 + 0.5) % 8]


# --- the night ------------------------------------------------------------

class Visitor:
    def __init__(self, rng, kind, hours):
        self.sprite, self.by_lamp, self.by_dawn = kind
        angle, r = rng.uniform(0, TAU), rng.uniform(0.35, 0.85)
        self.x, self.y = r * math.cos(angle), r * math.sin(angle)
        heading, speed = rng.uniform(0, TAU), rng.uniform(0.01, 0.05)
        self.vx, self.vy = speed * math.cos(heading), speed * math.sin(heading)
        # Position is where it is at `mid`; it is only here for a while around then.
        self.mid = rng.uniform(0.05, 1.0) * hours
        self.stay = rng.uniform(0.25, 2.5)
        # Shy ones slip out of the light. Most of those are still about at dawn.
        self.shy = rng.random() < 0.35
        if self.shy and rng.random() < 0.7:
            self.mid = hours - rng.uniform(0, 0.2)
        self.seen = None

    def at(self, hour):
        """Where it is, or None if it isn't here."""
        away = hour - self.mid
        if abs(away) > self.stay:
            return None
        x, y = self.x + self.vx * away, self.y + self.vy * away
        return (x, y) if max(abs(x), abs(y)) < 0.95 else None


class Night:
    def __init__(self, date, lat):
        self.date = date
        self.hours = night_hours(date, lat)
        self.change = self.hours - night_hours(date - dt.timedelta(days=1), lat)
        self.moonlight, self.moon_name = moon(date)
        self.has_dawn = self.hours < 24
        rng = random.Random(date.isoformat())
        cast = rng.sample(VISITORS, rng.randint(7, 10))
        if rng.random() < 0.3:
            cast.append(rng.choice(RARE))
        self.visitors = [Visitor(rng, kind, self.hours) for kind in cast]
        self.ticks = round(self.hours * TICKS_PER_HOUR)
        self.tick = 0
        self.log = []

    @property
    def hour(self):
        return self.tick / TICKS_PER_HOUR

    @property
    def beam(self):
        return self.hour * SWEEPS_PER_HOUR * TAU % TAU

    @property
    def daylight(self):
        if not self.has_dawn:
            return 0.0
        return max(0.0, min(1.0, 1 - (self.hours - self.hour) / DAWN))

    def clock(self):
        minutes = round((24 - self.hours / 2 + self.hour) * 60) % 1440
        return f"{minutes // 60:02}:{minutes % 60:02}"

    def step(self):
        self.tick += 1
        width = TAU * SWEEPS_PER_HOUR / TICKS_PER_HOUR
        for v in self.visitors:
            where = v.at(self.hour)
            if v.seen or not where:
                continue
            behind = (self.beam - math.atan2(where[1], where[0])) % TAU
            if not v.shy and behind <= width * 1.5 and self.daylight < 0.5:
                v.seen = "lamp"
                self.log.append((self.clock(), v.by_lamp))
            elif self.daylight >= 0.8:
                v.seen = "dawn"
                self.log.append((self.clock(), v.by_dawn))

    def title(self):
        h, m = divmod(round(self.hours * 60), 60)
        trend = ("the same as" if self.change == 0 else
                 "longer than" if self.change > 0 else "shorter than")
        return (f"{self.date.day} {self.date:%B %Y}. {h}h {m:02}m of dark, "
                f"{trend} last night. {self.moon_name.capitalize()}.")

    def closing(self):
        missed = sum(v.seen is None for v in self.visitors)
        end = "Lamp out." if self.has_dawn else "No sunrise today. Lamp stays lit."
        if missed == 0:
            return f"{end} I think I saw everything."
        things = "One thing" if missed == 1 else f"{missed} things"
        return f"{end} {things} went by in the dark that I will never know about."


# --- drawing --------------------------------------------------------------

def mix(a, b, t):
    return tuple(round(p + (q - p) * t) for p, q in zip(a, b))


def frame(night, cols, rows, colour=True):
    day, beam, hour = night.daylight, night.beam, night.hour
    overlay = {}

    def place(text, x, y):
        left = round((x + 1) / 2 * (cols - 1)) - len(text) // 2
        row = round((y + 1) / 2 * (rows - 1))
        for i, ch in enumerate(text):
            if ch != " ":
                overlay[row, left + i] = ch

    for v in night.visitors:
        where = v.at(hour)
        if where and (not v.shy or day >= 0.8):
            place(v.sprite, *where)

    dark = mix((3, 5, 14), (12, 18, 38), night.moonlight)
    lines = []
    for r in range(rows):
        y = 2 * r / (rows - 1) - 1
        line, last = [], None
        for c in range(cols):
            x = 2 * c / (cols - 1) - 1
            dist = math.hypot(x, y)
            behind = (beam - math.atan2(y, x)) % TAU
            lamp = math.exp(-behind * 2.2) * max(0.0, 1.15 - 0.6 * dist) * (1 - day)
            light = min(1.0, lamp + day)
            swell = (math.sin(x * 9 + y * 5 + hour * 5)
                     + math.sin(y * 17 - x * 4 + hour * 3.1)
                     + math.sin(x * 23 + y * 41 - hour * 7) * 0.8)
            water = "~" if swell > 1.7 else "-" if swell > 1.1 else " "
            thing = overlay.get((r, c))
            if dist < 0.075:
                ch, fg, bg = "@", (255, 236, 170), mix((90, 70, 30), (120, 130, 130), day)
            else:
                lit = mix((92, 78, 40), (120, 165, 185), day)
                bg = mix(dark, lit, light * 0.75)
                if thing:
                    ch = thing if light > 0.06 else water
                    fg = mix(bg, mix((255, 246, 215), (15, 30, 45), day), min(1, light * 1.6))
                else:
                    ch, fg = water, mix(bg, (205, 215, 225), 0.10 + 0.35 * light)
            if colour and (fg, bg) != last:
                line.append("\x1b[38;2;%d;%d;%d;48;2;%d;%d;%dm" % (*fg, *bg))
                last = fg, bg
            line.append(ch)
        lines.append("".join(line) + ("\x1b[0m" if colour else ""))
    return lines


def watch(night):
    out = sys.stdout
    out.write("\x1b[?1049h\x1b[?25l")
    try:
        start, size = time.monotonic(), None
        while night.tick < night.ticks:
            term = shutil.get_terminal_size()
            if term != size:
                size = term
                out.write("\x1b[0m\x1b[2J")
            cols = max(20, min(120, term.columns))
            rows = max(8, min(36, term.lines - 7))
            text = [night.title()[:cols]] + frame(night, cols, rows)
            text += [""] + [f"{t}  {s}"[:cols] for t, s in night.log[-3:]]
            text += [""] * (rows + 5 - len(text)) + [night.clock()]
            out.write("\x1b[H" + "\x1b[K\n".join(text) + "\x1b[K")
            out.flush()
            # Slow terminals drop frames; the night still takes as long as it takes.
            due = (time.monotonic() - start) / SECONDS_PER_HOUR * TICKS_PER_HOUR
            while night.tick < min(due, night.ticks):
                night.step()
            time.sleep(1 / 24)
        time.sleep(3)
        return True
    except KeyboardInterrupt:
        return False
    finally:
        out.write("\x1b[0m\x1b[?25h\x1b[?1049l")
        out.flush()


def main():
    p = argparse.ArgumentParser(description="Keep the lamp for one night.")
    p.add_argument("--date", type=dt.date.fromisoformat, default=dt.date.today())
    p.add_argument("--lat", type=float, default=50.0)
    p.add_argument("--log", action="store_true", help="print the log without the watch")
    args = p.parse_args()
    if not -89 <= args.lat <= 89:
        p.error("--lat must be between -89 and 89")

    night = Night(args.date, args.lat)
    if night.ticks == 0:
        print(f"{args.date.day} {args.date:%B %Y}. The sun does not set tonight. Lamp not needed.")
        return
    if args.log or not sys.stdout.isatty():
        while night.tick < night.ticks:
            night.step()
        finished = True
    else:
        finished = watch(night)

    print(night.title() + "\n")
    for when, what in night.log:
        print(f"  {when}  {what}")
    if night.log:
        print()
    print(night.closing() if finished else f"Left the lamp at {night.clock()}. It kept going round.")


if __name__ == "__main__":
    main()
