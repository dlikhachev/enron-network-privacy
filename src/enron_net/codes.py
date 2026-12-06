import hashlib
import hmac

ADDR = "addr:"
MAILBOX = "mbx:"
PERSON = "person:"
ORG = "org:"
CODE_HEX = 16


def make_code(key: bytes, prefix: str, value: str) -> str:
    digest = hmac.new(key, (prefix + value).encode("utf-8"), hashlib.sha256).hexdigest()
    return digest[:CODE_HEX]


def addr_code(key: bytes, address: str) -> str:
    return make_code(key, ADDR, address.strip().lower())


def mailbox_code(key: bytes, mailbox: str) -> str:
    return make_code(key, MAILBOX, mailbox.strip().lower())


def person_code(key: bytes, first_address: str) -> str:
    return make_code(key, PERSON, first_address.strip().lower())


def org_code(key: bytes, domain: str) -> str:
    return make_code(key, ORG, domain.strip().lower())
