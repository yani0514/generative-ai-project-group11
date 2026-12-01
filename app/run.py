"""Search the fictional commune's public documents from the command line."""

import argparse

from labs.week06.starter.memory import MemoryStore


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--subject", required=True, help="Label for this public query")
    parser.add_argument("query")
    args = parser.parse_args()

    # A CLI subject label is unverified. Only the authenticated MCP tool reads resident facts.
    hits = MemoryStore(public_corpus=True).search(args.subject, args.query, k=5)
    print(f"memory.search (public synthetic corpus) hits={len(hits)}")
    for hit in hits:
        print(f"\n{hit}")


if __name__ == "__main__":
    main()
