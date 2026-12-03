from . import CRC
from . import Request
from exception import ValidationException

class Response:
    def __init__(self, request: Request):
        self.__request = request
        self.__message = bytes()

    def get_message(self) -> bytes:
        return self.__message

    def expected_length(self) -> int:
        req = self.__request
        msg = req.get_message()
        type_ = chr(msg[0])
        if type_ == 'Q':
            return len(req.get_message()) + req.get_word_length() * 2 + 2
        if type_ == 'W':
            return len(req.get_message())
        raise BufferError

    def valid(self) -> bool:
        try:
            self.validate()
        except ValidationException:
            return False
        return True

    def validate(self):
        self.validate_length()
        self.validate_crc()
        self.validate_echo()

    def validate_length(self):
        actual = len(self.__message)
        expected = self.expected_length()
        if actual == expected:
            return
        raise ValidationException(
            "Incorrect data length (%(actual)i of %(expected)i bytes)"
            % {'actual': actual, 'expected': expected}
        )

    def validate_crc(self):
        crc = CRC(self.__message)
        if crc.as_int() == 0:
            return
        raise ValidationException(
            "Incorrect CRC (0x%(crc)s)" \
            % { 'crc': crc.as_hex().decode("utf-8") }
        )

    def validate_echo(self):
        # A reply echoes the request it answers before any data (write() relies on this for writes; a query reply
        # is [request][data][CRC], see memory()). Without checking it, a reply for a DIFFERENT request -- a late or
        # stale one read after a Select.Live stall -- still passes length + CRC (chunked reads are all one length)
        # and its data is sliced out as ours, silently shifting every field. Reject it so the reader resyncs.
        echo = self.__request.get_message()
        if self.__message[:len(echo)] == echo:
            return
        raise ValidationException(
            "Reply does not echo the request (a reply meant for a different address?)"
        )

    def set_message(self, message: bytes):
        self.__message = message

    """
    Get the memory that the SP PRO returned
    TODO: does this make sense for write requests?
    """
    def memory(self) -> bytes:
        self.validate()
        query_length = len(self.__request.get_message())
        memory_length = (self.__request.get_word_length()) * 2
        start = query_length
        end = start + memory_length
        return self.__message[start:end]

