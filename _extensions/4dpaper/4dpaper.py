#!/usr/bin/env python3
"""Quarto pre-render hook: generate the assets of every 4d-* figure."""
from _hook import run

run("fourdpapers.figures.build")
