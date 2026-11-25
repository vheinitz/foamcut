"""Host side tooling for the GT2560 XYUV hot wire foam cutter."""

__version__ = "0.1.0"

# Foam cutter axis letters, in the order grbl reports them.
#   X, Y = X/Y tower (horizontal, vertical)
#   U, V = U/V tower (horizontal, vertical)
# Named after their axes, not "left" and "right": that depends on where you
# stand, and it cost a round trip on 2026-11-25. At the machine the X/Y tower
# is the rear one and the U/V tower the front one.
AXES = ("X", "Y", "U", "V")
