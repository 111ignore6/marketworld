"""Explicit hold comparator: 180 sequential actual rounds, no orders.

No quote, signal, history, host, key, or strategy inputs. The normalized
participant adapter must supply the actual verified observation revision.
Empty intent is submitted using the same SDK and verified receipt lifecycle.
"""


class HoldControl:
    def __init__(self):
        self._last = 0
        self._revision = None

    def choose(self, view):
        if type(view) is not dict or set(view) != {"round", "observed_revision"}:
            raise ValueError("hold requires exact observation coordinates")
        n, revision = view["round"], view["observed_revision"]
        if (type(n) is not int or not 1 <= n <= 180 or n != self._last + 1
                or type(revision) is not int or revision < 0
                or (self._revision is not None and revision < self._revision)):
            raise ValueError("hold observation coordinate differs")
        self._last = n
        self._revision = revision
        return [], {"reason": "predeclared-hold"}
