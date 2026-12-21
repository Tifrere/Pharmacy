"""Dictionnaire anglais complet : clé = texte français exact, valeur = traduction."""

from app.i18n.en_1 import EN_1
from app.i18n.en_2 import EN_2
from app.i18n.en_3 import EN_3

EN: dict[str, str] = {**EN_1, **EN_2, **EN_3}
