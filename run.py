"""Local, single-process entrypoint. See README before exposing to a network."""
import argparse
from harness.web import create_app

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8600)
    parser.add_argument("--data-dir")
    args = parser.parse_args()
    create_app(args.data_dir).run(host=args.host, port=args.port, debug=False, threaded=True)
