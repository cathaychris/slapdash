'''Accessing a nested property must not rebuild (and so re-evaluate) the whole sub-object.

Each property of an instrument driver is typically a hardware query, so rebuilding a nested
model per request turns one REST get/set into dozens of queries.'''
from slapdash import Model
from slapdash.testing import create_server
from slapdash.client import Client


class Counted:
    '''A nested object whose properties count their evaluations.'''

    def __init__(self):
        self._reads = 0
        self._a = 1.0
        self._b = 2.0
        self._c = 3.0

    @property
    def a(self) -> float:
        self._reads += 1
        return self._a

    @a.setter
    def a(self, value: float):
        self._a = value

    @property
    def b(self) -> float:
        self._reads += 1
        return self._b

    @b.setter
    def b(self, value: float):
        self._b = value

    @property
    def c(self) -> float:
        self._reads += 1
        return self._c


class Top:
    def __init__(self):
        self.x = 0
        self.sub = Counted()
        self.subs = [Counted(), Counted()]


def test_nested_get_set_does_not_rebuild():
    top = Top()
    model = Model(top)
    top.sub._reads = 0

    assert model['sub.a'] == 1.0
    assert top.sub._reads == 1  # only `a`, not `b` and `c`

    top.sub._reads = 0
    model['sub.a'] = 5.0
    assert top.sub.a == 5.0
    # the set itself reads `a` once for its change notification; the final read is ours
    assert top.sub._reads == 2


def test_nested_model_is_reused():
    top = Top()
    model = Model(top)
    assert model['sub'] is model['sub']
    assert model['subs'][0] is model['subs'][0]


def test_list_of_objects_get_does_not_rebuild():
    top = Top()
    model = Model(top)
    top.subs[1]._reads = 0
    assert model['subs[1].b'] == 2.0
    assert top.subs[1]._reads == 1


def test_replaced_sub_object_is_rebuilt():
    top = Top()
    model = Model(top)
    new = Counted()
    new._a = 9.0
    top.sub = new
    assert model['sub.a'] == 9.0
    assert model['sub']._interface is new


def test_rest_set_nested_reads_little():
    top = Top()
    with create_server(top) as server:
        client = Client('127.0.0.1', port=server.port, timeout=5)
        top.sub._reads = 0
        client.sub.a = 7.0
        assert top.sub._a == 7.0
        # before the fix: every request rebuilt `sub` (3 reads) two to three times
        assert top.sub._reads <= 3
        top.sub._reads = 0
        assert client.sub.b == 2.0
        assert top.sub._reads <= 2


def test_client_requests_per_access():
    '''A value read is one request; reaching a nested object needs none.'''
    top = Top()
    with create_server(top) as server:
        client = Client('127.0.0.1', port=server.port, timeout=5)
        calls = []
        rc = client._client
        orig = rc.__call__.__func__

        class Counting(type(rc)):
            def __call__(self, method_name, **kwargs):
                calls.append(method_name)
                return orig(self, method_name, **kwargs)
        rc.__class__ = Counting
        assert client.x == 0
        assert calls == ['get_param']
        calls.clear()
        sub = client.sub
        assert calls == []
        assert sub.a == 1.0
        assert calls == ['get_param']
