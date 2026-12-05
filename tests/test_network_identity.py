import struct

from zapret_network import _route_identity


def test_default_routes_identify_network_independently_of_order_and_age():
    def row(interface, gateway, *, dest=0, mask=0, age=0):
        return struct.pack("<14I", dest, mask, 0, gateway, interface, 4, 3,
                           age, 0, 0, 0, 0, 0, 0)

    def table(*rows):
        return struct.pack("<I", len(rows)) + b"".join(rows)

    first = row(2, 1)
    second = row(3, 5)
    other = row(2, 1, dest=1, mask=0xffffffff)
    identity = _route_identity(table(first, second))
    assert _route_identity(table(second, other, row(2, 1, age=4))) == identity
    assert _route_identity(table(first)) != identity
    assert _route_identity(table(row(2, 8), second)) != identity
