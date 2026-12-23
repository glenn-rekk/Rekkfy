"""Live capture: which adapter and ports to listen on, and TCP reassembly."""
import threading, time

import netif, npcap

# the game servers use ports in this range; the side of the connection using one is the server
DEFAULT_PORTS = (10000, 10999)
# fallback when nothing arrives on those ports: the game client's own connections
GAME_EXES = ("SevenDeadlySins_Origin-Win64-Shipping.exe",)
WEB_PORTS = {80, 443}                                     # the client's web / API calls, not the game


class LiveCapture:
    """Npcap capture on the chosen adapter ("all" or a friendly name, as in
    netif.adapters()); start() again switches adapters. Remembers which adapter the
    game traffic is on (by the local address the server's packets go to).
    If no server traffic arrives for a while, it asks Windows which ports the game
    client is connected to and follows the server there (see watch())."""

    IDLE = 15           # seconds without server traffic before looking at the client's connections

    def __init__(self, meter, errq, ports):
        self.meter, self.errq, self.ports, self.base = meter, errq, ports, ports
        self.cap, self.sel, self.seen = None, "all", {}           # seen: adapter ip -> time
        self.last_s2c = time.time()
        self.start_lock = threading.Lock()
        threading.Thread(target=self.watch, daemon=True).start()

    def start(self, sel):
        with self.start_lock:
            self._start(sel)

    def _start(self, sel):
        if self.cap:
            self.cap.stop()
        devs = npcap.devices()                       # Npcap names devices by GUID: match by address
        ips = {ip for name, ip in netif.adapters() if sel in (name, ip)}
        chosen = [d for d, _, dips in devs if ips & set(dips)]
        if sel != "all" and not chosen:
            self.errq.put(f"adapter '{sel}' not found, capturing on all adapters")
        chosen = chosen or [d for d, _, dips in devs if dips]
        if not chosen:
            self.errq.put("Npcap lists no connected network adapter")
        self.sel, self.seen = sel, {}
        self.cap = npcap.Capture(chosen, self.ports, self.on_packet, self.errq.put)

    def on_packet(self, t, src, sport, dst, dport, seq, payload):
        if self.ports[0] <= sport <= self.ports[1]:
            self.seen[dst] = self.last_s2c = time.time()  # dst: this PC's address on that adapter
        self.meter.feed(t, src, sport, dst, dport, seq, payload, self.ports)

    def watch(self):
        """Fallback for a server port outside the range: while the game runs but sends
        nothing on self.ports, capture the ports its client is connected to instead,
        and go back to the configured range once the client uses a port in it again."""
        while True:
            time.sleep(5)
            if time.time() - self.last_s2c < self.IDLE:
                continue
            try:
                conns = netif.server_ports(GAME_EXES)
            except OSError:
                continue
            ports = sorted(p for p in conns if p not in WEB_PORTS)
            if not ports or any(self.ports[0] <= p <= self.ports[1] for p in ports):
                continue
            if any(self.base[0] <= p <= self.base[1] for p in ports):
                new = self.base
            else:
                new = (ports[0], ports[-1])
            self.meter.log(time.time(), "no server traffic on ports %d-%d; the game client is connected to %s:"
                           " capturing ports %d-%d" % (*self.ports, ", ".join(f"{conns[p]}:{p}" for p in ports), *new))
            self.ports = self.meter.ports = new
            self.last_s2c = time.time()                      # give the new filter time before checking again
            self.start(self.sel)

    def game_ip(self):
        """Adapter address the game server's packets arrived on in the last 10 s."""
        recent = [(t, ip) for ip, t in self.seen.items() if time.time() - t < 10]
        return max(recent)[1] if recent else None


def port_range(args):
    """(lo, hi) from --port N (one port) or --ports LO-HI (default DEFAULT_PORTS)."""
    if getattr(args, "port", None):
        return args.port, args.port
    spec = getattr(args, "ports", None)
    if spec:
        lo, _, hi = str(spec).partition("-")
        return int(lo), int(hi or lo)
    return DEFAULT_PORTS


class Stream:
    """In-order reassembly of one TCP direction, split into game messages."""

    GAP_WAIT = 1.0      # seconds to wait for a missing segment before skipping it

    def __init__(self):
        self.next_seq, self.pending, self.buf, self.synced = None, {}, bytearray(), False
        self.gap_since = None

    def feed(self, seq, payload, now):
        if self.next_seq is None:
            self.next_seq = seq
        d = (seq - self.next_seq) & 0xFFFFFFFF
        if d >= 0x80000000:                      # retransmit / overlap
            overlap = (self.next_seq - seq) & 0xFFFFFFFF
            if overlap >= len(payload):
                return
            payload, d = payload[overlap:], 0
        if d > 0:                                # out of order, hold it
            self.pending[seq] = payload
            if self.gap_since is None:
                self.gap_since = now
            if now - self.gap_since > self.GAP_WAIT or len(self.pending) > 64:
                # segment lost (capture drop): skip the gap and resync on a header
                self.next_seq = min(self.pending, key=lambda s: (s - self.next_seq) & 0xFFFFFFFF)
                self.buf.clear()
                self.synced = False
            else:
                return
        self.gap_since = None
        if d == 0:
            self.buf += payload
            self.next_seq = (self.next_seq + len(payload)) & 0xFFFFFFFF
        while self.next_seq in self.pending:
            p = self.pending.pop(self.next_seq)
            self.buf += p
            self.next_seq = (self.next_seq + len(p)) & 0xFFFFFFFF

    @staticmethod
    def header_ok(b, i):
        n = int.from_bytes(b[i:i + 2], "big")
        return 13 <= n < 0x8000 and int.from_bytes(b[i + 17:i + 19], "big") == n - 13

    def messages(self):
        b, out = self.buf, []
        i = 0
        while len(b) - i >= 19:
            if not self.synced:                  # started mid-stream: find a header
                if self.header_ok(b, i):
                    self.synced = True
                else:
                    i += 1
                    continue
            n = int.from_bytes(b[i:i + 2], "big") + 6
            if len(b) - i < n:
                break
            if not self.header_ok(b, i):
                self.synced = False
                i += 1
                continue
            out.append(bytes(b[i:i + n]))
            i += n
        del b[:i]
        return out
