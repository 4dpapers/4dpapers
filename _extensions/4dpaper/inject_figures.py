#!/usr/bin/env python3
"""Quarto post-render hook: inline the figures into standalone HTML output."""
from _hook import run

run("fourdpapers.figures.inject")
