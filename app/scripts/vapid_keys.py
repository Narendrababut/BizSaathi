"""Make the Web Push key pair for phone notifications: python -m app.scripts.vapid_keys

Put both lines in the host's env vars (VAPID_PRIVATE_KEY encrypted). Make them ONCE per app (staging and
production each their own): new keys mean every owner has to turn alerts on again.
"""

from cryptography.hazmat.primitives.asymmetric import ec

from app.web.webpush import b64u, public_key_b64


def main() -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    print(f"VAPID_PUBLIC_KEY={public_key_b64(key)}")
    print(f"VAPID_PRIVATE_KEY={b64u(key.private_numbers().private_value.to_bytes(32, 'big'))}")


if __name__ == "__main__":
    main()
