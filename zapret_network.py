"""Default IPv4 routes used to detect changes of network on Windows."""
import ctypes
import hashlib
import os
import struct


# MIB_IPFORWARDROW consists of fourteen DWORDs. Only destination, mask,
# next hop and interface index identify the default routes we track.
_ROW = struct.Struct("<II4xII36x")


def _route_identity(table):
    count, = struct.unpack_from("<I", table)
    if 4 + count * _ROW.size > len(table):
        raise ValueError("Incomplete IPv4 routing table")
    routes = []
    for i in range(count):
        dest, mask, gateway, interface = _ROW.unpack_from(table, 4 + i * _ROW.size)
        if dest == mask == 0:
            routes.append((interface, gateway))
    digest = hashlib.sha256()
    for route in sorted(routes):
        digest.update(struct.pack("<II", *route))
    return digest.hexdigest()


def network_identity():
    if os.name != "nt":
        return None
    try:
        get_table = ctypes.windll.iphlpapi.GetIpForwardTable
        get_table.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_int]
        get_table.restype = ctypes.c_uint32
        size = ctypes.c_uint32()
        table = None
        for _ in range(4):
            status = get_table(table, ctypes.byref(size), False)
            if status == 232:  # ERROR_NO_DATA
                return _route_identity(bytes(4))
            if status == 0 and table is not None:
                return _route_identity(table)
            if status != 122:  # ERROR_INSUFFICIENT_BUFFER
                return None
            table = ctypes.create_string_buffer(size.value)
    except (OSError, ValueError, struct.error):
        return None
    return None
