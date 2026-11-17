"""Parser for the KiCad MCP server's netlist text. Used by the dormant KiCad gate (V2 PCB)."""
import re


def parse_netlist(text):
    """'  NET: R1/1, R2/2' lines -> {net: [(ref, pin), ...]}"""
    nets, in_nets = {}, False
    for line in text.splitlines():
        if line.strip().startswith("Nets ("):
            in_nets = True
            continue
        if in_nets and ":" in line:
            name, conns = line.strip().split(":", 1)
            pins = [tuple(c.strip().split("/", 1)) for c in conns.split(",") if "/" in c]
            if pins:
                nets[name.strip()] = pins
    return nets
