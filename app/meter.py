"""The fight: who dealt how much, which effects are on whom with how many stacks, and the
JSON file each finished fight is saved to."""
import collections, json, os, re, struct, threading, time

from capture import DEFAULT_PORTS, Stream
from gamedata import (EFFECT_ICONS, EFFECTS, MONSTER_ACTORS, MONSTER_NAMES, ULT_IS_R, effect_key, effect_name,
                      hero_name, skill_key, skill_role, split_skill, BASE_PARTS)
from i18n import lang, tr
from paths import LOG
from protocol import (BadImpact, KeyLearner, decrypt, parse_buffs, parse_impact_strict,
                      parse_object_impact, parse_property, parse_roster, parse_spawn, parse_use_skill,
                      IMPACT_MSGS, MSG_ABILITY, MSG_BUFF_END, MSG_BUFFS, MSG_IMPACT, MSG_PROPERTY, MSG_ROSTER,
                      MSG_RUN_LEVEL, MSG_SPAWN, MSG_USE_SKILL, PROP_HP)

FORMAT = "rekkfy-fight"                         # history files
HISTORY_MAX = 300                               # history files kept
COOLDOWN_SUFFIX = "_cooltime"                   # a skill on cooldown (no damage, not a cast)
BOSS_GRACE = 5.0                                # s after a boss kill that still belong to that fight
LOG_MAX = 5 * 1024 * 1024
# the guild boss, Demonic Beast Akumu: it puts ULT_START on itself, charges for ULT_CHARGE s and
# ULT_HIT lands. With every crystal broken first, the ultimate is stopped and STUN is on it (15 s).
# The same buff can come as the ultimate lands (the crystals left go away): that is not a stun.
# its crystals, by table id (they have no name in the game's files)
CRYSTALS = {50700102: "Fire crystal", 50700103: "Ice crystal", 50700104: "Thunder crystal",
            50700105: "Wind crystal", 50700106: "Earth crystal"}
AKUMU, ULT_START, ULT_HIT = "acumu_demon", "51300084_skill_1_start", "51300084_skill_1_end"
ULT_CHARGE, STUN, SHUTDOWN = 31.4, 305033013, 302082022       # SHUTDOWN: Gowther's, holds the ultimate back


class Stats:
    """Damage done, of a whole actor and of each hero."""

    def __init__(self):
        self.done = 0


class Actor(Stats):
    def __init__(self):
        super().__init__()
        self.heroes = collections.defaultdict(Stats)   # hero name -> that hero's share


class Meter:
    show_names = True                          # setting: character names instead of Player 2, ...

    def __init__(self, log=True, history_dir=None):
        self.lock = threading.Lock()
        self.history_dir = history_dir                          # finished fights go here (None: not saved)
        self.saved = 0                                          # fights saved (the history list reloads)
        self.key = KeyLearner()
        self.streams = collections.defaultdict(Stream)
        self.pending_impacts = collections.deque(maxlen=5000)  # (t, raw) seen before key known
        self.pending_buffs = collections.deque(maxlen=20000)   # effects (10049) seen before it, too
        self.my_skills = {}                                     # skill -> last time used
        self.me = set()
        self.names = {}                                         # actor id -> hero name
        self.current_hero = {}                                  # actor id -> hero last seen
        self.players = set()
        self.player_order = []                                  # players in order of first appearance
        self.prefix_actor = {}                                  # 'tristan_sworddual' -> actor using it
        self.main_actors = set()                                # actors seen using a skill directly
        self.owner = {}                                         # skill object actor -> its hero
        self.spawn_owner = {}                                   # summon actor -> player, from its spawn
        self.roster = {}                                        # player actor -> character name (10140)
        self.roster_t = 0.0                                     # capture time of the last list
        self.boss_ids = set()                                   # actors whose spawn id says boss
        self.akumu = None                                       # its actor id
        self.ult = self.stun = None                             # charge start / (start, end), server time
        self.boss_mode = True                                   # a boss kill ends (and saves) the fight
        self.buff_offset = None                                 # capture time - server time (s)
        self.last_t = 0.0                                       # capture time of the last packet
        self.reset()
        self.packets = 0
        self.impacts = 0
        self.last_packet = 0.0
        self.first_packet = 0.0
        self.s2c_packets = 0                                    # 0 with outgoing ones: firewall
        self.ports = DEFAULT_PORTS
        self.auto_reset = 0                                     # s idle before a reset (0 = manual only)
        self.last_damage_wall = 0.0                             # wall clock of the party's last damage
        self.last_active = None                                 # capture time of it
        self.server = None                                      # "ip:port" of the game server
        self.my_heroes = set()                                  # hero ids in your cast requests
        self.ability_msgs = collections.deque(maxlen=64)        # (t, raw) 10100 stat sheets
        self.me_actor = None                                    # your actor id, from them
        self.spawns = {}                                        # actor id -> (name, HP at spawn)
        self.msg_hp = {}                                        # target -> lowest HP in this message
        self.rejected = 0
        self.debug = None
        if log:
            try:
                self.debug = open(LOG, "w", encoding="utf-8")
            except OSError:
                pass

    def log(self, t, text):
        """rekkfy.log: rooms, saved fights and connection problems."""
        if self.debug is None:
            return
        try:
            if self.debug.tell() > LOG_MAX:
                return
            self.debug.write(f"{t:.3f} {text}\n")
            self.debug.flush()
        except (OSError, ValueError):
            pass

    def check_idle(self):
        """Auto reset on the clock too, not only when the next hit arrives: after
        auto_reset s in which the party dealt and took no damage, the fight is saved to
        the history and the live meter cleared."""
        with self.lock:
            if self.auto_reset and self.t1 is not None and self.last_active is not None and \
                    time.time() - self.last_damage_wall > self.auto_reset:
                self.reset()
                return True
        return False

    def reset(self, keep_after=None):
        """Saves the fight to the history, then clears it. keep_after: an automatic reset on the
        next fight's first hit; effects still on after that time stay."""
        if hasattr(self, "actors"):
            self.save_fight()
        off, now = self.buff_offset or 0, getattr(self, "last_t", 0)
        ref = keep_after if keep_after is not None else now
        self.buffs = {k: b for k, b in getattr(self, "buffs", {}).items()
                      if (b["end"] + off > ref if b["end"] is not None else now - b["seen"] < 600)}
        self.frozen = None                                      # boss mode: the time the last boss died
        self.actors = collections.defaultdict(Actor)
        self.enemies = {}                                       # target id -> HP tracking
        self.t0 = self.t1 = None

    # ---- input
    def feed(self, t, src, sport, dst, dport, seq, payload, ports):
        with self.lock:
            self.packets += 1
            self.last_packet = time.time()
            self.last_t = t
            self.first_packet = self.first_packet or self.last_packet
            s2c = ports[0] <= sport <= ports[1]
            if s2c:
                self.server = f"{src}:{sport}"
                self.s2c_packets += 1
            st = self.streams[(src, sport, dst, dport)]
            st.feed(seq, payload, t)
            for m in st.messages():
                self.key.observe(m)
                mid = int.from_bytes(m[6:8], "big")
                if mid in IMPACT_MSGS and s2c:
                    if not self.handle_impact(t, m):
                        self.pending_impacts.append((t, m))
                    elif self.pending():
                        self.replay_pending()
                elif mid == MSG_USE_SKILL and not s2c:
                    for T in self.key.tables():
                        try:
                            hero, guid, sk = parse_use_skill(decrypt(m, T))
                        except (struct.error, IndexError):
                            continue
                        if sk and all(32 < ord(c) < 127 for c in sk):
                            self.my_skills[sk] = t
                            if sk.lower().endswith(COOLDOWN_SUFFIX):
                                # the skill a key turns into while its skill recharges (Melascula
                                # lance's Q -> skill_q_cooltime): a press that does nothing
                                if hero not in self.my_heroes:
                                    self.my_heroes.add(hero)
                                    self.identify_me(t)
                                break
                            if hero not in self.my_heroes:
                                self.my_heroes.add(hero)
                                self.identify_me(t)
                            prefix = split_skill(sk)[0]
                            if prefix and self.me:
                                self.prefix_actor[prefix] = self.me_actor or min(self.me)
                            break
                elif mid == MSG_SPAWN and s2c:
                    for T in self.key.tables():
                        try:
                            res = parse_spawn(decrypt(m, T))
                        except (struct.error, IndexError):
                            continue
                        if res:
                            actor, tid, table_id, hp, owner = res
                            name = MONSTER_ACTORS.get(table_id) or MONSTER_NAMES.get(tid.lower())
                            if name is None and table_id in CRYSTALS:
                                name = tr(CRYSTALS[table_id])
                            self.spawns[actor] = (name, hp)
                            if owner is not None:
                                self.spawn_owner[actor] = owner
                            if "boss" in tid.lower():
                                self.boss_ids.add(actor)
                            if AKUMU in tid.lower():
                                self.akumu, self.ult, self.stun = actor, None, None
                            break
                elif mid == MSG_ROSTER and s2c:
                    for T in self.key.tables():
                        try:
                            found = parse_roster(decrypt(m, T))
                        except (struct.error, IndexError):
                            continue
                        if found:
                            self.set_roster(t, found)
                            break
                elif mid == MSG_PROPERTY and s2c and self.key.confirmed is not None:
                    try:
                        actor, typ, value, raw = parse_property(decrypt(m, self.key.confirmed))
                    except (struct.error, IndexError):
                        continue
                    e = self.enemies.get(actor)
                    if typ == PROP_HP and e is not None:
                        self.set_enemy_hp(e, value, t)
                elif mid == MSG_BUFFS and s2c and self.key.confirmed is None:
                    self.pending_buffs.append((t, m))    # e.g. a boss's effects as the door opens
                elif mid == MSG_BUFFS and s2c:
                    self.handle_buffs(t, m)
                elif mid == MSG_RUN_LEVEL and s2c and self.key.confirmed is not None:
                    try:
                        level = struct.unpack_from(">I", decrypt(m, self.key.confirmed))[0]
                    except struct.error:
                        continue
                    if level == 1:
                        self.ult = self.stun = None
                    if level == 1 and any(e["boss"] for e in self.enemies.values()):
                        self.reset(keep_after=t)        # a new guild boss run: a fight of its own
                elif mid == MSG_BUFF_END and s2c and self.key.confirmed is not None:
                    try:
                        _target, inst = struct.unpack_from(">qq", decrypt(m, self.key.confirmed))
                    except struct.error:
                        continue
                    b = self.buffs.get(inst)
                    if b is not None:
                        now = self.server_time(t)
                        b["end"] = now if b["end"] is None else min(b["end"], now)
                elif mid == MSG_ABILITY and s2c:
                    self.ability_msgs.append((t, m))
                    self.identify_me(t, newest=self.me_actor is not None)

    def identify_me(self, t, newest=False):
        """P2C_ReportAbility (stat sheets) is only sent for your own character:
        (actor id, hero id). The actor whose hero ids match the heroes in your own
        cast requests is you, also in a group where teammates play the same heroes.
        The newest sheet counts: a sheet for another actor id means you are in a new
        room (every room gives everyone new actor ids). newest: only the sheet that just
        came (you are known: the older ones were checked already)."""
        if not self.my_heroes:
            return
        for mt, m in list(reversed(self.ability_msgs))[:1 if newest else None]:
            for T in self.key.tables():
                b = decrypt(m, T)
                if len(b) < 16:
                    continue
                actor, hero = struct.unpack_from(">qq", b)
                if hero not in self.my_heroes:
                    continue
                if self.roster and actor not in self.roster and mt < self.roster_t:
                    return                              # a sheet from the room before this one
                if actor == self.me_actor:
                    return
                if self.me_actor is not None:
                    self.new_room(t, f"you are now actor {actor}")
                self.me_actor = actor
                wrong = self.me - {actor}
                self.me = {actor}
                self.log(t, f"you are actor {actor}" + (f" (not {sorted(wrong)})" if wrong else ""))
                return

    def new_room(self, t, why):
        """A new room (dungeon, raid, field) gives every player a new actor id: who is
        who is learned again, so the old ids don't add rows or push the numbers up
        (Player 6, Player 7 in a party of 5) and you are Me again. A fight you dealt
        damage in under your old id is saved and cleared; otherwise the fight is
        already the new room's (noticed after its first hits) and it is kept, with
        the players in it."""
        self.log(t, f"new room: {why}")
        if any(self.actors[a].done > 0 for a in self.me if a in self.actors):
            self.reset(keep_after=self.last_active)
        live = {a for a, x in self.actors.items() if x.done > 0}
        self.me, self.me_actor = set(), None
        self.players &= live
        self.player_order = [p for p in self.player_order if p in live]
        self.names = {a: n for a, n in self.names.items() if a in live}
        self.current_hero = {a: h for a, h in self.current_hero.items() if a in live}
        self.prefix_actor = {k: a for k, a in self.prefix_actor.items() if a in live}
        self.main_actors &= live
        self.roster = {}

    def pending(self):
        return bool(self.pending_impacts or self.pending_buffs)

    def replay_pending(self):
        """Hits and effects that came before the key was known, in the order they came."""
        old = [(t, 0, m) for t, m in self.pending_impacts] + [(t, 1, m) for t, m in self.pending_buffs]
        self.pending_impacts, self.pending_buffs = collections.deque(maxlen=5000), collections.deque(maxlen=20000)
        for t, kind, m in sorted(old, key=lambda x: (x[0], x[1])):
            if kind == 0:
                self.handle_impact(t, m)
            else:
                self.handle_buffs(t, m)

    def handle_buffs(self, t, m):
        try:
            caster, target, items = parse_buffs(decrypt(m, self.key.confirmed))
        except (BadImpact, struct.error, IndexError):
            return
        self.add_buffs(t, caster, target, items)

    def handle_impact(self, t, m):
        mid = int.from_bytes(m[6:8], "big")
        body_len = int.from_bytes(m[17:19], "big")
        reasons = []
        for T in self.key.tables():
            try:
                if mid == MSG_IMPACT:
                    res = [parse_impact_strict(decrypt(m, T), body_len, check_flags=T != self.key.confirmed)]
                else:
                    if T != self.key.confirmed:     # only 10040 confirms a key
                        raise BadImpact("key not confirmed yet")
                    caster, hits = parse_object_impact(mid, decrypt(m, T), body_len)
                    by_skill = {}
                    for sk, h in hits:
                        by_skill.setdefault(sk, []).append(h)
                    res = [(caster, sk, hs) for sk, hs in by_skill.items()]
            except (BadImpact, struct.error, IndexError) as e:
                reasons.append(str(e))
                continue
            if mid == MSG_IMPACT:
                self.key.confirm(T)
            self.impacts += 1
            self.msg_hp = {}
            for caster, skill, hits in res:
                self.record(t, caster, skill, hits)
            for target, hp in self.msg_hp.items():
                e = self.enemies.get(target)
                if e is not None:
                    self.set_enemy_hp(e, hp, t, hit=True)
            return True
        if self.key.confirmed is not None:     # key is known, so this is a real drop
            self.rejected += 1
        return False

    def record(self, t, caster, skill, hits):
        caster = self.resolve_owner(t, caster, skill)
        name = hero_name(skill)
        if name:
            if caster not in self.players:
                self.player_order.append(caster)
            self.players.add(caster)
            known = self.names.get(caster, '').split('/')
            if skill_role(skill_key(skill))[1] == "combo" and name not in known:
                # a combo between two players reaches both with both halves: the
                # teammate's half names their hero, not one of this player's
                name = None
            elif not any(not h["no_damage"] and h["damage"] > 0 for h in hits):
                name = None                           # a hit that did nothing: a teammate's skill can touch you
        if name:
            if name not in known:                     # tag swaps keep the same actor id
                self.names[caster] = "/".join([x for x in known if x] + [name])
            self.current_hero[caster] = name
        # numeric skill ids (summons, procs) go to whichever hero the actor was last
        hero = name or self.current_hero.get(caster) or "Other"
        # until a stat sheet identifies you: guess from the skills you cast (can also
        # match teammates playing the same hero, so identify_me replaces it)
        if self.me_actor is None and skill in self.my_skills and abs(t - self.my_skills[skill]) < 10:
            self.me.add(caster)
        if skill == ULT_HIT:
            self.ult_landed(t)
        dealt = [h for h in hits if not h["no_damage"] and h["damage"] > 0]
        if not dealt:
            return
        damage = any(not h["heal"] for h in dealt)      # heals never start a new fight
        # the party is in it (dealing or taking damage): what keeps a fight from being idle
        party = bool(name) or caster in self.players or caster in self.me or \
            any(h["target"] in self.players or h["target"] in self.me for h in dealt)
        if damage and party and self.frozen is not None and t - self.frozen > BOSS_GRACE and \
                (name or caster in self.players or caster in self.me):
            self.reset(keep_after=self.frozen)          # boss mode: a player's next hit starts the next fight
        elif damage and party and self.auto_reset and self.last_active is not None and \
                t - self.last_active > self.auto_reset:
            self.reset(keep_after=self.last_active)     # idle too long: saved to the history, cleared
        if damage:                                      # the fight's time: damage only, heals don't stretch it
            self.t0 = t if self.t0 is None else min(self.t0, t)  # replayed hits can be older
            self.t1 = max(t, self.t1 or t)
        if damage and party:
            self.last_active, self.last_damage_wall = t, time.time()
        a = self.actors[caster]
        party_caster = caster in self.players or caster in self.me
        for h in dealt:
            if h["heal"]:
                continue
            a.done += h["damage"]
            a.heroes[hero].done += h["damage"]
            if party_caster and h["target"] not in self.players and h["target"] not in self.me:
                self.track_enemy(t, h)

    def new_enemy(self, tg, t, hp_after, damage):
        name, spawn_hp = self.spawns.get(tg, (None, 0))
        return dict(aid=tg, no=len(self.enemies) + 1, name=name, first=t, last=t, hp=hp_after, hits=0, damage=0,
                    dead_at=None, boss=tg in self.boss_ids, full=spawn_hp, peak=hp_after, est=hp_after + damage,
                    shielded=False, reported=bool(spawn_hp))

    def track_enemy(self, t, h):
        """A player hit an enemy. Its HP comes from P2C_ReportProperty, or the hit responses
        (within one message the hits are not in order, so the lowest one counts, see
        handle_impact). Its full HP is the one it spawned with ("full"); not seen, HP left +
        damage of the first hit ("est"), until a hit doesn't lower the HP: a shield took it."""
        tg = h["target"]
        e = self.enemies.get(tg)
        if e is None:
            e = self.enemies[tg] = self.new_enemy(tg, t, h["hp_after"], h["damage"])
        e["last"] = max(e["last"], t)
        e["hits"] += 1
        e["damage"] += h["damage"]
        self.msg_hp[tg] = min(self.msg_hp.get(tg, h["hp_after"]), h["hp_after"])

    def set_enemy_hp(self, e, hp, t, hit=False):
        hp = max(0, hp)
        if e["hp"] <= max(1, 0.005 * max(e["full"], e["peak"])) and hp > max(1000, 10 * e["hp"]) and e["hits"] > 1:
            # the guild boss, "killed" at 1 HP, is back with a full, higher HP: its next life. Kept
            # with its spawn too, for a fight that starts in the middle of it
            e["full"] = e["peak"] = e["est"] = hp
            self.spawns[e["aid"]] = e["name"], hp
        if hp != e["hp"] or not hit:
            e["reported"] = True
        elif hp > 0 and e["hits"] > 1:
            e["shielded"] = True
        e["hp"], e["peak"] = hp, max(e["peak"], hp)
        if hp <= 0:
            e["dead_at"] = e["dead_at"] or t
            if e["boss"] and self.boss_mode and self.frozen is None and \
                    all(x["dead_at"] is not None for x in self.enemies.values() if x["boss"]):
                self.frozen = e["dead_at"]       # boss mode: the fight ends with the last boss
        else:                                    # alive (again): a later kill is a new one
            e["dead_at"] = None
            if e["boss"] and self.frozen is not None:
                self.frozen = None               # it came back (a next phase): the fight goes on

    def enemy_bars(self, limit):
        """The enemies being fought, at most limit: bosses, then the last ones hit, in the order
        they were first hit. Dicts with name, hp, full, reported (False: the server doesn't
        send its HP), dead (a boss's bar stays; others go 3 s after they die)."""
        with self.lock:
            now = self.last_t + (time.time() - self.last_packet)
            items = [e for e in self.enemies.values() if e["boss"] or
                     now - (e["dead_at"] or e["last"]) < (3 if e["dead_at"] else 30)]
            items.sort(key=lambda e: (not e["boss"], -e["last"]))
            return [dict(name=self.who(e["aid"]), hp=e["hp"], dead=e["dead_at"] is not None,
                         full=max(1, e["full"], e["peak"], 0 if e["full"] or e["shielded"] else e["est"]),
                         reported=e["reported"] or e["hits"] < 3)
                    for e in sorted(items[:limit], key=lambda e: e["first"])]

    def set_roster(self, t, found):
        """The dungeon's players (10140). They are players for sure: one that was taken
        for another player's skill object before the list came is split off again
        (from then on; what it dealt until then stays with the other player). Each list
        holds the whole party, you too: one sharing no actor id with the players known
        so far is a new room."""
        known = set(self.roster) or self.players | self.me
        if known and not known & found.keys():
            self.new_room(t, f"a player list of {len(found)} new actor ids")
        for aid, name in found.items():
            if self.roster.get(aid) != name:
                self.log(t, f"player {aid} is {name}")
            if aid in self.owner:
                self.log(t, f"actor {aid} is a player, not a skill object of {self.owner.pop(aid)}")
            self.main_actors.add(aid)
        self.roster.update(found)
        self.roster_t = t
        if self.me_actor is None:
            self.identify_me(t)                         # a stat sheet that came before the list

    def resolve_owner(self, t, caster, skill):
        """Some skill parts (e.g. the ultimate's '..._skill_q_bomb') and summons are dealt
        by a spawned object with its own actor id: credited to the player it belongs to,
        instead of showing a second row. Exact when the server says so (the dungeon's
        player list, a summon's spawn message); otherwise guessed: the actor that uses
        that hero + weapon's skills directly."""
        if caster in self.roster:
            return caster
        owner = self.spawn_owner.get(caster)
        if owner is not None:
            if self.owner.get(caster) != owner:
                self.owner[caster] = owner
                self.log(t, f"actor {caster} ({skill}) is a summon of {owner}")
            return owner
        prefix, slot, part = split_skill(skill)
        if not prefix or prefix[:1].isdigit():
            return self.owner.get(caster, caster)
        if slot == "skill_r":
            ULT_IS_R.add(prefix)
        if caster in self.owner:
            if part and slot not in BASE_PARTS:
                return self.owner[caster]
            # a guessed skill object that casts a skill of its own: a player after all
            # (several players on the same hero), counted on its own from now on
            self.log(t, f"actor {caster} ({skill}) is a player, not a skill object of {self.owner.pop(caster)}")
        if not part or slot in BASE_PARTS:
            self.main_actors.add(caster)
            self.prefix_actor[prefix] = caster
        elif caster not in self.main_actors:
            owner = self.prefix_actor.get(prefix)
            if owner is not None and owner != caster:
                self.owner[caster] = owner
                self.log(t, f"actor {caster} ({skill}) is a skill object of {owner}")
                return owner
        return caster

    # ---- output
    def label(self, aid):
        """'Me', the player's character name (show_names, when the dungeon's player list
        gave it) or 'Player 2', 'Player 3', ... (numbered in the order they first dealt
        damage, so a number stays with the player when the ranking changes; only the
        players in this fight count), or 'Mob ...'."""
        if aid in self.me:
            return tr("Me")
        if aid in self.players and Meter.show_names and self.roster.get(aid):
            return self.roster[aid]
        if aid in self.players:
            others = [p for p in self.player_order if p not in self.me and (p in self.actors or p == aid)]
            return tr("Player {n}", n=others.index(aid) + 2)
        return f"Mob {aid & 0xFFFFFF:06x}"

    def duration(self):
        end = self.frozen if self.frozen is not None else self.t1
        return max(1.0, (end - self.t0)) if self.t0 is not None else 0.0

    def party_rows(self):
        """Every player with damage, ranked: dicts with aid, name, me, damage, share (%), heroes."""
        rows = sorted(((a.done, aid) for aid, a in self.actors.items()
                       if a.done > 0 and (aid in self.players or aid in self.me)), key=lambda p: -p[0])
        total = sum(v for v, _ in rows) or 1
        return [dict(aid=aid, name=self.label(aid), me=aid in self.me, damage=v, share=round(100 * v / total, 2),
                     heroes=[dict(name=h, damage=x.done, share=round(100 * x.done / v, 2)) for h, x in
                             sorted(self.actors[aid].heroes.items(), key=lambda kv: -kv[1].done) if x.done > 0])
                for v, aid in rows]

    def snapshot(self):
        """(fight id or None, duration, party rows) of the fight going on."""
        with self.lock:
            return self.t0, self.duration(), self.party_rows()

    # ---- effects (buffs and debuffs)
    def server_time(self, t):
        return t - (self.buff_offset or 0)

    def add_buffs(self, t, caster, target, items):
        """Effects put on target (10049, a full list each time): one entry per instance, its
        end moved when the server refreshes it, with its stacks and stack_log: when they
        changed (server time, s) and to how many. end None: until removed."""
        for inst, tid, start, end, stacks, skill in items:
            if start <= 0:
                continue
            start, end = start / 1000, end / 1000 if end > start else None
            stacks = max(1, stacks)
            if end is not None:                      # never less than the network delay
                off = t - start
                self.buff_offset = off if self.buff_offset is None else min(self.buff_offset, off)
            b = self.buffs.get(inst)
            if b is None:
                if caster == target:
                    self.boss_marker(t, target, tid, skill, start, end)
                self.buffs[inst] = dict(caster=self.owner.get(caster, caster), target=target, tid=tid, skill=skill,
                                        start=start, since=start, end=end, seen=t, stacks=stacks, applied=[start],
                                        stack_log=[(start, stacks)])
                continue
            b["seen"], now = t, self.server_time(t)
            if end != b["end"]:
                if end is not None and b["end"] is not None and end > b["end"]:     # re-applied
                    b["since"] = now
                    b["applied"].append(now)
                b["end"] = end
            if stacks != b["stacks"]:
                b["stacks"] = stacks
                b["stack_log"].append((now, stacks))
        if self.t0 is None and len(self.buffs) > 4000:       # hours out of combat: drop what is over
            now = self.server_time(t)
            self.buffs = {k: b for k, b in self.buffs.items() if b["end"] is None or b["end"] > now}

    # ---- the guild boss's ultimate and stun
    def boss_marker(self, t, boss, tid, skill, start, end):
        """An effect a boss just put on itself: the ultimate's start or end, or the stun."""
        now = self.server_time(t)
        if tid == STUN:                                     # its source skill is ULT_START too
            if boss == self.akumu and self.ult is not None and end is not None:
                self.ult, self.stun = None, (start, end)
        elif skill == ULT_START:
            if now - start < ULT_CHARGE:                    # not one from long before the meter started
                self.akumu, self.ult, self.stun = boss, start, None
                self.boss_ids.add(boss)
                if boss in self.enemies:
                    self.enemies[boss]["boss"] = True
        elif skill == ULT_HIT:
            self.ult_landed(t)

    def ult_landed(self, t):
        now = self.server_time(t)
        self.ult = None
        if self.stun and now - self.stun[0] < 3:
            self.stun = None                                # it landed: the crystals went away by themselves

    def boss_timer(self):
        """The guild boss's timer: (state, s left, s in all), None when it is not in the fight.
        States: "ult" (charging), "held" (due, but Gowther's Shutdown holds it), "stun", "idle"."""
        with self.lock:
            if self.akumu not in self.enemies and self.ult is None and self.stun is None:
                return None
            now = self.server_time(self.last_t + (time.time() - self.last_packet))
            if self.stun and now < self.stun[1]:
                return "stun", self.stun[1] - now, self.stun[1] - self.stun[0]
            if self.ult is not None:
                left = self.ult + ULT_CHARGE - now
                if left > -1:
                    return "ult", max(0.0, left), ULT_CHARGE
                held = max((b["end"] for b in self.buffs.values() if b["tid"] == SHUTDOWN and b["end"] is not None and
                            b["target"] == self.akumu), default=0)
                if now < held:
                    return "held", held - now, ULT_CHARGE
                if left > -5:
                    return "ult", 0.0, ULT_CHARGE
            self.ult = self.stun = None                     # over, or it was never seen to land
            return "idle", 0.0, 1.0

    def kind(self, aid):
        """"me", "party", "enemy" (one the party fought) or None."""
        return "me" if aid in self.me else "party" if aid in self.players else \
            "enemy" if aid in self.enemies else None

    def who(self, aid):
        kind = self.kind(aid)
        if kind in ("me", "party"):
            return self.label(aid)
        e = self.enemies.get(aid)
        name = e["name"] if e else self.spawns.get(aid, (None,))[0]
        return name or (tr("Enemy {n}", n=e["no"]) if e else tr("Enemy"))

    def caster_name(self, b):
        """"Player · Hero" (the hero whose skill it was) or the enemy that put the effect on."""
        caster = self.owner.get(b["caster"], b["caster"])
        hero = hero_name(b["skill"]) if b["skill"] else None
        return self.who(caster) + (f" · {hero}" if hero and self.kind(caster) in ("me", "party") else "")

    def effects(self, chosen=()):
        """What is on whom right now: [dict(target, name, kind, rows)], you first, then the
        party, then enemies. One row per effect (of several instances, the one with the most
        stacks): name, icon, stacks, peak, left (s, None: until removed), total, by. The
        game's internal effects (no in-game name) are left out, and so are permanent
        ones that don't stack (passives, auras) unless their key is in chosen."""
        with self.lock:
            now = self.server_time(self.last_t + (time.time() - self.last_packet))
            best = {}
            for b in self.buffs.values():
                kind = self.kind(b["target"])
                if kind is None or b["tid"] not in EFFECTS.get("en", {}) or b["start"] > now + 1:
                    continue
                key = effect_key(b["tid"])
                if b["end"] is None and b["stacks"] < 2 and key not in chosen or b["end"] is not None and b["end"] <= now:
                    continue
                if kind == "enemy" and self.enemies[b["target"]]["dead_at"] is not None:
                    continue
                k = b["target"], key
                rank = b["stacks"], b["end"] or 1e18
                if k not in best or rank > best[k][0]:
                    best[k] = rank, b
            groups = {}
            for (tg, key), (_, b) in best.items():
                g = groups.setdefault(tg, dict(target=tg, name=self.who(tg), kind=self.kind(tg), rows=[]))
                g["rows"].append(dict(key=key, name=effect_name(b["tid"], lang()), icon=EFFECT_ICONS.get(b["tid"]),
                                      stacks=b["stacks"], peak=max(n for _, n in b["stack_log"]),
                                      left=None if b["end"] is None else b["end"] - now,
                                      total=None if b["end"] is None else b["end"] - b["since"],
                                      by=self.caster_name(b)))
            for g in groups.values():                # stacking ones first; a fixed order, so tiles don't jump
                g["rows"].sort(key=lambda r: (r["peak"] < 2, r["key"]))
            order = {"me": 0, "party": 1, "enemy": 2}
            return sorted(groups.values(), key=lambda g: (order[g["kind"]], g["name"]))

    # ---- history
    def fight_name(self):
        bosses = [e for e in self.enemies.values() if e["boss"]]
        if bosses:
            return " + ".join(dict.fromkeys(e["name"] or tr("Enemy {n}", n=e["no"]) for e in bosses))
        named = sorted((e for e in self.enemies.values() if e["name"]), key=lambda e: -e["damage"])
        return named[0]["name"] if named else tr("Fight")

    def fight_effects(self):
        """Every named effect of the fight, one entry per effect and target, times in s from
        the fight's start: who put it on, how often, its highest stacks, and each time it was
        on with its stack changes ([s, stacks])."""
        off = self.buff_offset or 0
        t0, t1 = self.t0 - off, (self.frozen if self.frozen is not None else self.t1) - off
        out = {}
        for b in sorted(self.buffs.values(), key=lambda b: b["start"]):
            kind = self.kind(b["target"])
            end = min(t1, b["end"]) if b["end"] is not None else t1
            if kind is None or b["tid"] not in EFFECTS.get("en", {}) or end <= t0 or b["start"] >= t1:
                continue
            start = max(t0, b["start"])
            log = [(x, n) for x, n in b["stack_log"] if x < end]
            before = [n for x, n in log if x <= start]
            log = [(start, before[-1] if before else log[0][1] if log else b["stacks"])] + \
                  [(x, n) for x, n in log if x > start]
            applied = len([x for x in b["applied"] if t0 <= x < t1]) or 1       # already on: counts as one
            e = out.setdefault((b["target"], effect_key(b["tid"])), dict(
                name=effect_name(b["tid"], lang()), id=b["tid"], icon=EFFECT_ICONS.get(b["tid"]),
                target=self.who(b["target"]), target_type=kind, by=[], applied=0, max_stacks=0, times=[]))
            by = self.caster_name(b)
            if by not in e["by"]:
                e["by"].append(by)
            e["applied"] += applied
            e["max_stacks"] = max(e["max_stacks"], max(n for _, n in log))
            e["times"].append(dict(start=round(start - t0, 2), end=round(end - t0, 2), permanent=b["end"] is None,
                                   stacks=[[round(x - t0, 2), n] for x, n in log]))
        order = {"me": 0, "party": 1, "enemy": 2}
        return sorted(out.values(), key=lambda e: (order[e["target_type"]], e["target"], e["max_stacks"] < 2, e["name"]))

    def export(self):
        """The fight as saved in the history."""
        rows = self.party_rows()
        return dict(format=FORMAT, version=1, name=self.fight_name(),
                    started=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.t0)),
                    duration=round(self.duration(), 2), boss=any(e["boss"] for e in self.enemies.values()),
                    boss_killed=self.frozen is not None, damage=sum(r["damage"] for r in rows),
                    players=[{k: v for k, v in r.items() if k != "aid"} for r in rows],
                    enemies=[dict(name=self.who(a), boss=e["boss"], damage=e["damage"],
                                  defeated=e["dead_at"] is not None) for a, e in self.enemies.items()],
                    effects=self.fight_effects())

    def save_fight(self):
        """Write the fight to the history folder, when the party dealt damage in it."""
        if not self.history_dir or self.t0 is None or not self.party_rows():
            return None
        try:
            os.makedirs(self.history_dir, exist_ok=True)
            d = self.export()
            name = re.sub(r"[^\w\- ]+", "", d["name"]).strip()[:40] or "Fight"
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(self.t0))
            path = os.path.join(self.history_dir, f"{stamp}_{name}.json")
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
            os.replace(path + ".tmp", path)
            for x in history_files(self.history_dir)[HISTORY_MAX:]:      # only our own files
                os.remove(os.path.join(self.history_dir, x))
            self.saved += 1
            return path
        except (OSError, TypeError, ValueError) as e:
            self.log(time.time(), f"could not save the fight: {e}")
            return None

    def close(self):
        """The app closes: the fight going on is saved too."""
        with self.lock:
            self.reset()

    def status(self):
        with self.lock:
            s = self.key.status()
            if not self.packets:
                return s + " · waiting for game traffic (ports %d-%d)" % self.ports
            if not self.s2c_packets and time.time() - self.first_packet > 10:
                return s + " · only outgoing traffic seen: pick the adapter in the settings"
            return s + (" · no traffic" if time.time() - self.last_packet > 10 else " · live")


def history_files(folder):
    """The fight files in the history folder, newest first."""
    try:
        return sorted((x for x in os.listdir(folder) if re.match(r"\d{8}-\d{6}_.*\.json$", x)), reverse=True)
    except OSError:
        return []


def load_fight(path):
    """A saved fight; ValueError if the file is not one."""
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, dict) or d.get("format") != FORMAT:
        raise ValueError("not a Rekkfy fight")
    return d
