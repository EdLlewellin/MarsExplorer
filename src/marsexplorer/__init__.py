"""MarsExplorer desktop application."""
__version__ = "4.8.4.2"
_major, _minor, _letter, _patch = __version__.split('.')
VERSION = f"{_major}.{_minor}{chr(96 + int(_letter))}.{_patch}".removesuffix(".0")
