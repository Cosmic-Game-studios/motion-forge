"""Aero hand skeleton. Bind axes are world aligned, Y up, thumb towards +Z.

Each chain lists the base, two distal joint centres and the fingertip in
millimetres for the left hand. Right-hand positions reflect across the YZ plane.
"""

_CHAINS = {
    "Thumb":  ((190, 866, 24), (175, 846, 47), (165, 822, 61), (159, 799, 68)),
    "Index":  ((202, 814, 34), (201, 778, 38), (198, 754, 41), (194, 734, 43)),
    "Middle": ((205, 810, 12), (203, 770, 13), (199, 744, 14), (194, 722, 15)),
    "Ring":   ((204, 813,-10), (201, 776,-12), (196, 751,-14), (190, 732,-16)),
    "Little": ((201, 820,-30), (197, 790,-35), (191, 771,-39), (185, 754,-43)),
}


def _hands():
    joints, tips = [], {}
    for side, sign in (("Left", 1), ("Right", -1)):
        for digit, points in _CHAINS.items():
            parent = side+"Hand"
            for segment, (x, y, z) in enumerate(points, 1):
                position = (sign*x/1000, y/1000, z/1000)
                if segment == 4:
                    tips[parent] = position
                else:
                    name = side+digit+str(segment)
                    joints.append((name, parent, position))
                    parent = name
    return joints, tips


HAND_JOINTS, TIPS = _hands()
