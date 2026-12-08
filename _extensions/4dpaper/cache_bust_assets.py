#!/usr/bin/env python3
"""Quarto post-render hook: add version keys to local image URLs."""
from _hook import run

run("fourdpapers.figures.cache_bust")
