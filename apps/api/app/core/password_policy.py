import re

MIN_LENGTH = 10
MAX_LENGTH = 128

_RULES = [
    (re.compile(r"[A-Z]"), "au moins une majuscule"),
    (re.compile(r"[a-z]"), "au moins une minuscule"),
    (re.compile(r"[0-9]"), "au moins un chiffre"),
    (re.compile(r"[^A-Za-z0-9]"), "au moins un caractère spécial"),
]


def validate_password(password: str) -> list[str]:
    """Retourne la liste des règles violées (vide = OK)."""
    errors: list[str] = []
    if len(password) < MIN_LENGTH:
        errors.append(f"longueur minimale {MIN_LENGTH}")
    if len(password) > MAX_LENGTH:
        errors.append(f"longueur maximale {MAX_LENGTH}")
    for pattern, label in _RULES:
        if not pattern.search(password):
            errors.append(label)
    return errors
