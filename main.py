import signal
import sys
import threading

from app import bot, web


def main():
    cfg_bot = bot.manager.start()
    print("[main] kira studio starting, bot state=%s" % getattr(cfg_bot, "status", {}).get("state"), flush=True)

    def shutdown(_sig, _frame):
        print("[main] shutting down", flush=True)
        try:
            bot.manager._runner and bot.manager._runner.stop()
        except Exception:
            pass
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    web.serve()


if __name__ == "__main__":
    main()
