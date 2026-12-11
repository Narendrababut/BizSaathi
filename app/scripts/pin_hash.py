"""Make FOUNDER_PIN_HASH for the admin web login: python -m app.scripts.pin_hash (asks for the PIN, prints the hash)."""

import getpass

from app.web.security import pin_hash


def main() -> None:
    pin = getpass.getpass("Admin PIN (6+ digits): ")
    if len(pin) < 6 or pin != getpass.getpass("Again: "):
        raise SystemExit("PINs must match and be at least 6 characters.")
    print(pin_hash(pin))


if __name__ == "__main__":
    main()
