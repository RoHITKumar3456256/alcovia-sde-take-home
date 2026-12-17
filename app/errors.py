"""Typed tool errors. Every failure path in the service raises ToolError;
the HTTP layer converts it to the {ok:false, error:{code,message}} envelope.
"""


class ToolError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def forbidden(message: str) -> ToolError:
    return ToolError("forbidden", message)


def not_found(message: str) -> ToolError:
    return ToolError("not_found", message)


def invalid_request(message: str) -> ToolError:
    return ToolError("invalid_request", message)


def needs_clarification(message: str) -> ToolError:
    return ToolError("needs_clarification", message)
