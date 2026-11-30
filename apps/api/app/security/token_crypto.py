import base64
import hashlib

from cryptography.fernet import Fernet


def _fernet_from_hex_key(hex_key: str) -> Fernet:
    digest = hashlib.sha256(bytes.fromhex(hex_key)).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str, credential_encrypt_key_hex: str) -> str:
    return _fernet_from_hex_key(credential_encrypt_key_hex).encrypt(
        plaintext.encode("utf-8")
    ).decode("utf-8")


def decrypt_secret(ciphertext: str, credential_encrypt_key_hex: str) -> str:
    return (
        _fernet_from_hex_key(credential_encrypt_key_hex)
        .decrypt(ciphertext.encode("utf-8"))
        .decode("utf-8")
    )