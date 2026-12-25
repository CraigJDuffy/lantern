"""Starts Lantern's helper inside the app for Google TV (see Helper.kt). It is the same one as on an LG TV, without what only that can do, such as seek pictures (see hands.py)."""
import os, sys


def main(port, home, cache, door):
    os.environ.update(HOME=home, LANTERN_TMP=cache, LANTERN_DOOR=door)
    sys.argv = ['server.py', str(port), '--tv']
    import server
    server.main()
