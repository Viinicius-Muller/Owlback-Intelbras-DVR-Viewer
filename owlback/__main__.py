"""python -m owlback [folder]: start the server and print its address."""
import sys

from owlback import server

server.serve(sys.argv[1] if len(sys.argv) > 1 else None, lambda url: print(url, flush=True))
