"""Normalize app identifiers and AX lookup strings only."""
def norm(value):
    return ''.join(c for c in value.casefold() if c.isalnum())
