"""Response framing (memory/response.py). A reply must echo the request it answers, so a mis-associated
Select.Live reply — a late/stale reply with a valid CRC and the same length but a different address — is
rejected instead of having its data sliced out as ours (which silently shifts every decoded field)."""
import struct
import unittest

from memory import Request, Response, CRC
from exception import ValidationException


def framed_reply(echo_msg: bytes, data: bytes) -> bytes:
    """Build a wire reply the way the device/sim does: [request echo][data][CRC over the lot]."""
    body = echo_msg + data
    return body + CRC(body).as_bytes()


class TestResponseEcho(unittest.TestCase):
    def test_matching_reply_decodes(self):
        req = Request.create_query(0x8000, 3)                 # 4 words
        data = struct.pack('<4H', 10, 20, 30, 40)
        r = Response(req)
        r.set_message(framed_reply(req.get_message(), data))
        self.assertTrue(r.valid())
        self.assertEqual(r.memory(), data)

    def test_reply_for_a_different_address_is_rejected(self):
        req = Request.create_query(0x8000, 3)
        other = Request.create_query(0x9000, 3)               # same size, different address
        data = struct.pack('<4H', 10, 20, 30, 40)
        wrong = framed_reply(other.get_message(), data)       # a VALID frame — but for 'other', not 'req'
        self.assertEqual(CRC(wrong).as_int(), 0)              # CRC passes...
        self.assertEqual(len(wrong), Response(req).expected_length())  # ...and length matches...
        r = Response(req)
        r.set_message(wrong)
        self.assertFalse(r.valid())                           # ...so only the echo check catches it
        with self.assertRaises(ValidationException):
            r.memory()


if __name__ == '__main__':
    unittest.main()
