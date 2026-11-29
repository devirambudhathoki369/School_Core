class ToolError(Exception):
    """Something to tell the person, in words they can act on."""


class Unavailable(ToolError):
    """The server does not have the program this tool needs."""
