"""Two-dimensional lines used by the geometry exercises."""

from math import isfinite


def coordinates(xs, ys):
    xs, ys = list(xs), list(ys)
    if len(xs) != len(ys):
        raise ValueError("x and y must have the same length")
    if not all(isfinite(value) for value in xs + ys):
        raise ValueError("coordinates must be finite numbers")
    return [{"x": x, "y": y} for x, y in zip(xs, ys)]


class Line2D:
    def __init__(self, xdata, ydata, *, color=None, label=None):
        self.points = coordinates(xdata, ydata)
        self.color = color
        self.label = label
