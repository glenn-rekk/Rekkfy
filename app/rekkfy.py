"""Rekkfy: a passive damage meter and effect tracker overlay for Seven Deadly Sins: Origin.

It reads the game server's traffic with Npcap and never touches the game process. Nothing
it sees leaves this PC.

  rekkfy.py                       the overlay
  rekkfy.py --iface "Ethernet"    capture on one adapter (name or IPv4, see --list-ifaces)
  rekkfy.py --ports 10000-10999   the game server's TCP ports
  rekkfy.py --pcap file.pcapng    replay a capture; with --nogui, print the result as text
"""
import argparse, os, queue, sys, threading, time, traceback

APP_NAME, APP_VERSION = "Rekkfy", "1.3.0"
NPCAP_URL = "https://npcap.com/#download"


def message(text, flags=0x10):
    import ctypes
    return ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, flags)


def report_crash(exc=None):
    """There is no console window: the traceback goes to user/crash.log, and a message says so."""
    from paths import USER
    path = os.path.join(USER, "crash.log")
    try:
        os.makedirs(USER, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} {APP_VERSION}\n")
            traceback.print_exception(*(exc or sys.exc_info()), file=f)
    except OSError:
        pass
    message(f"{APP_NAME} hit an error and has to close.\n\nDetails were saved to:\n{path}")


def replay(path, ports, meter, events):
    import npcap
    try:
        npcap.read_file(path, ports, lambda *seg: meter.feed(*seg, ports))
    except OSError as e:
        events.put(("error", f"{path}: {e}"))


def print_text(meter):
    _, dur, rows = meter.snapshot()
    print(f"--- {meter.status()} | {dur:.0f} s")
    for i, r in enumerate(rows, 1):
        print(f"{i}. {r['name']:<28} {r['damage']:>15,} {r['share']:5.1f}%")
        for h in r["heroes"]:
            print(f"     {h['name']:<25} {h['damage']:>15,} {h['share']:5.1f}%")
    for g in meter.effects():
        print(f"[{g['kind']}] {g['name']}")
        for e in g["rows"]:
            print(f"     {e['name']:<40} x{e['stacks']:<4} {'' if e['left'] is None else '%.1f s' % e['left']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--iface", help="capture adapter by name or IPv4 (default: the one in the settings)")
    ap.add_argument("--port", type=int, help="only this game server port")
    ap.add_argument("--ports", help="game server port range (default 10000-10999)")
    ap.add_argument("--pcap", help="replay a capture file")
    ap.add_argument("--nogui", action="store_true", help="print the result instead of showing the overlay")
    ap.add_argument("--list-ifaces", action="store_true")
    args = ap.parse_args()

    import netif, npcap
    if args.list_ifaces:
        for name, ip in netif.adapters():
            print(f"{ip:<16} {name}")
        return
    if not npcap.available():
        if message("Rekkfy reads the game's traffic through Npcap, which is not installed.\n\n"
                   "Install it with the default options, then start Rekkfy again.\n\n"
                   "Open the download page now?", 0x34) == 6:                 # Yes
            import webbrowser
            webbrowser.open(NPCAP_URL)
        return

    from capture import LiveCapture, port_range
    from meter import Meter
    from paths import HISTORY, USER
    os.makedirs(USER, exist_ok=True)
    events, ports = queue.Queue(), port_range(args)
    meter = Meter(history_dir=HISTORY)
    meter.ports = ports
    live = None
    if args.pcap:
        th = threading.Thread(target=replay, args=(args.pcap, ports, meter, events), daemon=True)
        th.start()
        if args.nogui:
            th.join()
            print_text(meter)
            meter.close()
            return

    class Errors:                                                     # LiveCapture's: text only
        put = staticmethod(lambda text: events.put(("error", text)))
    if not args.pcap:
        from ui import load_settings
        live = LiveCapture(meter, Errors, ports)
        live.start(args.iface or load_settings()["iface"])
    if args.nogui:
        try:
            while True:
                time.sleep(2)
                print_text(meter)
        except KeyboardInterrupt:
            meter.close()
        return
    from ui import Overlay
    Overlay(meter, events, live).run()


if __name__ == "__main__":
    sys.modules["rekkfy"] = sys.modules["__main__"]
    try:
        main()
    except Exception:
        report_crash()
        raise
