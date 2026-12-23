"""Wire format of the game's messages: decryption and parsing.

  [u16 len][u16 counter][u16 ?][u16 msg id][u32 flags][u32 time][u8 key][u16 body len]
  [body, encrypted][6-byte trailer, encrypted]   (len excludes the trailer)

The byte at offset o is XOR'd with T[(key + o) % 256], a fixed 256-byte table. T is
learned from the traffic itself (most common byte per slot = encrypted zero) and cached.
"""
import collections, os, struct

from paths import KEY_CACHE, KEY_SEED

MSG_IMPACT, MSG_USE_SKILL, MSG_ABILITY = 10040, 10032, 10100
MSG_SPAWN, MSG_PROPERTY = 10021, 10062        # an actor appears / an actor's value changes
MSG_ROSTER = 10140                            # the dungeon's players: actor id, account, character name
MSG_OBJ_IMPACT, MSG_OBJ_IMPACT_MULTI = 10130, 11054           # damage dealt by skill objects, bursts
MSG_BUFFS, MSG_BUFF_END = 10049, 10050                        # effects on an actor / one removed
MSG_RUN_LEVEL = 11293                         # guild boss: a level reached (level 1: a new run starts)
IMPACT_MSGS = (MSG_IMPACT, MSG_OBJ_IMPACT, MSG_OBJ_IMPACT_MULTI)
PROP_HP = 4                                   # MSG_PROPERTY type: a monster's HP
LEARN_MIN_MSGS = 300


class Reader:
    def __init__(self, b):
        self.b, self.i = b, 0

    def u(self, fmt):
        v = struct.unpack_from(">" + fmt, self.b, self.i)[0]
        self.i += struct.calcsize(fmt)
        return v

    def wstr(self):
        n = self.u("H")
        s = self.b[self.i:self.i + n].decode("utf-16le", "replace").rstrip("\x00")
        self.i += n
        return s


class KeyLearner:
    """Keeps the XOR table: cached one first, statistically learned one as fallback."""

    def __init__(self):
        self.cached = None
        for path in (KEY_CACHE, KEY_SEED):
            if os.path.exists(path):
                self.cached = open(path, "rb").read()
                break
        if self.cached is not None and len(self.cached) != 256:
            self.cached = None
        self.counts = [collections.Counter() for _ in range(256)]
        self.n_msgs = 0
        self.learned = None
        self.learned_at = 0
        self.confirmed = None                    # table that has decoded hits correctly

    def observe(self, m):
        if len(m) < 22 or self.n_msgs > 20000:
            return
        self.n_msgs += 1
        k = m[16]
        for o in range(19, len(m)):
            self.counts[(k + o) & 0xFF][m[o]] += 1
        if self.n_msgs >= LEARN_MIN_MSGS and self.n_msgs - self.learned_at >= 100:
            self.learned = bytes(c.most_common(1)[0][0] if c else 0 for c in self.counts)
            self.learned_at = self.n_msgs

    def tables(self):
        seen = []
        for t in (self.confirmed, self.learned, self.cached):
            if t is not None and t not in seen:
                seen.append(t)
        return seen

    def confirm(self, table):
        if table != self.confirmed:
            self.confirmed = table
            if table != self.cached:
                try:
                    with open(KEY_CACHE, "wb") as f:
                        f.write(table)
                except OSError:
                    pass
                self.cached = table

    def status(self):
        if self.confirmed is not None:
            return "key OK"
        if self.cached is not None and self.learned is None:
            return "trying cached key"
        return f"learning key {min(self.n_msgs, LEARN_MIN_MSGS)}/{LEARN_MIN_MSGS}"


def decrypt(m, T):
    k = m[16]
    return bytes(m[o] ^ T[(k + o) & 0xFF] for o in range(19, len(m)))


class BadImpact(ValueError):
    pass


def parse_impact_strict(body, body_len, check_flags=True):
    """P2C_ReportImpact with sanity checks, so a wrong key is detected.
    Raises BadImpact (or struct.error) with the reason when the message is rejected.
    check_flags is turned off once the key is confirmed, so unusual flag values
    (seen on some skills) do not drop real damage."""
    r = Reader(body)
    caster, _obj, guid = r.u("q"), r.u("q"), r.u("i")
    skill = r.wstr()
    if not skill or len(skill) > 128 or not all(32 < ord(c) < 127 for c in skill):
        raise BadImpact("bad skill name")
    r.u("i"), r.u("i"), r.u("h")
    count = r.u("H")
    if count > 200:
        raise BadImpact(f"{skill}: {count} targets")
    hits = []
    for _ in range(count):
        target, _extra = r.u("q"), r.u("q")
        dtype, damage, hp_after = r.u("H"), r.u("q"), r.u("q")
        r.u("q"), r.u("q"), r.u("i")
        flags = [r.u("B") for _ in range(8)]
        if check_flags and any(f > 1 for f in flags):
            raise BadImpact(f"{skill}: flags {flags}")
        flags = [1 if f else 0 for f in flags]
        no_dmg, no_dmg_local, crit, back, block, _unk, reflect, heal = flags
        r.u("h"), r.u("B"), r.u("h")
        multi = r.u("i")
        r.u("i"), r.u("B")
        if not 0 <= damage < 10 ** 12:
            raise BadImpact(f"{skill}: damage {damage}")
        hits.append(dict(target=target, damage=damage, hp_after=hp_after, crit=crit,
                         back=back, block=block, heal=heal, reflect=reflect,
                         no_damage=no_dmg or no_dmg_local, multi=max(1, multi), dtype=dtype,
                         flags=flags, guid=guid))
    if r.i != body_len:
        raise BadImpact(f"{skill}: parsed {r.i} of {body_len} bytes")
    return caster, skill, hits


def _object_hit(r, target):
    """Layout from the client's packet dump (m_SubAreaIndex ... m_ExtraCasterGUID)."""
    r.u("h")                                    # sub area index
    dtype, damage, hp_after = r.u("h"), r.u("q"), r.u("q")
    r.u("i")                                    # exhaust shield count
    no_dmg, no_dmg_local, crit, heal, block, block_shield = (r.u("B") for _ in range(6))
    skill = r.wstr()                            # attack behavior tid
    r.u("B"), r.u("q")                          # burst active, extra caster
    if not skill or len(skill) > 128 or not all(32 < ord(c) < 127 for c in skill):
        raise BadImpact("bad skill name")
    if not 0 <= damage < 10 ** 12:
        raise BadImpact(f"{skill}: damage {damage}")
    f = [1 if x else 0 for x in (no_dmg, no_dmg_local, crit, heal, block, block_shield)]
    return skill, dict(target=target, damage=damage, hp_after=hp_after, crit=f[2], back=0, block=f[4],
                       heal=f[3], reflect=0, no_damage=f[0] or f[1], multi=1, dtype=dtype, flags=f)


def parse_object_impact(mid, body, body_len):
    """10130 (one hit) / 11054 (several hits): damage dealt by a skill object.
    Every hit has its own skill name, e.g. 'tristan_sworddual_skill_q_dmg' and
    'fire_burstactivation_dmg' in the same message. Returns caster, [(skill, hit)]."""
    r = Reader(body)
    caster = r.u("q")
    if mid == MSG_OBJ_IMPACT:
        target, _obj, _index = r.u("q"), r.u("q"), r.u("i")
        hits = [_object_hit(r, target)]
    else:
        _obj, _index, count = r.u("q"), r.u("i"), r.u("H")
        if count > 200:
            raise BadImpact(f"{count} targets")
        hits = [_object_hit(r, r.u("q")) for _ in range(count)]
    if r.i != body_len:
        raise BadImpact(f"msg {mid}: parsed {r.i} of {body_len} bytes")
    return caster, hits


def parse_buffs(body):
    """P2C_ReportBuffInfoList (10049) -> (caster, target, [(instance, buff id, start, end,
    stacks, source skill)]). Times are the server's clock in ms; end 0 = until removed.
    Layout (reverse engineered): caster, target, u8, u8, u16 count, then per buff:
    instance id, -1, u32 buff id, start, end, u32 stacks, source skill, i64 value."""
    r = Reader(body)
    caster, target = r.u("q"), r.u("q")
    r.u("B"), r.u("B")
    n = r.u("H")
    if n > 256:
        raise BadImpact(f"{n} buffs")
    items = []
    for _ in range(n):
        inst, _x, tid, start, end, stacks = r.u("q"), r.u("q"), r.u("I"), r.u("q"), r.u("q"), r.u("I")
        skill = r.wstr()
        r.u("q")
        items.append((inst, tid, start, end, stacks, skill))
    return caster, target, items


def parse_use_skill(body):
    """C2P_RequestUseSkill -> (hero id, cast id, skill name). The cast id comes
    back as the skill guid of that cast's hits (10040)."""
    r = Reader(body)
    hero, guid = r.u("q"), r.u("i")
    return hero, guid, r.wstr()


def parse_spawn(body):
    """P2C spawn message (10021) -> (actor id, spawn id, ActorID, HP, owner), or None.
    Layout (reverse engineered): actor id, 25 fixed bytes, spawn id string (a summon has
    a number there), u32 ActorID (MonsterActorTable row), 12 bytes, u16 count + count x
    u32, then the HP (int64): the full HP when it spawns, without shields. A player's
    summon (pets, clones, Daisy's lasers, ...) has the player's actor id 103 bytes after
    the HP (-1 for the boss's own objects); owner is None for anything else."""
    r = Reader(body)
    actor = r.u("q")
    r.i = 33
    tid = r.wstr()
    if not tid or len(tid) > 128 or not all(32 < ord(c) < 127 for c in tid):
        return None
    table_id = r.u("I")
    r.i += 12
    count = r.u("H")
    if count > 256:
        return None
    r.i += 4 * count
    hp = r.u("q")
    owner = None
    if tid.isdigit() and r.i + 111 <= len(body):
        owner = struct.unpack_from(">q", body, r.i + 103)[0]
        owner = owner if owner > 0 else None
    return (actor, tid, table_id, hp, owner) if 0 < hp < 10 ** 13 else None


def parse_roster(body):
    """The dungeon's player list (10140, 'DungeonMatch', sent when the dungeon loads and
    when someone joins) -> {actor id: character name}. Each player's record holds
    u64 account, u32, u64 actor id, u64 account again, then the name (u16 length +
    UTF-16): the account on both sides of the actor id is what finds a record, the
    rest (gear, skills) is skipped."""
    out = {}
    for i in range(12, len(body) - 18):
        acct = body[i + 8:i + 16]
        if acct != body[i - 12:i - 4] or acct == bytes(8):
            continue
        n = struct.unpack_from(">H", body, i + 16)[0]
        if not (2 <= n <= 64 and n % 2 == 0) or i + 18 + n > len(body):
            continue
        try:
            name = body[i + 18:i + 18 + n].decode("utf-16le")
        except UnicodeDecodeError:
            continue
        if name.isprintable():
            out[struct.unpack_from(">q", body, i)[0]] = name
    return out


def parse_property(body):
    """P2C_ReportProperty (10062): actor id, i16, value (clamped at 0), raw value, type."""
    actor, _, value, raw, typ = struct.unpack_from(">qhqqh", body)
    return actor, typ, value, raw
