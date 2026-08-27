import socket
import threading
import time
import unittest

from hichip.transport import (
    FRAME_ALIVE, FRAME_ALIVE_ACK, FRAME_CLOSE, FRAME_DATA, FRAME_DATA_ACK,
    FRAME_LAN_SEARCH, FRAME_P2P_READY, FRAME_PUNCH,
    HiChipTransport, P2PFrame, ProtocolError,
    decode_device_id, encode_device_id, pack_ack_frame, pack_data_frame,
    unpack_ack_frame, unpack_data_frame,
)


TEST_UID = "TEST-123456-ABCDE"
TEST_DID = bytes.fromhex("54455354000000000001e2404142434445000000")


class FrameCodecTests(unittest.TestCase):
    def test_device_id_matches_capture(self):
        self.assertEqual(encode_device_id(TEST_UID), TEST_DID)
        self.assertEqual(decode_device_id(TEST_DID), TEST_UID)

    def test_data_frame_matches_capture_layout(self):
        raw = pack_data_frame(5, 0, b"abc")
        self.assertEqual(raw.hex(), "f1d00007d1050000616263")
        fragment = unpack_data_frame(P2PFrame.unpack(raw))
        self.assertEqual(fragment.channel, 5)
        self.assertEqual(fragment.sequence, 0)
        self.assertEqual(fragment.payload, b"abc")

    def test_ack_frame_matches_capture_vector(self):
        raw = pack_ack_frame(0, [3, 4])
        self.assertEqual(raw.hex(), "f1d10008d100000200030004")
        ack = unpack_ack_frame(P2PFrame.unpack(raw))
        self.assertEqual(ack.channel, 0)
        self.assertEqual(ack.sequences, (3, 4))

    def test_rejects_length_mismatch(self):
        with self.assertRaises(ProtocolError):
            P2PFrame.unpack(bytes.fromhex("f1e00008ffffffff"))


class FakeCamera:
    def __init__(self, drop_first_client_data=False):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", 0))
        self.socket.settimeout(2.0)
        self.port = self.socket.getsockname()[1]
        self.error = None
        self.received = bytearray()
        self.drop_first_client_data = drop_first_client_data
        self.data_receive_count = 0
        self.ack_sequences = []
        self.closed = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()

    def run(self):
        try:
            client = None
            while client is None:
                raw, endpoint = self.socket.recvfrom(65535)
                frame = P2PFrame.unpack(raw)
                if frame.frame_type == FRAME_LAN_SEARCH:
                    client = endpoint
                    self.socket.sendto(P2PFrame(FRAME_PUNCH, TEST_DID).pack(), client)

            sent_alive = False
            got_alive_ack = False
            while not got_alive_ack:
                raw, endpoint = self.socket.recvfrom(65535)
                if endpoint != client:
                    continue
                frame = P2PFrame.unpack(raw)
                if frame.frame_type == FRAME_P2P_READY and frame.body == TEST_DID:
                    if not sent_alive:
                        self.socket.sendto(
                            P2PFrame(FRAME_ALIVE, b"\xff" * 8).pack(), client
                        )
                        sent_alive = True
                elif frame.frame_type == FRAME_ALIVE_ACK:
                    got_alive_ack = True

            # Deliberately deliver sequence 1 before sequence 0.  The client
            # must expose the bytes in sequence order.
            self.socket.sendto(pack_data_frame(5, 1, b"B"), client)
            self.socket.sendto(pack_data_frame(5, 0, b"A"), client)

            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                raw, endpoint = self.socket.recvfrom(65535)
                if endpoint != client:
                    continue
                frame = P2PFrame.unpack(raw)
                if frame.frame_type == FRAME_DATA_ACK:
                    ack = unpack_ack_frame(frame)
                    self.ack_sequences.extend(ack.sequences)
                elif frame.frame_type == FRAME_DATA:
                    fragment = unpack_data_frame(frame)
                    self.data_receive_count += 1
                    if self.drop_first_client_data and self.data_receive_count == 1:
                        continue
                    self.received.extend(fragment.payload)
                    self.socket.sendto(
                        pack_ack_frame(fragment.channel, [fragment.sequence]), client
                    )
                elif frame.frame_type == FRAME_ALIVE:
                    self.socket.sendto(
                        P2PFrame(FRAME_ALIVE_ACK, b"\xff" * 8).pack(), client
                    )
                elif frame.frame_type == FRAME_CLOSE:
                    self.closed.set()
                    return
        except BaseException as exc:
            self.error = exc
        finally:
            self.socket.close()


class TransportIntegrationTests(unittest.TestCase):
    def test_local_handshake_reorder_ack_write_and_close(self):
        camera = FakeCamera()
        camera.start()
        transport = HiChipTransport.connect(
            TEST_UID,
            camera_ip="127.0.0.1",
            broadcast_addresses=[],
            discovery_port=camera.port,
            timeout=2.0,
            heartbeat_interval=0.10,
            peer_timeout=2.0,
        )
        try:
            self.assertEqual(transport.peer[0], "127.0.0.1")
            self.assertEqual(transport.read_exact(5, 2, timeout=1.0), b"AB")
            outgoing = bytes(range(250)) * 10
            self.assertEqual(transport.write(0, outgoing, timeout=1.0), len(outgoing))
            deadline = time.monotonic() + 1.0
            while bytes(camera.received) != outgoing and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(bytes(camera.received), outgoing)
            self.assertEqual(camera.data_receive_count, 3)
            deadline = time.monotonic() + 1.0
            while not {0, 1}.issubset(camera.ack_sequences) and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue({0, 1}.issubset(camera.ack_sequences))
        finally:
            transport.close()
        camera.closed.wait(0.5)
        camera.thread.join(timeout=1.0)
        if camera.error is not None:
            raise camera.error

    def test_retransmits_when_first_data_ack_is_lost(self):
        camera = FakeCamera(drop_first_client_data=True)
        camera.start()
        transport = HiChipTransport.connect(
            TEST_UID,
            camera_ip="127.0.0.1",
            discovery_port=camera.port,
            timeout=2.0,
            retransmit_timeout=0.05,
            heartbeat_interval=0.10,
            peer_timeout=2.0,
        )
        try:
            self.assertEqual(transport.write(0, b"retry", timeout=1.0), 5)
            self.assertEqual(bytes(camera.received), b"retry")
            self.assertGreaterEqual(camera.data_receive_count, 2)
        finally:
            transport.close()
        camera.thread.join(timeout=1.0)
        if camera.error is not None:
            raise camera.error


if __name__ == "__main__":
    unittest.main()
