import pickle
import socket
import threading
import unittest

from dagrun.ipc import Receiver, send


def frame(obj):
    """The bytes send() should write: the pickle's length in 4 big-endian bytes, then the pickle."""
    payload = pickle.dumps(obj, pickle.HIGHEST_PROTOCOL)
    return len(payload).to_bytes(4, "big") + payload


class ReceiverTest(unittest.TestCase):
    def setUp(self):
        self.a, self.b = socket.socketpair()
        self.addCleanup(self.a.close)
        self.addCleanup(self.b.close)
        self.b.settimeout(5)  # a bug that loses bytes then fails the test instead of hanging it
        self.receiver = Receiver(self.b)

    def test_a_frame_is_a_big_endian_length_then_the_pickle(self):
        send(self.a, "hello")
        self.assertEqual(self.b.recv(100), frame("hello"))

    def test_messages_bigger_than_the_socket_buffer_arrive_whole_and_in_order(self):
        messages = [("map", 3, "access.csv", 0, 4096), {"gamma": 2}, b"x" * 5_000_000]
        # The 5 MB message overfills the socket's buffer, so it must be read while it is being sent.
        threading.Thread(target=lambda: [send(self.a, m) for m in messages], daemon=True).start()
        got = []
        while len(got) < len(messages):
            got += self.receiver.receive()
        self.assertEqual(got, messages)

    def test_a_message_completes_with_its_last_byte_and_one_recv_can_complete_two(self):
        stream = frame("hello") + frame([1, 2])
        got = []
        for i in range(len(stream)):
            self.a.send(stream[i:i + 1])
            got.append(self.receiver.receive())
        done = [i for i, messages in enumerate(got) if messages]
        self.assertEqual(done, [len(frame("hello")) - 1, len(stream) - 1])
        self.assertEqual(got[-1], [[1, 2]])
        self.a.sendall(stream)
        self.assertEqual(self.receiver.receive(), ["hello", [1, 2]])

    def test_a_closed_peer_raises_eof_even_inside_a_frame(self):
        self.a.sendall(frame("hello")[:7])
        self.a.close()
        self.assertEqual(self.receiver.receive(), [])
        self.assertRaisesRegex(EOFError, "7 bytes", self.receiver.receive)
