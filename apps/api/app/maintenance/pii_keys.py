"""개인정보 보호용 초기 키를 표준 출력에만 쓴다."""

import argparse
import base64
import secrets


def _new_key() -> str:
    return base64.b64encode(secrets.token_bytes(32)).decode("ascii")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["new", "next"])
    args = parser.parse_args()
    kid = "k" + secrets.token_hex(8)
    if args.command == "next":
        print(f"{kid}:{_new_key()}")
        return
    print(f"PII_KEYS={kid}:{_new_key()}")
    print(f"PII_ACTIVE_KEY={kid}")
    print(f"PII_INDEX_KEY={_new_key()}")


if __name__ == "__main__":
    main()
