"""This suite pins the order of what ChdkBackend._enumerate does with the
bodies it holds and the bodies on the bus: which bodies it closes and why,
which it opens, whose card it reads, which it drops after a failed read and
how, which ones the keep-alive's `only` set lets it open, the order in which
it takes every body's lock before publishing a layout, the layout it hands
_assign_indices, the rows it builds and logs, and the eviction marks it
leaves behind.

Every step _enumerate delegates (_close_body, _is_the_same_body,
_still_answering, _open_body, _read_side_file, _mark_failed, _evict,
_assign_indices, _row, _load_image_formats, _log_enumeration) is replaced by
a recorder, so the trace is the enumeration's own decisions and nothing else.

Version: 0.5.0
"""

from collections import namedtuple

import pytest

from .chdk_fakes import make_backend, make_pychdk

pytestmark = pytest.mark.unit

Info = namedtuple("Info", ["bus_num", "device_num", "tag"])


class _Lock:
    def __init__(self, events, key):
        self.events = events
        self.key = key

    def __enter__(self):
        self.events.append(("lock", self.key))
        return self

    def __exit__(self, *args):
        self.events.append(("unlock", self.key))


class _Body:
    def __init__(self, events, key, card_read=True, tag="old"):
        self.key = key
        self.card_read = card_read
        self.tag = tag
        self.lock = _Lock(events, key)


def _setup(monkeypatch, held, on_bus, *, same=(), answering=(), opens=(), reads_ok=(),
           evicted=(), keepalive_tried=()):
    """A backend holding `held` bodies, with `on_bus` keys on the bus.

    `same`, `answering`: keys whose held body passes _is_the_same_body and
    _still_answering. `opens`: keys _open_body opens (others give None).
    `reads_ok`: keys whose card read succeeds.
    """
    events = []
    fake = make_pychdk()
    backend = make_backend(monkeypatch, fake)
    fake.list_devices = lambda: events.append(("list_devices",)) or [
        Info(k[0], k[1], "info") for k in on_bus
    ]
    backend._bodies = dict(held)
    for key, body in held.items():
        body.lock = _Lock(events, key)
    backend._evicted = set(evicted)
    backend._keepalive_tried = set(keepalive_tried)

    def close_body(body, why):
        events.append(("close", body.key, why))
        backend._bodies.pop(body.key, None)

    def is_same(body, info):
        events.append(("same?", body.key))
        return body.key in same

    def answering_(body):
        events.append(("answering?", body.key))
        return body.key in answering

    def open_body(info):
        key = (info.bus_num, info.device_num)
        events.append(("open", key))
        return _Body(events, key, card_read=False, tag="new") if key in opens else None

    def read_side(body):
        events.append(("read", body.key))
        if body.key in reads_ok:
            body.card_read = True
            return True
        return False

    def assign(ordered):
        events.append(("assign", [b.key for b in ordered]))
        return {i: b.key for i, b in enumerate(reversed(ordered))}

    def row(index, body):
        events.append(("row", index, body.key))
        return {"index": index, "key": body.key}

    monkeypatch.setattr(backend, "_close_body", close_body)
    monkeypatch.setattr(backend, "_is_the_same_body", is_same)
    monkeypatch.setattr(backend, "_still_answering", answering_)
    monkeypatch.setattr(backend, "_open_body", open_body)
    monkeypatch.setattr(backend, "_read_side_file", read_side)
    monkeypatch.setattr(backend, "_mark_failed", lambda key: events.append(("mark_failed", key)))
    monkeypatch.setattr(backend, "_evict", lambda body, why: events.append(("evict", body.key, why)))
    monkeypatch.setattr(backend, "_assign_indices", assign)
    monkeypatch.setattr(backend, "_row", row)
    monkeypatch.setattr(backend, "_load_image_formats", lambda: events.append(("load_formats",)))
    monkeypatch.setattr(backend, "_log_enumeration", lambda rows: events.append(("log", rows)))
    return backend, events


K1, K2, K3, K4, K5, K6, K7, K8 = [(1, n) for n in range(1, 9)]


def test_every_path_of_a_full_enumeration(monkeypatch):
    held = {k: _Body([], k) for k in (K1, K2, K3, K4)}
    held[K5] = _Body([], K5, card_read=False)
    backend, events = _setup(
        monkeypatch, held,
        # The bus order is the order _assign_indices is handed the bodies in.
        on_bus=[K8, K2, K3, K4, K5, K6, K7],
        same={K3, K4, K5}, answering={K4, K5},
        opens={K2, K3, K7, K8}, reads_ok={K2, K3, K5},
        evicted={K1, K7, (9, 9)},
    )

    rows = backend._enumerate(reread=False)

    assert events == [
        ("list_devices",),
        ("close", K1, "no longer on the bus"),
        # K8: new, opened, its card fails for the first time
        ("open", K8), ("read", K8), ("evict", K8, "its card could not be read"),
        # K2: another body at the address; reopened and read
        ("same?", K2), ("close", K2, "another body is at this address now"),
        ("open", K2), ("read", K2),
        # K3: the same body but not answering; reopened and read
        ("same?", K3), ("answering?", K3), ("open", K3), ("read", K3),
        # K4: kept, its card already read
        ("same?", K4), ("answering?", K4),
        # K5: kept, its card not yet read
        ("same?", K5), ("answering?", K5), ("read", K5),
        # K6: new, cannot be opened
        ("open", K6),
        # K7: new, its card fails again after a retry
        ("open", K7), ("read", K7), ("mark_failed", K7),
        ("close", K7, "its card could not be read again"),
        # every body in hand, in key order, then the layout in bus order
        ("lock", K2), ("lock", K3), ("lock", K4), ("lock", K5),
        ("assign", [K2, K3, K4, K5]),
        ("row", 0, K5), ("row", 1, K4), ("row", 2, K3), ("row", 3, K2),
        ("unlock", K5), ("unlock", K4), ("unlock", K3), ("unlock", K2),
        ("load_formats",),
        ("log", rows),
    ]
    assert rows == [{"index": i, "key": k} for i, k in enumerate([K5, K4, K3, K2])]
    assert set(backend._bodies) == {K2, K3, K4, K5}
    assert backend._bodies[K2].tag == "new" and backend._bodies[K4].tag == "old"
    assert backend._indices == {0: K5, 1: K4, 2: K3, 3: K2}
    assert backend._published_body_count == 4
    # K7's mark is dropped by the failed retry, K1's and (9, 9)'s by the scan.
    assert backend._evicted == set()
    assert backend._scanned is True


def test_reread_reads_every_kept_card(monkeypatch):
    held = {K1: _Body([], K1), K2: _Body([], K2)}
    backend, events = _setup(
        monkeypatch, held, on_bus=[K1, K2], same={K1, K2}, answering={K1, K2}, reads_ok={K1},
        evicted={K2},
    )

    backend._enumerate(reread=True)

    assert events[:7] == [
        ("list_devices",),
        ("same?", K1), ("answering?", K1), ("read", K1),
        ("same?", K2), ("answering?", K2), ("read", K2),
    ]
    # A kept body whose card fails again after a retry is closed too.
    assert events[7:9] == [("mark_failed", K2), ("close", K2, "its card could not be read again")]
    assert backend._evicted == set()


def test_only_opens_the_addresses_it_names_and_not_tried(monkeypatch):
    held = {K1: _Body([], K1), K4: _Body([], K4)}
    backend, events = _setup(
        monkeypatch, held, on_bus=[K1, K2, K3, K4],
        same={K1, K4}, answering={K1}, opens={K2, K4}, reads_ok={K2, K4},
        keepalive_tried={K3},
    )

    backend._enumerate(reread=False, only={K2, K3})

    assert events[:8] == [
        ("list_devices",),
        ("same?", K1), ("answering?", K1),
        ("open", K2), ("read", K2),
        # K3 is in only but already tried; K4 stopped answering and is not
        # in only, so neither is opened.
        ("same?", K4), ("answering?", K4),
        ("lock", K1),
    ]
    # K4 is still in the map: a body that stops answering is left for the
    # step that dropped it, not closed here.
    assert set(backend._bodies) == {K1, K2, K4}


def test_an_empty_bus_closes_everything_and_publishes_nothing(monkeypatch):
    held = {K1: _Body([], K1)}
    backend, events = _setup(monkeypatch, held, on_bus=[], evicted={K1})

    rows = backend._enumerate(reread=False)

    assert events == [
        ("list_devices",),
        ("close", K1, "no longer on the bus"),
        ("assign", []),
        ("load_formats",),
        ("log", []),
    ]
    assert rows == []
    assert backend._indices == {}
    assert backend._evicted == set()
    assert backend._scanned is True


def test_a_bus_scan_that_raises_changes_nothing(monkeypatch):
    held = {K1: _Body([], K1)}
    backend, events = _setup(monkeypatch, held, on_bus=[K1])

    def boom():
        raise OSError("usb gone")

    backend_pychdk = __import__("capture.backends.chdk_backend", fromlist=["pychdk"]).pychdk
    backend_pychdk.list_devices = boom
    with pytest.raises(OSError, match="usb gone"):
        backend._enumerate(reread=False)
    assert events == []
    assert backend._scanned is False
    assert set(backend._bodies) == {K1}
