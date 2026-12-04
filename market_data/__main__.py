"""Refresh the local market cache on demand."""

import argparse

from market_data import STOCKS, refresh_cache


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbols", nargs="*", help="NSE symbols, defaults to the configured universe")
    args = parser.parse_args()
    symbols = [symbol.upper() for symbol in args.symbols] or STOCKS
    unknown = sorted(set(symbols) - set(STOCKS))
    if unknown:
        parser.error("Unsupported symbols: " + ", ".join(unknown))
    failures = refresh_cache(symbols)
    for symbol in symbols:
        print(f"{symbol}: {failures.get(symbol, 'cache updated')}")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
