"""The pyplot operations covered in the TEC manual, pages 66–68."""

from browser import self
import json
from math import isfinite
from .lines import coordinates, Line2D


class Axes:
    def __init__(self):
        self.series = []
        self.labels = {}
        self.limits = {}

    def add_line(self, line):
        if not isinstance(line, Line2D):
            raise TypeError("add_line expects a Line2D")
        self.series.append({"type": "line", "points": line.points,
                            "color": line.color, "label": line.label})
        return line


_axes = None


def figure():
    global _axes
    _axes = Axes()
    return _axes


def gca():
    return _axes if _axes is not None else figure()


def title(text):
    gca().labels["title"] = str(text)


def xlabel(text):
    gca().labels["x"] = str(text)


def ylabel(text):
    gca().labels["y"] = str(text)


def _limits(axis, low, high):
    if high is None:
        low, high = low
    if not isfinite(low) or not isfinite(high) or low == high:
        raise ValueError("axis limits must be distinct finite numbers")
    gca().limits[axis] = [low, high]
    return low, high


def xlim(left, right=None):
    return _limits("x", left, right)


def ylim(bottom, top=None):
    return _limits("y", bottom, top)


def bar(x, height, *, color=None, label=None):
    gca().series.append({"type": "bar", "points": coordinates(x, height),
                         "color": color, "label": label})


def plot(x, y, *, color=None, label=None):
    return [gca().add_line(Line2D(x, y, color=color, label=label))]


def show():
    global _axes
    axes = gca()
    self.workshopFigure(json.dumps({"labels": axes.labels, "limits": axes.limits,
                                    "series": axes.series}))
    _axes = None
