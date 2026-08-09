#!/usr/bin/env python3
"""Compatibility entry point for the modular Log Registry v2 implementation.

Workspace wrappers historically import ``log_registry.main``.  Keep that
contract while all behavior lives in the focused SQLite/watch modules.
"""

from registry_cli import main

__all__ = ["main"]

if __name__ == "__main__":
    main()
