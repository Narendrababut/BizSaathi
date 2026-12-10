"""Week-1 milestone: send Meta's approved `hello_world` template from a released build.

Usage: python -m app.scripts.send_test --to 91XXXXXXXXXX [--template hello_world] [--lang en_US]
"""

import argparse
import json

from app.whatsapp.client import WhatsAppClient


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--to", required=True, help="Recipient number with country code, digits only")
    p.add_argument("--template", default="hello_world")
    p.add_argument("--lang", default="en_US")
    a = p.parse_args()
    print(json.dumps(WhatsAppClient().send_template(a.to, a.template, a.lang), indent=2))


if __name__ == "__main__":
    main()
