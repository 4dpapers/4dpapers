#!/usr/bin/env python3
"""Quarto post-render hook: sign rendered HTML when a signing key is configured."""
from _hook import run

run("fourdpapers.signing")
