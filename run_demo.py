#!/usr/bin/env python3
"""Entry point: run the self-improving GTM loop demo.

    python3 run_demo.py                 # scripted, deterministic (for judging)
    python3 run_demo.py --interactive   # real human approve/reject prompt
"""
import argparse
import warnings

try:  # keep demo output clean (LibreSSL on macOS)
    from urllib3.exceptions import NotOpenSSLWarning
    warnings.filterwarnings("ignore", category=NotOpenSSLWarning)
except Exception:
    pass

from fence_gtm.demo import run


def main() -> None:
    parser = argparse.ArgumentParser(description="TopRail FenceGTM demo")
    parser.add_argument(
        "--interactive", action="store_true",
        help="prompt for the human decision (approve / reject + rationale)",
    )
    args = parser.parse_args()
    run(interactive=args.interactive)


if __name__ == "__main__":
    main()
