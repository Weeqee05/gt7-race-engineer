import math
import socket
import struct
import unittest

from Crypto.Cipher import Salsa20

from gt7.network import Receiver, lan_ip
from gt7.protocol import PacketError, Sequence, decode


def encrypted(size=368, seq=300):
    packet = bytearray(size)
    packet[:4] = b"0S7G"
    struct.pack_into("<Ihhii", packet, 112, seq, 4, 12, 69030, 71345)
    struct.pack_into("<f", packet, 76, 50)
    packet[142:147] = bytes((1, 0, 0xF4, 255, 51))
    if size >= 316:
        struct.pack_into("<f", packet, 296, math.pi / 4)
    if size == 368:
        struct.pack_into("<i", packet, 348, 14500)
    iv = 1734529
    mask = {296: 0xDEADBEAF, 316: 0xDEADBEEF, 344: 0x55FABB4F, 368: 0xDEADBEEF}[size]
    cipher = Salsa20.new(
        key=b"Simulator Interface Packet GT7 v", nonce=struct.pack("<II", iv ^ mask, iv)
    )
    wire = bytearray(cipher.encrypt(bytes(packet)))
    struct.pack_into("<I", wire, 64, iv)
    return bytes(wire)


class ProtocolTest(unittest.TestCase):
    def test_formats_and_units(self):
        for size in (296, 316, 344, 368):
            f = decode(encrypted(size), 3)
            self.assertEqual(
                (f.seq, f.lap, f.kmh, f.gear, f.throttle, f.brake), (300, 4, 180, 4, 100, 20)
            )
            self.assertTrue(f.active)
            self.assertEqual(f.clock_ms, 14500 if size == 368 else None)
            if size == 296:
                self.assertIsNone(f.steering)
            else:
                self.assertAlmostEqual(f.steering, 45, places=4)

    def test_malformed(self):
        for bad in (b"", bytes(400), bytes(296)):
            with self.assertRaises(PacketError):
                decode(bad, 0)
        with self.assertRaises(ValueError):
            lan_ip("8.8.8.8")

    def test_gap_reordering_and_wrap(self):
        seq = Sequence()
        accepted = [seq.accept(x) for x in (0xFFFFFFFE, 0, 0, 0xFFFFFFFF, 1)]
        self.assertEqual(accepted, [True, True, False, False, True])
        self.assertEqual((seq.missing, seq.late), (1, 2))

    def test_udp_round_trip(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as console:
            console.bind(("127.0.0.1", 0))
            console.settimeout(2)
            receiver = Receiver("127.0.0.1", recv_port=0, send_port=console.getsockname()[1])
            try:
                receiver.poll()
                beat, address = console.recvfrom(10)
                self.assertEqual(beat, b"C")
                console.sendto(b"bad frame", address)
                self.assertIsNone(receiver.poll())
                self.assertEqual(receiver.diag.invalid, 1)
                console.sendto(encrypted(), address)
                self.assertEqual(receiver.poll().last_ms, 71345)
                console.sendto(encrypted(seq=304), address)
                receiver.poll()
                self.assertEqual(receiver.diag.missing, 3)
            finally:
                receiver.close()
